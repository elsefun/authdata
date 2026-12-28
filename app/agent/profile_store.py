"""用户画像：一张固定结构的「名片」，每轮都进提示词。

和长期记忆的分工（抄的是 Ocean_chat 的结论，理由同样成立）：
  · 记忆 = 日记：发生过什么，按需召回，可能一条都不给；
  · 画像 = 名片：用户是谁、偏好什么、有什么硬约束，**每轮无条件注入**。
因为每轮都在付预算，画像错了比记忆错了更贵，所以槽位定死、抽取从严、总长有上限。

三处刻意的设计：
  1. **槽位是封闭枚举**（SLOTS）。自由格式没法判断抽得对不对，面板也没法稳定排版。
  2. **每个叶子存一串历史，最新的生效**。删掉最新那条就回到上一条 ——「回滚」
     不需要另做版本机制，因为生效值本来就定义成最新那条。
  3. **去重跨槽位**：同一句话只许待在一个槽位。「用户在做华东区的分析」既算关注
     又算硬约束，那不是两件事，是一件事被贴了两个标签。

存哪：data/profile/profile.json，一个 JSON 对象，整体重写（临时文件 + os.replace）。
  · 和记忆的 jsonl 故意不同：这份文档只有一份，必须整体读写；
  · indent=2：读者是人，面板坏了还得靠 cat 出来核。
  · 不落向量：画像不按相似度取，每轮全给。

★ 纯模块：不 import 主服务、不加载模型（模型在 after_turn / refresh 里才惰性拿）。
  这样槽位、解析、去重、注入文本这些要反复验的部分，不用起服务就能测。
"""
from __future__ import annotations

from . import applog

import json
import os
import threading
import time
import uuid
from pathlib import Path

from .memory_store import _loads_json_loose, norm_key

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
PROFILE_PATH = DATA_DIR / "profile" / "profile.json"

# 槽位：模块内部统一用点号路径寻址，一个地址空间。
SLOTS = (
    "identity.role",             # 身份：分析师 / 学生 / 运营
    "identity.domain",           # 业务领域：电商 / 财务 / 科研
    "identity.level",            # 熟练程度：入门 / 熟练
    "interests",                 # 常关注的分析主题（多值）
    "preferences.answer_style",  # 要什么风格的答案
    "preferences.language",      # 要什么语言
    "preferences.length",        # 要什么篇幅
    "constraints",               # 硬约束（多值）：数据环境、不能做的事
    "corrections",               # 纠正过我的做法（多值）
)

# 多值槽位注入时取最新几条；单值槽位只取最新 1 条。
LIST_SLOTS = ("interests", "constraints", "corrections")

# 槽位名和中文说法必须成对改：散成两份就会出现「面板上少一行」这种不报错的病。
SLOT_LABELS = {
    "identity.role": "身份",
    "identity.domain": "业务领域",
    "identity.level": "熟练程度",
    "interests": "关注主题",
    "preferences.answer_style": "回答风格",
    "preferences.language": "语言",
    "preferences.length": "篇幅",
    "constraints": "硬约束",
    "corrections": "纠正过的",
}

MAX_EFFECTIVE = 6      # 多值槽位注入上限
MAX_HISTORY = 32       # 每个叶子留多少条历史（给回滚用）
MAX_BLOCK_CHARS = 600  # 注入文本总长上限：画像每轮都在付，没有天花板就是越用越贵
MAX_PER_EXTRACT = 4    # 一次抽取最多记几条
MAX_FEED_TURNS = 12    # 喂给抽取模型的轮数
MAX_FEED_CHARS = 400   # 每轮正文截断
MIN_TURNS_TO_EXTRACT = 3  # 距离上次抽取涨够几轮才再抽一次

