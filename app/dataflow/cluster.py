"""WSL 里的大数据服务按需拉起。

界面一打开就由 autostart() 在后台把整条链路叫醒：WSL 发行版 → HDFS/YARN →
Hive Metastore；四层处理过程中如果服务被系统回收，ensure_ready() 也会自己拉起来。
Spark SQL 只需要 Metastore（走 thrift），不依赖 HiveServer2，省内存。
sudo 密码放在 data/cluster.json 里，避免写死在代码中。
"""
from __future__ import annotations

import atexit
import json
import socket
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import wsl

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
CONFIG_PATH = DATA_DIR / "cluster.json"
DEFAULT_STACK = "/mnt/f/deep learning__venv/AuthData/deploy/wsl/stack.sh"
DEFAULT_METASTORE = "/mnt/f/deep learning__venv/AuthData/deploy/wsl/start_metastore.sh"

PORTS = {"NameNode": 9000, "HiveMetastore": 9083}

# 对外暴露的四个状态：idle 未开始 / booting 启动中 / ready 就绪 / failed 失败
_STATE = {"state": "idle", "message": "等待检查集群", "updated_at": ""}
_state_lock = threading.Lock()
_boot_lock = threading.Lock()
_thread: threading.Thread | None = None
_keepalive: subprocess.Popen | None = None
_keepalive_lock = threading.Lock()


def _config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def _port_up(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def status() -> dict:
    return {name: _port_up(port) for name, port in PORTS.items()}


def _set(state: str, message: str) -> None:
    with _state_lock:
        _STATE.update(state=state, message=message,
                      updated_at=datetime.now().strftime("%H:%M:%S"))


def snapshot() -> dict:
    """给界面轮询用的快照：状态 + 端口实测结果。"""
    with _state_lock:
        data = dict(_STATE)
    services = status()
    data["services"] = services
    data["ready"] = all(services.values())
    # 端口都在就说明已经好了，状态跟着实际结果走（例如用户在 WSL 里手动起过）
    if data["ready"] and data["state"] != "failed":
        data["state"] = "ready"
        data["message"] = "集群已就绪"
    elif not data["ready"] and data["state"] == "ready":
        data["state"] = "failed"
        data["message"] = "集群已离线"
    return data


def _wait_port(port: int, timeout: float = 200.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _port_up(port):
            return True
        time.sleep(2)
    return False


def _hold_alive() -> None:
    """占住一个 wsl.exe 会话，让发行版不被系统回收。

    WSL2 在最后一个 wsl.exe 会话退出后会整体关掉发行版，里面的 Hadoop 守护进程
    也会一起消失 —— 这就是关掉终端后集群自动没了的原因。留一个 sleep 会话占位，
    应用运行期间集群才能一直在线。
    """
    global _keepalive
    with _keepalive_lock:
        if _keepalive and _keepalive.poll() is None:
            return
        _keepalive = subprocess.Popen(
            ["wsl.exe", "-d", wsl.WSL_DISTRO, "--", "bash", "-lc", "exec sleep infinity"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=wsl.CREATE_NO_WINDOW,
        )


def release() -> None:
    """放掉保活会话。

    会话结束后 WSL 会在约一分钟内自动回收发行版，集群那 4G 多内存随之归还；
    代价是下次启动要重新冷启动一遍（约 40 秒，顶栏会显示进度）。
    """
    global _keepalive
    with _keepalive_lock:
        if _keepalive and _keepalive.poll() is None:
            _keepalive.terminate()
        _keepalive = None


def release_on_exit() -> None:
    """应用退出时调用；cluster.json 里 keep_warm 打开则保持集群热态。"""
    if not _config().get("keep_warm"):
        release()


atexit.register(release_on_exit)


def ensure_ready(on_log=None) -> dict:
    """确保 WSL、HDFS 与 Hive 元数据服务在线，返回各服务状态。

    同一时刻只允许一个调用真正去启动，其它调用排队等它跑完（避免界面刚启动
    的自启线程和第一个上传任务各起一遍集群）。
    """

    def log(text: str) -> None:
        if on_log:
            on_log(text)

    with _boot_lock:
        try:
            if not all(status().values()):
                _set("booting", "正在唤醒 WSL")
                log("正在唤醒 WSL 发行版 …")
                wsl.boot()

            _hold_alive()  # 先把发行版钉住，否则启动途中就可能被系统回收

            cfg = _config()
            password = cfg.get("sudo_password", "")
            stack = cfg.get("stack_script", DEFAULT_STACK)
            metastore = cfg.get("metastore_script", DEFAULT_METASTORE)

            if not _port_up(PORTS["NameNode"]):
                _set("booting", "正在启动 HDFS / YARN")
                log("检测到 HDFS 未运行，正在启动 HDFS / YARN …")
                wsl.run(
                    f"echo '{password}' | sudo -S -p '' bash '{stack}' start core 2>&1 | tail -6",
                    timeout=900,
                )
                _wait_port(PORTS["NameNode"], 240)

            if not _port_up(PORTS["HiveMetastore"]):
                _set("booting", "正在启动 Hive Metastore")
                log("检测到 Hive Metastore 未运行，正在拉起 …")
                # 逻辑放在 .sh 里执行：wsl.exe 传参时会把命令行里的 $ 弄坏
                wsl.run(f"bash '{metastore}'", timeout=300)
                _wait_port(PORTS["HiveMetastore"], 60)
        except Exception as exc:  # noqa: BLE001
            _set("failed", str(exc).splitlines()[0][:120])
            raise

        state = status()
        missing = [name for name, up in state.items() if not up]
        if missing:
            message = f"集群启动失败，{'、'.join(missing)} 未就绪"
            _set("failed", message)
            raise RuntimeError(message)

        _set("ready", "集群已就绪")
        return state


def _bootstrap() -> None:
    try:
        ensure_ready()
    except Exception:  # noqa: BLE001
        pass  # 失败原因已经写进状态，界面会显示


def autostart() -> None:
    """界面启动时调一次：后台把 WSL 和集群拉起来，不阻塞窗口显示。"""
    global _thread
    with _state_lock:
        if _thread and _thread.is_alive():
            return
        if all(status().values()):
            _STATE.update(state="ready", message="集群已就绪")
            return
        _STATE.update(state="booting", message="正在唤醒 WSL")
        _thread = threading.Thread(target=_bootstrap, name="cluster-boot", daemon=True)
        _thread.start()
