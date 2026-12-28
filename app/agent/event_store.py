"""事件表：这台机器上「谁在什么时候对哪份数据做了什么」。

只解决一件事：**把操作留痕**，给界面上的「活动记录」时间线，给排查问题倒推步骤。

为什么不和记忆表合成一张：
  · 事件的读者是人和排查流程 —— 频率高（翻一页数据、跑一层都算），不需要判断
    「该不该记」，过期了直接归档；
  · 记忆的读者是模型 —— 要先判断「这条以后还用得上吗」，写错会污染之后每次回答。
    两类东西的写入纪律完全不同。真混成一张表，召回时几十条「15:32 跑了四层」
    会把「用户只关心华东区」这种真正有用的信息挤掉。

存哪：data/events/events.jsonl，一行一个事件，只追加。
  · 读者是人，出问题能直接 grep；增量追加天然不怕并发（重写一定互相覆盖）。
  · 事件只增不删；按天归档是后面的事，现在不引这个复杂度。

★ 纯模块：不 import 主服务、不加载模型、不碰集群。
  这样写事件的调用点分散在 dataflow 里也不会和 agent.graph 绕成环。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
EVENTS_PATH = DATA_DIR / "events" / "events.jsonl"

# 事件类型定死。定死才能按类型过滤、才能让界面上的图标和文案稳定。
# ★ 故意不含 ask / correction：事件表只记「对文件做了什么」。问答本身在
#   sessions.jsonl 里有全文，事件表再存一份截断版信息量最少、还会无限增长，
#   几十条提问足以把一份数据的处理痕迹淹掉。用户纠正属于记忆（kind=correction）。
EVENT_TYPES = ("upload", "pipeline", "chart", "preview", "note")

# 内存里最多留多少条。文件不受限，这里只管进程内的体积 ——
# 时间线最多看最近几百条，全量堆在内存里只会白白涨。
MAX_IN_MEMORY = 3000

_LOCK = threading.Lock()


class EventStore:
    """内存列表是真源，文件是只追加的日志。"""

    def __init__(self, path: Path = EVENTS_PATH) -> None:
        self._path = path
        self._items: list[dict] = []
        self._replay()

    def _replay(self) -> None:
        """启动时把日志读回来重建内存；文件不存在就是空库。"""
        if not self._path.exists():
            return
        try:
            with self._path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # 坏行跳过：一行脏数据不该让整条时间线消失
                    if isinstance(item, dict) and item.get("id") and item.get("type"):
                        self._items.append(item)
        except OSError:
            self._items = []
            return
        if len(self._items) > MAX_IN_MEMORY:
            self._items = self._items[-MAX_IN_MEMORY:]

    def record(self, etype: str, dataset_id: str = "", session_id: str = "",
               stage: str = "", status: str = "ok",
               payload: dict | None = None) -> str:
        """记一条事件，返回事件 id；类型不认识就什么都不写，返回空串。

        status 用短词：ok / running / failed / skipped。
        payload 放这一件事的细节（行数、图表数、耗时…），别把整段文本塞进来。
        """
        if etype not in EVENT_TYPES:
            return ""
        item = {
            "id": uuid.uuid4().hex[:12],
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "dataset_id": dataset_id or "",
            "session_id": session_id or "",
            "type": etype,
            "stage": stage or "",
            "status": status or "ok",
            "payload": payload or {},
        }
        with _LOCK:
            self._items.append(item)
            if len(self._items) > MAX_IN_MEMORY:
                del self._items[: len(self._items) - MAX_IN_MEMORY]
            self._write(item)
        return item["id"]

    def _write(self, item: dict) -> None:
        """落盘失败只咽下去：记不住一条留痕，不该让上传或出图跟着失败。"""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        except (OSError, TypeError):
            pass

    def list(self, dataset_id: str = "", session_id: str = "",
             limit: int = 100) -> list[dict]:
        """最新的在前。两个过滤条件都是「给了才过滤」。"""
        try:
            limit = min(max(int(limit), 1), 500)
        except (TypeError, ValueError):
            limit = 100
        with _LOCK:
            picked = [
                dict(item) for item in reversed(self._items)
                if (not dataset_id or item.get("dataset_id") == dataset_id)
                and (not session_id or item.get("session_id") == session_id)
            ]
        return picked[:limit]

    def clear_memory_cache(self) -> None:
        """只清内存，不动文件（排查时想看文件从头读一遍）。"""
        with _LOCK:
            self._items = []


# 进程内单例：模块级创建，启动时 replay 一次
store = EventStore()


def record(etype: str, dataset_id: str = "", session_id: str = "",
           stage: str = "", status: str = "ok",
           payload: dict | None = None) -> str:
    """调用点的简写。写事件永远不该抛异常。"""
    try:
        return store.record(etype, dataset_id, session_id, stage, status, payload)
    except Exception:  # noqa: BLE001
        return ""
