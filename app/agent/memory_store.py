"""记忆表：跨会话仍然成立的「关于这份数据/这个用户」的信息。

它和事件表（event_store）是两件事，故意不合并：
  · 事件是「发生过什么」，频率高、不用判断、过期就归档；
  · 记忆是「以后还用得上的东西」，要先判断该不该记，写错了会污染之后**每一次**回答，
    而且答案看起来完全正常 —— 用户根本看不出来。

读取只有一个入口：`recall()`。记忆全局互通，不按数据集或 scope 过滤；
先取向量相似度前 K 条，再由 recall.py 精筛，最后把原文注入提示词。
**这里不设分数阈值**：bge-small 对措辞敏感，同一句话换个说法分数会掉到
不相关句子同一档，阈值卡掉的往往正是该命中的那条；改由后面的模型判断是否用得上。

两条写入口径（改提示词之前先读一遍，它错了不会报错，只会安安静静记错东西）：
  1. **记口径，不记数字**。「管理费按部门口径统计，不含事业部」要记；
     「管理费总额 873 万」不要记 —— 下一版数据它就过时了，而记忆不会自己过期。
  2. 记忆带 ts。同类的新记忆可能取代旧的，召回后由提示词明确「冲突时以时间更晚的为准」。

存哪：data/memory/memory.jsonl，一行一条，**一行 = 一条还活着的记忆**。
  · 和事件表的「只追加」故意不同：这个文件的读者是人，删一条却留一行墓碑，
    看的人只会莫名其妙，所以删是整体重写（很少发生）。
  · 不用 SQLite / Redis：几百条记忆，引依赖就是引故障面。

★ 纯模块：不 import 主服务、不加载模型（模型在 remember_turn 里才惰性拿）。
  这样解析和去重这两个真正要反复验的部分，不用等模型、不用起服务就能测。
"""
from __future__ import annotations

from . import applog

import json
import os
import threading
import time
import uuid
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
MEMORY_PATH = DATA_DIR / "memory" / "memory.jsonl"

# 记忆类别定死枚举：自由格式会让「抽得对不对」无从判定，界面上也没法分类展示。
KINDS = ("preference", "fact", "constraint", "conclusion", "correction")

# 一轮最多记几条。保守是这一版的主基调：模型偶尔会把一轮话拆成七八条，
# 与其写进去一堆边角料，不如先卡住上限。
MAX_PER_TURN = 3

# 喂给抽取模型时回答截到多长。抽取要的信息几乎全在用户那句话里，
# 回答只是提供语境（「那它呢」这种指代得靠回答才看得懂）。
MAX_ANSWER_CHARS = 800

# 向量召回取前几条交给模型精筛。**不设阈值**，所以 K 就是唯一的口径。
# 取 8 的理由：
#   · bge-small 措辞敏感，该命中的那条常排在第 3～6 位，只取 2～3 条会漏；
#   · 候选是「id + 原文 + 时间」的短行，8 条约几百字，模型读得起；
#   · 再往上加（20、50）准确率的提升已经很小，反而让精筛更容易挑花眼。
# 真正的把关在下一步：模型只准从这 8 条里挑，挑几条由它自己判断，挑不出来就一条都不注入。
RECALL_TOP_N = 8

EXTRACT_SYSTEM = """你从一轮「数据分析问答」里挑出【以后还用得上】的信息，写成记忆条目。

只记这五类（kind 只能取这五个值）：
  preference —— 用户对分析方式的偏好      例子：「用户希望图表看环比，不要看同比」
  fact       —— 数据本身长期成立的事实    例子：「这份数据的金额单位是万元」
  constraint —— 口径或统计条件的硬约束    例子：「管理费只统计到部门一级，不含事业部」
  conclusion —— 用户已经认可的分析结论    例子：「用户确认华东区下滑主要是渠道结构变化导致」
  correction —— 用户在纠正你的说法        例子：「用户说明这里的订单数已剔除取消单」

★ 记口径和规则，不记具体数字。数字会随数据更新过时，口径不会：
  ✓「管理费按部门口径统计，不含事业部」
  ✗「管理费总额是 873 万」        ← 下一版数据就变了，而记忆不会自己过期

下面这些**一条都不要记**：
  · 能直接从数据里查到的（列名、类型、行数、字段清单）
  · 这一轮回答本身的推理过程
  · 你自己推测出来、用户没说过的
  · 寒暄、感谢、语气词
  · 只说这一次的临时要求（「先看前 10 行」）

⚠️ 大部分轮次里正确的答案是**空数组**，这是正常且常见的，不要为了「有产出」硬凑。
   该不该记只有一个判据：**用户下次提到它，会让你答得更好吗？**
   宁可漏记，也不要记错。

只输出 JSON，不要任何别的话：
{"memories": [{"text": "一句话，单独拿出来也看得懂（用「用户」指代，不要用他/她）", "kind": "fact"}]}

最多 3 条。没有就给 {"memories": []}。"""

