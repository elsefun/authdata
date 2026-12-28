"""Windows 侧驱动 WSL 里的 Hadoop / Spark，不经过 SSH。

原理：WSL 把 Windows 盘挂在 /mnt/<盘符>，所以 Windows 上的文件在 WSL 里
是可见的，`hdfs dfs -put` 可以直接读，不需要先上传到别的机器。
"""
from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

WSL_DISTRO = "Ubuntu-22.04"
HDFS_ROOT = "/authdata/datasets"
HDFS_URI = "hdfs://127.0.0.1:9000"

# 桌面端由 pythonw 启动，本身没有控制台；不抑制的话每次 wsl.exe 都会闪一下黑框
CREATE_NO_WINDOW = 0x08000000


def _no_window() -> int:
    return CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0


class WslError(RuntimeError):
    """WSL 命令执行失败。"""


def to_wsl_path(path: str | Path) -> str:
    """把 Windows 路径换成 WSL 里的 /mnt 路径。"""
    p = Path(path).resolve()
    drive = p.drive.rstrip(":").lower()
    rest = str(p)[len(p.drive):].replace("\\", "/")
    return f"/mnt/{drive}{rest}"


def run(command: str, timeout: int = 1800) -> str:
    """在 WSL 登录 shell 里执行命令，失败抛 WslError（带最后几行输出）。"""
    completed = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "--", "bash", "-lc", command],
        capture_output=True,
        timeout=timeout,
        creationflags=_no_window(),
    )
    out = completed.stdout.decode("utf-8", "replace").strip()
    err = completed.stderr.decode("utf-8", "replace").strip()
    if completed.returncode != 0:
        tail = "\n".join((out + "\n" + err).strip().splitlines()[-15:])
        raise WslError(f"WSL 命令失败（{completed.returncode}）：{command}\n{tail}")
    return out


def boot(timeout: int = 120) -> None:
    """确保发行版已经跑起来。

    WSL 被系统回收后状态会变成 Stopped，此时任意一条 wsl.exe 命令都会把它
    重新拉起来（systemd 随之启动，MySQL 等服务按开机自启恢复），这里用一条
    最轻的命令触发，跑通了就说明发行版可用了。
    """
    run("echo ok", timeout=timeout)


# —— HDFS ——
def hdfs_mkdir(path: str) -> None:
    run(f"hdfs dfs -mkdir -p '{path}'")


def hdfs_put(local_path: str | Path, dest: str) -> None:
    """把本地文件放进 HDFS。

    注意：hdfs 命令行自己会按空格拆参数，所以路径里带空格（我们的项目路径就有）
    会报 No such file or directory。这里先复制到 WSL 本地无空格路径再 put。
    """
    src = to_wsl_path(local_path)
    staged = f"/tmp/authdata_stage/{uuid.uuid4().hex}.csv"
    run(f"mkdir -p /tmp/authdata_stage && cp '{src}' '{staged}'")
    try:
        run(f"hdfs dfs -put -f '{staged}' '{dest}'")
    finally:
        run(f"rm -f '{staged}'")


def hdfs_size(path: str) -> int:
    return int(run(f"hdfs dfs -stat '%b' '{path}'") or 0)


def hdfs_exists(path: str) -> bool:
    return run(f"hdfs dfs -test -e '{path}' && echo yes || echo no").endswith("yes")


# —— Spark SQL（本地模式跑四层） ——
def spark_sql_file(sql_path: str | Path, timeout: int = 1800, header: bool = False) -> str:
    """执行一个 .sql 文件，返回 stdout。header=True 时 SELECT 结果第一行是列名。"""
    cmd = (
        "spark-sql -S --master 'local[2]' "
        "--conf spark.ui.enabled=false "
        "--conf spark.sql.shuffle.partitions=4 "
        + ("--conf spark.sql.cli.print.header=true " if header else "")
        + f"-f '{to_wsl_path(sql_path)}'"
    )
    return run(cmd, timeout=timeout)


def spark_sql_query(sql: str, work_dir: str | Path, timeout: int = 900, header: bool = False) -> str:
    """执行一段查询并返回 TSV 文本（写到临时 .sql 文件再执行，避免命令行转义问题）。

    临时文件名带随机后缀：同一个数据集被并发请求时，各自读自己的文件，不会互相覆盖。
    """
    tmp = Path(work_dir) / f"_query_{uuid.uuid4().hex[:8]}.sql"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(sql, encoding="utf-8")
    try:
        return spark_sql_file(tmp, timeout=timeout, header=header)
    finally:
        tmp.unlink(missing_ok=True)