PROFILE_SYSTEM = """你从【一段对话】里挑出【用户是个什么人】的信息，填进固定槽位。

★ 你要填的是「名片」，不是「日记」：
  名片 = 用户本人固有的属性（他是谁、偏好什么、有什么硬约束），过一个月仍然成立；
  日记 = 这一段时间发生过什么（在做哪个分析、聊过哪些数据），那些归【长期记忆】，不归你。

slot 只能取下面这 9 个值（必须逐字一致）：
  identity.role              用户是什么身份      例子：「数据分析师」「学生」
  identity.domain            用户做什么业务      只写行业或职能，如「电商」「财务分析」；
                                                 具体的分析主题放 interests，别塞这里
  identity.level             用户的熟练程度      例子：「入门」「熟练」
  interests                  常关注的分析主题    例子：「渠道结构」「用户留存」
  preferences.answer_style   要什么风格的答案    例子：「先给结论」「要说清口径」
  preferences.language       要什么语言          例子：「中文」
  preferences.length         要什么篇幅          例子：「尽量短」「可以详细」
  constraints                用户的硬约束        算力/环境/权限限制都算，例如：
                                                 「只有单机四核，跑不了集群」「不能动生产库」
  corrections                纠正过我的做法      例子：「不要用同比，这里要看环比」

★★ 条数有限时，按这个顺序保留（前面的更重要）：
   硬约束 > 纠正过的 > 回答风格/语言/篇幅 > 身份/业务领域 > 关注主题。
   所以 interests 一次最多记 1 条（挑最具体的那个），别用主题把硬约束挤掉。

★★ 只记录**用户自己说过的**。下面这些一条都不要记：
  · 你推测出来的（用户没明说，就是你猜的）—— 这是最常见的错法
  · 数据集本身的事实（行数、列名、金额单位）—— 那些在数据画像里，每轮都有
  · 你自己回答里说过的话
  · 寒暄、感谢、语气词
  · 一次性的临时要求（「先看前 10 行」）—— 那属于这一轮的指令，不是偏好

⚠️ 大部分对话里正确的答案是**空数组**，这是正常且常见的。
   一条错的画像会污染**以后每一轮**回答，而用户看不出来。宁可漏，也不要错。

value 写成**一句话的一小截**（用「用户」指代，不要用他/她），不要带换行。

只输出 JSON，不要任何别的话：
{"profile": [{"slot": "identity.role", "value": "数据分析师"}]}

最多 4 条。没有就给 {"profile": []}。"""

_LOCK = threading.Lock()


def _flat(text, limit: int | None = None) -> str:
    """压成一行短语。写在**存储层**是因为换行能伪造 system 提示词段落（不可信输入）。"""
    s = " ".join(str(text or "").split())
    return s[:limit] if limit else s


def dialog_text(messages: list[dict]) -> str:
    """把最近几轮消息拼成「用户：… / 助手：…」；只取最近 MAX_FEED_TURNS 轮。"""
    msgs = list(messages or [])[-(MAX_FEED_TURNS * 2):]
    lines = []
    for msg in msgs:
        role = "用户" if (msg.get("role") or "") == "user" else "助手"
        lines.append(f"{role}：{_flat(msg.get('content'), MAX_FEED_CHARS)}")
    return "\n".join(lines) or "（这一段还没有对话）"


def build_messages(messages: list[dict], known_memories: list[str] | None = None) -> list[dict]:
    """拼出「让模型抽画像」的 messages。纯函数，没有网络。

    带上已有长期记忆：模型看不到 memory.jsonl，不告诉它「这件事已经记过了」，
    它一定会把「用户在做某个分析」再写进画像。
    """
    known = "\n".join("  · " + _flat(m) for m in (known_memories or [])[:30])
    return [
        {"role": "system", "content": PROFILE_SYSTEM},
        {"role": "user",
         "content": f"【已经记在长期记忆里的】\n{known or '（还没有长期记忆）'}"
                    f"\n\n【这一段对话】\n{dialog_text(messages)}"},
    ]


def parse(raw) -> list[dict]:
    """解析成 [{"slot","value"}]。解析不出来一律 []，绝不从半截 JSON 里救字段。

    槽位不在 SLOTS 里的**直接丢**：记忆的 kind 错了可以退化成 fact（内容还在），
    画像的槽位错了没有安全的地方放 —— 放错会以错的措辞注入每一轮。
    """
    data = _loads_json_loose(raw)
    if isinstance(data, dict):
        items = data.get("profile")
    elif isinstance(data, list):
        items = data
    else:
        items = None
    if not isinstance(items, list):
        return []

    out, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            continue
        slot = str(item.get("slot") or "").strip()
        value = _flat(item.get("value"))
        if slot not in SLOTS or not value:
            continue
        key = norm_key(value)
        if key in seen:
            continue
        seen.add(key)
        out.append({"slot": slot, "value": value})
        if len(out) >= MAX_PER_EXTRACT:
            break
    return out