PIN_SYSTEM = """用户手工把这一段回答标记为「要记住」。请从中抽出一条最值得长期记住的口径或结论。

规则：
  · 记口径、规则、结论，**不记具体数字**（数字会随数据更新过时）。
  · 不要复述整段回答，压缩成一句话，用「用户」指代。
  · 如果这段内容全是针对本次数据的临时计算、没有可长期复用的东西，返回空数组。

只输出 JSON：
{"memories": [{"text": "一句话", "kind": "conclusion"}]}

kind 取 preference / fact / constraint / conclusion / correction 之一，最多 2 条。"""

_LOCK = threading.Lock()

# 一条记忆最多记多少处轮次引用。用户反复说同一句话时没必要无限累加，
# 留最近这些足够回查「最近一次是在哪说的」。
MAX_TURN_REFS = 20


def _turn_ref(session_id: str, turn_id: str) -> dict | None:
    """轮次引用。缺 session_id 或 turn_id 就不算有效引用，返回 None。"""
    sid = (session_id or "").strip()
    tid = (turn_id or "").strip()
    return {"session_id": sid, "turn_id": tid} if sid and tid else None


def build_extract_messages(question: str, answer: str) -> list[dict]:
    """拼出「让模型抽记忆」的 messages。纯函数，没有网络。

    用户那句话常常是指代性的（「那它呢」），单看它判不出在说什么，所以带上回答当语境；
    但提示词里写明只记用户说的，所以回答本身不会被照抄进去。
    """
    return [
        {"role": "system", "content": EXTRACT_SYSTEM},
        {"role": "user", "content": f"用户问：{question}\n\n你当时的回答：{(answer or '')[:MAX_ANSWER_CHARS]}"},
    ]


def build_pin_messages(answer: str) -> list[dict]:
    return [
        {"role": "system", "content": PIN_SYSTEM},
        {"role": "user", "content": (answer or "")[:2000]},
    ]


def _loads_json_loose(raw) -> object:
    """从模型原始输出里抠出 JSON，抠不出来返回 None。

    要容忍的三种情况都是模型的实际行为：
      · 外面套了 ```json 围栏；· 前后带废话；· 直接吐裸数组。
    """
    if not raw:
        return None
    s = str(raw).strip()
    if s.startswith("```"):
        lines = s.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        pass
    for op, cl in (("{", "}"), ("[", "]")):
        i, j = s.find(op), s.rfind(cl)
        if 0 <= i < j:
            try:
                return json.loads(s[i:j + 1])
            except Exception:  # noqa: BLE001
                continue
    return None


def parse_extraction(raw, limit: int = MAX_PER_TURN) -> list[dict]:
    """把模型输出解析成 [{"text", "kind"}]。

    ★ 解析不出来一律返回 []：记忆是「宁可漏记」的东西，解析失败时唯一安全的默认值
      就是「这一轮什么都没记住」。绝不从半截 JSON 里救字段 —— 救出来的没人验过，
      而它会一直留着。
    """
    data = _loads_json_loose(raw)
    if isinstance(data, dict):
        items = data.get("memories")
    elif isinstance(data, list):
        items = data
    else:
        items = None
    if not isinstance(items, list):
        return []

    out, seen = [], set()
    for item in items:
        if isinstance(item, str):
            text, kind = item, "fact"          # 裸字符串条目：内容比标签值钱
        elif isinstance(item, dict):
            text = item.get("text") or ""
            kind = item.get("kind") or ""
            kind = kind if kind in KINDS else "fact"   # 认不出的 kind 归 fact，别丢内容
        else:
            continue
        text = str(text).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append({"text": text, "kind": kind})
        if len(out) >= max(1, limit):
            break
    return out


def norm_key(text: str) -> str:
    """去重用的比较键：只抹掉「同一句话的不同写法」，绝不抹掉语义。

    折空白 + 小写，**不删空格、不动标点、不算相似度** —— 两件不同的事在向量空间里
    可能比一条该被召回的命中还要像，合错了是静默丢数据，看得见的那边出错才安全。
    """
    return " ".join((text or "").split()).lower()


def _l2norm(vectors: np.ndarray) -> np.ndarray:
    """统一成二维并归一化，之后的点积就是余弦相似度。"""
    vectors = np.asarray(vectors, dtype="float32")
    if vectors.ndim == 1:
        vectors = vectors.reshape(1, -1)
    if vectors.ndim != 2:
        raise ValueError(f"编码器应返回二维向量，实际形状为 {vectors.shape}")
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(lengths, 1e-12)


