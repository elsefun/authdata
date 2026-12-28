"""运行日志：出问题时能定位到「哪个环节、什么异常」。

为什么要有它，而不是靠界面上那行「请求失败：…」：
  · 接口只能回一句人话，真正的 traceback 在服务端；
  · 桌面窗口用 pythonw 启动，没有控制台，原来的 print 全进了黑洞；
  · 召回失败、后台抽取失败都只是「这一轮少一点内容」，没人会注意到，
    但它们往往是答案变差的真正原因。

存哪：data/logs/app.log，一行一个 JSON。写到 2MB 滚动成 app.log.1，只留一份旧文件
 —— 这是排查用的，不是审计归档，不该无限长。

★ 纯模块：不 import 服务，任何层都能调；写失败一律咽掉，记日志不能影响主流程。
"""
from __future__ import annotations

import json
import re
import threading
import time
import traceback
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
LOG_DIR = DATA_DIR / "logs"
LOG_PATH = LOG_DIR / "app.log"
OLD_PATH = LOG_DIR / "app.log.1"

MAX_BYTES = 2 * 1024 * 1024
MAX_TRACE_CHARS = 4000

_LOCK = threading.Lock()
_TAG_RE = re.compile(r"^\[([^\]]+)\]\s*(.*)$", re.S)


def _write(level: str, tag: str, message: str, trace: str = "",
           extra: dict | None = None) -> None:
    item = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "level": level,
        "tag": tag or "",
        "message": str(message or "")[:600],
        "trace": str(trace or "")[:MAX_TRACE_CHARS],
    }
    if extra:
        item["extra"] = {str(k): str(v)[:200] for k, v in list(extra.items())[:8]}
    line = json.dumps(item, ensure_ascii=False)
    with _LOCK:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_BYTES:
                OLD_PATH.unlink(missing_ok=True)
                LOG_PATH.replace(OLD_PATH)
            with LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
    try:
        print(f"[{level}] [{tag}] {item['message']}")
    except Exception:  # noqa: BLE001
        pass


def error(tag: str, message: str, exc: BaseException | None = None,
          extra: dict | None = None) -> None:
    """记一个异常。传了 exc 就把 traceback 一起存下来。"""
    trace = ""
    if exc is not None:
        trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        if not message:
            message = f"{type(exc).__name__}: {exc}"
    _write("error", tag, message, trace, extra)


def warn(tag: str, message: str, extra: dict | None = None) -> None:
    _write("warn", tag, message, "", extra)


def info(tag: str, message: str, extra: dict | None = None) -> None:
    _write("info", tag, message, "", extra)


def raw_line(message: str, level: str = "warn") -> None:
    """兼容改造前的 print("…[tag] 文案") 写法：自动把开头的 [tag] 拆出来。"""
    text = str(message or "").strip()
    match = _TAG_RE.match(text)
    if match:
        _write(level, match.group(1), match.group(2))
    else:
        _write(level, "app", text)


def tail(limit: int = 100, level: str = "") -> list[dict]:
    """最新的在前。level=error 只看异常。"""
    try:
        limit = min(max(int(limit), 1), 500)
    except (TypeError, ValueError):
        limit = 100
    picked: list[dict] = []
    for path in (LOG_PATH, OLD_PATH):
        if not path.exists():
            continue
        try:
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if level and item.get("level") != level:
                        continue
                    picked.append(item)
        except OSError:
            continue
    picked.reverse()
    return picked[:limit]


def clear() -> bool:
    with _LOCK:
        try:
            LOG_PATH.unlink(missing_ok=True)
            OLD_PATH.unlink(missing_ok=True)
        except OSError:
            return False
    return True