def turns_since(n_turns: int, sid: str, watermark: dict) -> int:
    """这段会话距离上次抽画像涨了几轮。sid 对不上就当作一条都没抽过。"""
    n = max(0, int(n_turns or 0))
    if not isinstance(watermark, dict) or watermark.get("sid") != (sid or ""):
        return n
    try:
        done = int(watermark.get("n_turns") or 0)
    except (TypeError, ValueError):
        return n
    return max(0, n - done)


def _leaf(block: dict, slot: str, create: bool = False) -> list:
    """按点号路径取槽位列表；create=False 时不动 block。"""
    parts = slot.split(".")
    node = block
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            if not create:
                return []
            nxt = {}
            node[part] = nxt
        node = nxt
    leaf = node.get(parts[-1])
    if not isinstance(leaf, list):
        if not create:
            return []
        leaf = []
        node[parts[-1]] = leaf
    return leaf


def _put_leaf(block: dict, slot: str, leaf: list) -> None:
    """整个槽位替换；空的就把这一支摘掉，不在文件里留空壳。"""
    parts = slot.split(".")
    node = block
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            if not leaf:
                return
            nxt = {}
            node[part] = nxt
        node = nxt
    if leaf:
        node[parts[-1]] = leaf
    else:
        node.pop(parts[-1], None)
        if len(parts) == 2 and not node:
            block.pop(parts[0], None)