class MemoryStore:
    def __init__(self, path: Path = MEMORY_PATH) -> None:
        self._path = path
        self._items: list[dict] = []
        # 向量只作内存缓存，不写进供人阅读的 jsonl；重启后按文本重新计算。
        self._vec: dict[str, tuple[str, np.ndarray]] = {}
        self._replay()

    def _replay(self) -> None:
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
                        continue
                    if isinstance(item, dict) and item.get("id") and item.get("text"):
                        self._items.append(item)
        except OSError:
            self._items = []

    def append(self, text: str, scope: str = "global", kind: str = "fact",
               source: dict | None = None) -> str:
        """记一条，返回新 id；文本为空或**全局已有**一模一样的，返回空串。

        去重跨数据集比较：记忆是全局互通的，同一句话不该按数据集分家存两份。
        去重在锁里做：抽取是后台线程，最需要防的恰恰是并发写进来的第二份。

        重复时正文、类别、时间都不动（首次优先），要补「这句话还出现在哪一轮」
        用 link_turn —— 否则同一条记忆的多次出现会被静默吞掉。
        """
        text = (text or "").strip()
        if not text:
            return ""
        scope = scope or "global"
        key = norm_key(text)
        item = {
            "id": uuid.uuid4().hex[:12],
            "scope": scope,
            "kind": kind if kind in KINDS else "fact",
            "text": text,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": source or {},
        }
        with _LOCK:
            for old in self._items:
                if norm_key(old.get("text")) == key:
                    return ""      # 同一句话已经记过：不重复写
            self._items.append(item)
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            except (OSError, TypeError):
                pass               # 落盘失败不影响这一轮问答，内存里已经有了
        return item["id"]

    def link_turn(self, text: str, session_id: str, turn_id: str) -> str:
        """把「这句话还出现在哪一轮」追加到已有记忆的 source.turns 里。

        只追加轮次引用，不动正文、类别和 ts：内容以首次为准，但「在哪几轮说过」
        是累加的历史，丢掉后面几次复述，以后想回查就断了。
        返回被关联的记忆 id；找不到对应记忆返回空串。
        """
        ref = _turn_ref(session_id, turn_id)
        text = (text or "").strip()
        if not ref or not text:
            return ""
        key = norm_key(text)
        with _LOCK:
            for item in self._items:
                if norm_key(item.get("text")) != key:
                    continue
                turns = item.setdefault("source", {}).setdefault("turns", [])
                if ref in turns or len(turns) >= MAX_TURN_REFS:
                    return item["id"]
                turns.append(ref)
                self._rewrite()   # 引用变了要重写文件，这个文件的读者是人，不留双份
                return item["id"]
        return ""

    def turns_of(self, memory_id: str) -> list[dict]:
        """这条记忆关联过哪几轮对话（最新在后）；供「查原始对话」的工具用。"""
        with _LOCK:
            for item in self._items:
                if item.get("id") != memory_id:
                    continue
                return [dict(ref) for ref in
                        ((item.get("source") or {}).get("turns") or [])]
        return []

    def list(self, scope: str = "") -> list[dict]:
        """最新的在前；给 scope 就只列这个 scope（仅用于旧管理接口）。"""
        with _LOCK:
            items = [dict(item) for item in self._items
                     if not scope or item.get("scope") == scope]
        return list(reversed(items))

    def recall(self, query: str, encode, top_n: int = RECALL_TOP_N) -> list[dict]:
        """在**全部记忆**里做向量召回，不看 scope，也不按数据集过滤。

        **不设分数阈值**：候选全部按相似度降序取前 top_n 条，是否真的用得上交给模型判断。
        返回里仍带未四舍五入的 score，只作排查用，不参与取舍。

        encode 由调用方注入，便于不加载模型就测试排序和全局召回。
        编码放在锁外，避免 bge 计算阻塞后台记忆写入；编码后只回写仍活着且文本未变的缓存。
        """
        query = (query or "").strip()
        if not query or top_n <= 0:
            return []
        with _LOCK:
            alive_ids = {item["id"] for item in self._items}
            self._vec = {mid: value for mid, value in self._vec.items() if mid in alive_ids}
            cached = dict(self._vec)
            live = {item["id"]: dict(item) for item in self._items}
        if not live:
            return []

        need = [(mid, item["text"]) for mid, item in live.items()
                if mid not in cached or cached[mid][0] != item["text"]]
        try:
            vectors = _l2norm(np.asarray(
                encode([query] + [text for _, text in need]), dtype="float32"))
        except Exception as exc:  # noqa: BLE001
            applog.raw_line(f"[memory] 召回编码失败，本轮不注入记忆：{exc!r}")
            return []
        if vectors.shape[0] != len(need) + 1:
            applog.raw_line(f"[memory] 编码器返回行数不对（要 {len(need) + 1}，"
                  f"给了 {vectors.shape[0]}），本轮不注入记忆")
            return []
        query_vec = vectors[0]
        fresh = [(mid, text, vector)
                 for (mid, text), vector in zip(need, vectors[1:])]

        with _LOCK:
            alive = {item["id"]: item for item in self._items}
            for mid, text, vector in fresh:
                current = alive.get(mid)
                if current is not None and current["text"] == text:
                    self._vec[mid] = (text, vector)
            snapshots = [
                (dict(item), self._vec[item["id"]][1])
                for item in alive.values()
                if item["id"] in self._vec and self._vec[item["id"]][0] == item["text"]
            ]
        if not snapshots:
            return []

        scores = np.stack([vector for _, vector in snapshots]) @ query_vec
        hits = []
        for (item, _), score in zip(snapshots, scores):
            item["score"] = float(score)  # 只留痕，不参与取舍
            hits.append(item)
        hits.sort(key=lambda item: -item["score"])  # 稳定排序，同分保持文件顺序
        return hits[:top_n]

    def delete(self, mid: str) -> bool:
        """按 id 删一条。整体重写文件 —— 这个文件的读者是人，不留墓碑。"""
        with _LOCK:
            keep = [item for item in self._items if item.get("id") != mid]
            if len(keep) == len(self._items):
                return False
            self._items = keep
            self._vec.pop(mid, None)  # 删除后立即不再参与召回
            self._rewrite()
            return True

    def _rewrite(self) -> None:
        """写临时文件再 os.replace：中途崩了也不会只剩半个文件。"""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                for item in self._items:
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            os.replace(tmp, self._path)
        except (OSError, TypeError):
            pass


