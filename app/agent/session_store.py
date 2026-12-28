"""短期记忆：服务端会话历史。

只解决一件事：**给模型看的那段历史由服务端统一管**，前端不再每轮回传。

为什么不全交给前端的 localStorage：
  · 前端要显示的东西多（上传面板、图表入口、处理进度），模型只该拿到纯文本；
  · 每轮回传多少条、每条截多长，属于模型侧的预算问题，不该由前端写死；
  · 后面的长期记忆要归属到会话（sid），身份得先在服务端立起来。

存哪：data/sessions/sessions.jsonl，一行一条消息，只追加。
  · 阅读者是程序，所以用事件流；增量追加天然不怕并发（重写一定会互相覆盖）。
  · 不用 SQLite / Redis：单机几百条，引依赖就是引故障面。

★ 本模块是纯模块：不 import 主服务、不加载模型、不碰集群。
  这样测试可以直接 import，不用起服务、不用等 WSL。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
SESSIONS_PATH = DATA_DIR / "sessions" / "sessions.jsonl"

# 一段会话喂给模型的历史预算。**单位是字符数，不是 token**：
# 中文约 1 字 ≈ 1 token，按字数截断足够准，而且省掉每轮一次切词的开销。
# 5 轮 × 2 条 × 单条上限 800 字 = 8000 字，所以总预算也定 8000：
# 正常情况下一条不丢，只有单条特别长时才从最老的一轮开始整轮裁。
HISTORY_MAX_CHARS = 8000
# 最近几轮无论多长都保留
HISTORY_KEEP_TURNS = 5
# 单条消息默认截断长度（字）
ITEM_MAX_CHARS = 800

_LOCK = threading.Lock()


class SessionStore:
    """内存 dict 是真源，文件是只追加的日志。"""

    def __init__(self, path: Path = SESSIONS_PATH) -> None:
        self._path = path
        self._segs: dict[str, list[dict]] = {}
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
                        continue  # 坏行直接跳过，不让一行脏数据毁掉整个历史
                    sid = str(item.get("sid") or "")
                    role = str(item.get("role") or "")
                    text = item.get("text")
                    if not sid or role not in ("user", "assistant") or not isinstance(text, str):
                        continue
                    self._segs.setdefault(sid, []).append({
                        "role": role,
                        "content": text,
                        "ts": float(item.get("ts") or 0),
                        "kind": str(item.get("kind") or ""),
                        "turn_id": str(item.get("turn_id") or ""),
                    })
        except OSError:
            # 读不到就当作空库启动，不影响对话；写入时还会再建一次目录
            self._segs = {}

    def append(self, sid: str, role: str, text: str, kind: str = "",
               turn_id: str = "") -> bool:
        """追加一条消息。sid 为空或文本为空时不记，返回是否写入。

        kind 用来标记特殊消息，目前只有 "clarify"（这一轮是反问）。
        它是「上一轮是不是反问」的唯一判断依据，反问额度靠它由代码保证。

        turn_id 是这一轮的标识，**同一轮的用户消息和助手消息用同一个值**。
        长期记忆靠它指回原始对话（见 memory_store 的 source），所以必须由调用方
        在写两条消息之前生成一次，不能各写各的。
        """
        sid = (sid or "").strip()
        text = (text or "").strip()
        if not sid or not text or role not in ("user", "assistant"):
            return False
        stamp = time.time()
        with _LOCK:
            self._segs.setdefault(sid, []).append(
                {"role": role, "content": text, "ts": stamp,
                 "kind": kind, "turn_id": turn_id})
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(
                        {"sid": sid, "role": role, "text": text, "ts": stamp,
                         "kind": kind, "turn_id": turn_id},
                        ensure_ascii=False,
                    ) + "\n")
            except OSError:
                # 落盘失败不该把这一轮问答拖下水：内存里已经有了，进程活着就还能用
                pass
        return True

    def turn(self, sid: str, turn_id: str) -> dict | None:
        """按轮取回一问一答，给「查原始对话」这类工具用；找不到返回 None。

        找不到的两种正常情况：会话被用户删了（记忆还在，但原始记录没了），
        或者这条记忆是手工钉的、本来就没有对应轮次。调用方要能区分出「已删除」，
        不要把它当成错误，更不能编一段对话出来。
        """
        sid = (sid or "").strip()
        turn_id = (turn_id or "").strip()
        if not sid or not turn_id:
            return None
        with _LOCK:
            msgs = [dict(m) for m in self._segs.get(sid, []) if m.get("turn_id") == turn_id]
        if not msgs:
            return None
        user = next((m for m in msgs if m["role"] == "user"), None)
        assistant = next((m for m in msgs if m["role"] == "assistant"), None)
        return {
            "session_id": sid,
            "turn_id": turn_id,
            "user": (user or {}).get("content") or "",
            "assistant": (assistant or {}).get("content") or "",
            "ts": (user or msgs[0]).get("ts") or 0,
        }

    def last_assistant_kind(self, sid: str) -> str:
        """最后一条助手消息的 kind。上一轮是反问时返回 "clarify"。"""
        with _LOCK:
            for msg in reversed(self._segs.get((sid or "").strip(), [])):
                if msg["role"] == "assistant":
                    return msg.get("kind") or ""
        return ""

    def history(self, sid: str) -> list[dict]:
        """这段会话的全部消息（副本），形状只有 role/content。"""
        with _LOCK:
            return [{"role": m["role"], "content": m["content"]}
                    for m in self._segs.get((sid or "").strip(), [])]

    def recent(self, sid: str, turns: int | None = None,
               max_chars: int = ITEM_MAX_CHARS,
               budget: int = HISTORY_MAX_CHARS) -> list[dict]:
        """按预算裁好的短历史，给模型用。

        两条纪律：
          1. **成对丢**：从最老的一轮开始整轮丢（user + assistant 一起），
             只丢一条会剩个孤立的 assistant 开头，模型会以为该它接话。
          2. **最近 KEEP_TURNS 轮保底**：预算再紧也不动，否则模型连上一句都不记得。
        """
        msgs = self.history(sid)
        if not msgs:
            return []
        keep = (turns if turns is not None else HISTORY_KEEP_TURNS) * 2
        while len(msgs) > keep and _chars(msgs) > budget:
            del msgs[0:2]
        return [{"role": m["role"], "content": m["content"][:max_chars]} for m in msgs]

    def search(self, keyword: str, limit: int = 8) -> list[dict]:
        """按关键词翻历史：空格分隔的多个词全部命中才算（类似 AND）。

        不做正则：让模型写正则既不可靠也不安全，用户要的只是「找提到过 X 的对话」。
        返回消息级结果，最新的在前；按轮次分组由调用方做。
        """
        terms = [t for t in str(keyword or "").lower().split() if t]
        if not terms:
            return []
        try:
            limit = min(max(int(limit or 8), 1), 20)
        except (TypeError, ValueError):
            limit = 8

        hits: list[dict] = []
        with _LOCK:
            for sid, msgs in self._segs.items():
                for msg in msgs:
                    text = str(msg.get("content") or "")
                    low = text.lower()
                    if all(term in low for term in terms):
                        hits.append({
                            "session_id": sid,
                            "turn_id": str(msg.get("turn_id") or ""),
                            "role": msg["role"],
                            "text": text,
                            "ts": float(msg.get("ts") or 0),
                        })
        hits.sort(key=lambda item: item["ts"], reverse=True)
        return hits[:limit]

    def clear(self, sid: str) -> None:
        """删掉一段会话（前端删对话时调）。只改内存，日志里的旧行留着不追。"""
        with _LOCK:
            self._segs.pop((sid or "").strip(), None)

    def stats(self, sid: str) -> dict:
        msgs = self.history(sid)
        return {"sid": sid, "messages": len(msgs), "chars": _chars(msgs)}


def _chars(msgs: list[dict]) -> int:
    return sum(len(str(m.get("content") or "")) for m in msgs)


def new_turn_id() -> str:
    """一轮的标识。由调用方在写这一轮消息**之前**生成一次，两条消息共用。"""
    return uuid.uuid4().hex[:12]


# 进程内单例：模块级创建，启动时 replay 一次
store = SessionStore()