def _clean_entry(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    eid, value = entry.get("id"), _flat(entry.get("value"))
    if not eid or not value:
        return None
    return {"id": str(eid), "value": value,
            "ts": str(entry.get("ts") or ""),
            "source_turn": str(entry.get("source_turn") or "")}


class ProfileStore:
    """单人使用：顶层就是一个槽位块，不再套 uid 那一层。"""

    def __init__(self, path: Path = PROFILE_PATH) -> None:
        self._path = path
        self._doc: dict = {}
        self._replay()

    def _replay(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as exc:
            applog.raw_line(f"[profile] 读盘失败，从空白画像开始：{exc!r}")
            return
        if not isinstance(data, dict):
            print("[profile] 文件顶层不是对象，从空白画像开始")
            return
        # 先原样收进来（含看不懂的键、含 _watermark），再逐个槽位清洗
        clean = {k: v for k, v in data.items() if k not in {s.split(".")[0] for s in SLOTS}}
        if not isinstance(clean.get("_watermark"), dict):
            clean.pop("_watermark", None)
        for slot in SLOTS:
            entries = [e for e in (_clean_entry(x) for x in _leaf(data, slot)) if e]
            _put_leaf(clean, slot, entries)
        self._doc = clean

    def _save(self) -> None:
        """整体重写 + os.replace：中途崩了不会只剩半个文件。失败只打印，不打断问答。"""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(self._doc, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self._path)
        except (OSError, TypeError) as exc:
            applog.raw_line(f"[profile] 落盘失败（内存已生效，文件没跟上）：{exc!r}")

    def add(self, slot: str, value: str, source_turn: str = "") -> str:
        """记一条，返回 id；槽位不认识 / 值为空 / 已经有一模一样的 → 返回空串。

        去重**跨槽位**：同一句话只许待在一个槽位，撞上就保留先写的那条。
        重复时不动已有条目（不刷 ts）：一刷新就从「只追加」变成「改已有」。
        """
        slot = (slot or "").strip()
        value = _flat(value)
        if slot not in SLOTS or not value:
            return ""
        key = norm_key(value)
        with _LOCK:
            for other in SLOTS:
                for entry in _leaf(self._doc, other):
                    if norm_key(entry["value"]) == key:
                        return ""
            entry = {"id": uuid.uuid4().hex[:12], "value": value,
                     "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "source_turn": str(source_turn or "")}
            leaf = _leaf(self._doc, slot, create=True)
            leaf.append(entry)
            if len(leaf) > MAX_HISTORY:
                del leaf[0]
            self._save()
        return entry["id"]

    def delete(self, entry_id: str) -> bool:
        """按 id 删一条。删掉单值槽位最新那条 = 回滚到上一条。"""
        with _LOCK:
            for slot in SLOTS:
                leaf = _leaf(self._doc, slot)
                keep = [e for e in leaf if e["id"] != entry_id]
                if len(keep) == len(leaf):
                    continue
                _put_leaf(self._doc, slot, keep)
                self._save()
                return True
        return False

    def effective(self) -> dict:
        """给注入用：{槽位: [生效条目]}，空槽位不出现，顺序按 SLOTS 固定。"""
        with _LOCK:
            out = {}
            for slot in SLOTS:
                entries = [dict(e) for e in _leaf(self._doc, slot)]
                if not entries:
                    continue
                out[slot] = entries[-MAX_EFFECTIVE:] if slot in LIST_SLOTS else entries[-1:]
            return out

    def keys(self) -> set[str]:
        """生效值的 norm_key 集合，给「记忆让路」用：同一条事实不注入两遍。"""
        return {norm_key(e["value"]) for es in self.effective().values() for e in es}

    def entries(self) -> list[dict]:
        """给面板用：全部条目（含历史），带 effective 标记，新的在前。"""
        eff_ids = {e["id"] for es in self.effective().values() for e in es}
        with _LOCK:
            rows = []
            for slot in SLOTS:
                for entry in reversed(_leaf(self._doc, slot)):
                    rows.append({"slot": slot, "label": SLOT_LABELS.get(slot, slot),
                                 "id": entry["id"], "value": entry["value"],
                                 "ts": entry["ts"], "source_turn": entry.get("source_turn") or "",
                                 "effective": entry["id"] in eff_ids})
            return rows

    def render(self) -> str:
        """每轮注入的画像区块；空画像返回空串（不写「暂无画像」让人误以为记过）。"""
        eff = self.effective()
        if not eff:
            return ""
        lines = ["## 用户画像（长期背景，只作参考）",
                 "与用户本轮明确说法冲突时以本轮为准；与当前数据快照冲突时以数据为准；"
                 "与当前问题无关就忽略。"]
        for slot in SLOTS:
            entries = eff.get(slot) or []
            if not entries:
                continue
            values = "；".join(e["value"] for e in entries)
            lines.append(f"- {SLOT_LABELS.get(slot, slot)}：{values}")
            if sum(len(line) for line in lines) > MAX_BLOCK_CHARS:
                lines.append("（画像超出字数预算，后续条目未列出）")
                break
        return "\n".join(lines)

    def watermark(self) -> dict:
        with _LOCK:
            wm = self._doc.get("_watermark")
            return dict(wm) if isinstance(wm, dict) else {}

    def set_watermark(self, sid: str, n_turns: int) -> None:
        """记下抽到哪了。**只在抽取成功之后调**，失败就让它下一轮重试。"""
        with _LOCK:
            self._doc["_watermark"] = {"sid": sid or "", "n_turns": int(n_turns or 0),
                                       "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
            self._save()


store = ProfileStore()


def _invoke(messages: list[dict]) -> str:
    from langchain_core.messages import HumanMessage, SystemMessage

    from .llm import get_llm

    msgs = [SystemMessage(content=messages[0]["content"]),
            HumanMessage(content=messages[1]["content"])]
    reply = get_llm().invoke(msgs)
    return str(getattr(reply, "content", reply) or "")


def refresh(session_id: str, messages: list[dict], known_memories: list[str] | None = None,
            source_turn: str = "") -> list[dict]:
    """同步抽一次画像（面板上的「重新分析」用）。失败返回空列表。"""
    if not session_id or not messages:
        return []
    items = parse(_invoke(build_messages(messages, known_memories)))
    saved = []
    for item in items:
        if store.add(item["slot"], item["value"], source_turn=source_turn):
            saved.append(item)
    if saved:
        store.set_watermark(session_id, len(messages) // 2)
    return saved


def after_turn_async(session_id: str, known_memories: list[str] | None = None) -> None:
    """一轮问答结束后调一次；涨够 MIN_TURNS_TO_EXTRACT 轮才真去抽，不阻塞回答。"""
    def work() -> None:
        try:
            from .session_store import store as session_store

            messages = session_store.recent(session_id, turns=MAX_FEED_TURNS,
                                            max_chars=MAX_FEED_CHARS)
            n_turns = len(messages) // 2
            if turns_since(n_turns, session_id, store.watermark()) < MIN_TURNS_TO_EXTRACT:
                return
            refresh(session_id, messages, known_memories)
        except Exception as exc:  # noqa: BLE001 - 画像更新失败不该影响任何事
            applog.raw_line(f"[profile] 本轮画像更新失败（跳过）：{exc!r}")

    if not (session_id or "").strip():
        return
    threading.Thread(target=work, daemon=True).start()