# 进程内单例
store = MemoryStore()


def scope_of(dataset_id: str) -> str:
    """数据集记忆挂在数据集上，没有数据集就记到全局。"""
    return (dataset_id or "").strip() or "global"


def _invoke(messages: list[dict]) -> str:
    """调一次模型，只要文本。放这里是为了让上面那些纯函数不被模型依赖牵连。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    from .llm import get_llm

    msgs = []
    for item in messages:
        cls = SystemMessage if item["role"] == "system" else HumanMessage
        msgs.append(cls(content=item["content"]))
    reply = get_llm().invoke(msgs)
    return str(getattr(reply, "content", reply) or "")


def _record_note(stage: str, texts: list[str], dataset_id: str, session_id: str) -> None:
    from .event_store import record

    record("note", dataset_id=dataset_id, session_id=session_id, stage=stage,
           status="ok", payload={"count": len(texts), "texts": texts})


def _extract_and_store(question: str, answer: str, session_id: str,
                       dataset_id: str, turn_id: str) -> None:
    """后台线程里跑抽取。任何失败都只当「这一轮没记住」，绝不冒到主流程。"""
    try:
        items = parse_extraction(_invoke(build_extract_messages(question, answer)))
    except Exception:  # noqa: BLE001
        return
    scope = scope_of(dataset_id)
    ref = _turn_ref(session_id, turn_id)
    saved = []
    for item in items:
        # source.turns 是溯源锚点：以后要「看这条记忆是从哪几轮对话来的」就靠它
        # 回查 sessions.jsonl（session_store.turn）。会话被删后查不到属正常情况。
        mid = store.append(item["text"], scope=scope, kind=item["kind"],
                           source={"turns": [ref] if ref else [], "manual": False})
        if mid:
            saved.append(item["text"])
        elif ref:
            # 去重命中的是「这句话以前说过」：正文不重写，只补一条轮次引用
            store.link_turn(item["text"], session_id, turn_id)
    if saved:
        _record_note("auto", saved, dataset_id, session_id)


def remember_turn(question: str, answer: str, session_id: str = "",
                  dataset_id: str = "", turn_id: str = "") -> None:
    """一轮问答结束后抽取记忆。**不阻塞**：开 daemon 线程，这一轮该返回就返回。"""
    if not (answer or "").strip():
        return
    threading.Thread(
        target=_extract_and_store,
        args=(question, answer, session_id, dataset_id, turn_id),
        daemon=True,
    ).start()


def pin(answer: str, session_id: str = "", dataset_id: str = "") -> list[dict]:
    """手动钉住：用户点了「记住这条」，把这段回答压成一两条长期记忆。

    同步调用（用户按了按钮就该看到结果）；失败返回空列表，由接口层转成提示。
    """
    text = (answer or "").strip()
    if not text:
        return []
    items = parse_extraction(_invoke(build_pin_messages(text)), limit=2)
    scope = scope_of(dataset_id)
    saved = []
    for item in items:
        mid = store.append(item["text"], scope=scope, kind=item["kind"],
                           source={"turns": [], "manual": True})
        if mid:
            saved.append({"id": mid, "text": item["text"], "kind": item["kind"], "scope": scope})
    if saved:
        _record_note("manual", [item["text"] for item in saved], dataset_id, session_id)
    return saved
