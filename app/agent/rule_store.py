"""业务规则库：这个业务怎么定义、什么算合规。

和另外几张表的分工：
  · 规则库（rules.jsonl）：组织的业务约定，谁用都成立（「GMV 不含未支付订单」）；
  · 长期记忆（memory.jsonl）：**这个人**说过的判断，换个人可能不成立；
  · 用户画像（profile.json）：这个人怎么做事、喜欢什么形式。

为什么不和记忆合成一张：
  归属不同（团队 vs 个人）、冲突解法不同（以权威为准 vs 以时间晚为准）、
  召回方式不同（关键词 + 作用域 vs 向量）。混在一张表只能选一种规则，另一类必错。

规则按「什么时候必须生效」分四类，这是它和记忆最大的区别：
  · strict  ：红线，每轮都注入，不依赖任何匹配（金额统一万元）
  · domain  ：挂在某个业务领域上，当前数据集属于该领域就注入（医疗不做诊断建议）
  · dataset ：挂在某份数据上，界面绑定它时注入（这份合同超 100 万要标注）
  · topic   ：只有谈到相关话题才需要，先用关键词捞出候选，再让模型挑

为什么 topic 也要模型参与：关键词只能捞出「字面相关」的候选，里面常夹着
同行业但用不上的规则；让模型按「这条会不会改变本次结论」再筛一遍，
比直接注入前 3 条更准。而 strict / domain / dataset 不给模型筛的机会 ——
它们漏掉就是越界，宁多不少。

存储：data/rules/rules.jsonl，一行一条。
"""
from __future__ import annotations

from . import applog

import json
import re
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
RULES_PATH = DATA_DIR / "rules" / "rules.jsonl"

KINDS = ("strict", "domain", "dataset", "topic")

MAX_CANDIDATES = 8       # topic 规则先捞几条候选给模型挑
MAX_TOPIC_PICK = 3       # 模型最多能选几条
MAX_STRICT = 3           # 红线类上限
MAX_DOMAIN = 3
MAX_DATASET = 2
MAX_TEXT_CHARS = 160
MAX_RENDER_CHARS = 700

_LOCK = threading.Lock()

SELECT_SYSTEM = """你在为当前问题挑选需要遵守的业务规则。

候选是用关键词捞出来的，没有相似度保证，里面通常夹着不相关的条目。
只输出 JSON：{"ids": ["a1", "b2"]}，一条都不需要就输出 {"ids": []}。

判断标准只有一条：**这条规则会不会改变本次回答的结论或做法？**
- 只是同行业、同话题但这次用不上，不要选。
- 拿不准时倾向不选：规则太多会冲淡真正要遵守的那几条。
- 不许编造 id，只能用候选里出现的。
"""


def _bigrams(text: str) -> set[str]:
    """中文没有空格，用二元字组做粗粒度匹配：不引分词库，也足够准。"""
    clean = re.sub(r"[\s，。、；：（）()「」《》\-—_/]+", "", str(text or "").lower())
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


class RuleStore:
    """规则条数少、读取频率高，整份放内存，增删时整份重写。"""

    def __init__(self, path: Path = RULES_PATH) -> None:
        self._path = path
        self._items: list[dict] = []
        self._last: dict = {}
        self._read()

    def _read(self) -> None:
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
                    if not (isinstance(item, dict) and item.get("id") and item.get("text")):
                        continue
                    # 兼容上一版：always=true 等价于 strict
                    if "kind" not in item:
                        item["kind"] = "strict" if item.get("always") else "topic"
                    if item["kind"] not in KINDS:
                        item["kind"] = "topic"
                    self._items.append(item)
        except OSError:
            self._items = []

    def _rewrite(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                "\n".join(json.dumps(item, ensure_ascii=False) for item in self._items)
                + ("\n" if self._items else ""), encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            pass

    def add(self, text: str, kind: str = "topic", target: str = "",
            tags: list[str] | None = None) -> str:
        """新增一条规则，返回 id；重复或超量返回空串。"""
        body = " ".join(str(text or "").split())[:MAX_TEXT_CHARS]
        if not body:
            return ""
        if kind not in KINDS:
            kind = "topic"
        need_target = kind in ("domain", "dataset")
        target = str(target or "").strip()[:48]
        if need_target and not target:
            return ""      # 没挂到具体领域/数据集上，这条规则永远不会生效
        with _LOCK:
            if any(item.get("text") == body for item in self._items):
                return ""
            item = {
                "id": uuid.uuid4().hex[:10],
                "text": body,
                "kind": kind,
                "target": target if need_target else "",
                "tags": [str(tag).strip() for tag in (tags or []) if str(tag).strip()][:5],
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self._items.append(item)
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return item["id"]

    def remove(self, rule_id: str) -> bool:
        with _LOCK:
            left = [item for item in self._items if item.get("id") != (rule_id or "").strip()]
            if len(left) == len(self._items):
                return False
            self._items = left
            self._rewrite()
        return True

    def list(self) -> list[dict]:
        with _LOCK:
            return [dict(item) for item in reversed(self._items)]

    def last(self) -> dict:
        """上一轮注入了什么、跳过了什么，排查「明明写了规则却越界」时先看它。"""
        return dict(self._last)

    def select(self, question: str, domain: str = "", dataset_id: str = "",
               allow_llm: bool = True) -> dict:
        """按作用域取规则并渲染成提示词片段，返回注入结果（写进 _last）。

        strict / domain / dataset 不看问句，只要作用域对上就注入；
        topic 先用关键词捞候选，再由模型挑（allow_llm=False 时直接取分数最高的两条）。
        """
        with _LOCK:
            items = [dict(item) for item in self._items]

        strict = [i for i in items if i.get("kind") == "strict"][-MAX_STRICT:]
        domain_rules = [i for i in items
                        if i.get("kind") == "domain" and domain
                        and i.get("target") == domain][-MAX_DOMAIN:]
        dataset_rules = [i for i in items
                         if i.get("kind") == "dataset" and dataset_id
                         and i.get("target") == dataset_id][-MAX_DATASET:]

        candidates = self._topic_candidates(items, question)
        picked_ids: list[str] = []
        if candidates:
            if allow_llm:
                picked_ids = self._select_by_llm(question, candidates)
            if not picked_ids:
                picked_ids = [item["id"] for item in candidates[:2]]

        by_id = {item["id"]: item for item in candidates}
        topic_rules = [by_id[tid] for tid in picked_ids if tid in by_id][:MAX_TOPIC_PICK]

        chosen = strict + domain_rules + dataset_rules + topic_rules
        skipped = [item["id"] for item in items if item["id"] not in {c["id"] for c in chosen}]
        self._last = {
            "strict": [i["id"] for i in strict],
            "domain": [i["id"] for i in domain_rules],
            "dataset": [i["id"] for i in dataset_rules],
            "topic_candidates": [i["id"] for i in candidates],
            "topic_picked": [i["id"] for i in topic_rules],
            "skipped": skipped[:20],
            "scope_domain": domain or "",
            "scope_dataset": dataset_id or "",
        }

        if not chosen:
            return {"block": "", **self._last}

        lines = ["## 业务规则（组织约定，优先于通用做法）",
                 "与本轮用户明确说法冲突时，先指出冲突，再按用户当轮要求执行。"]
        for item in chosen:
            lines.append(f"- {item['text']}")
        block = "\n".join(lines)[:MAX_RENDER_CHARS]
        return {"block": block, **self._last}

    def _topic_candidates(self, items: list[dict], question: str) -> list[dict]:
        query = _bigrams(question)
        if not query:
            return []
        scored = []
        for item in items:
            if item.get("kind") != "topic":
                continue
            overlap = len(query & _bigrams(item.get("text") or ""))
            tags = " ".join(item.get("tags") or [])
            if tags:
                overlap += len(query & _bigrams(tags))
            if overlap >= 2:      # 只命中一个二元组基本是噪声
                scored.append((overlap, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:MAX_CANDIDATES]]

    @staticmethod
    def _select_by_llm(question: str, candidates: list[dict]) -> list[str]:
        """让模型从候选里挑；失败就返回空，由调用方回退到按分数取前两条。"""
        try:
            from langchain_core.messages import HumanMessage, SystemMessage

            from .llm import get_llm

            listing = "\n".join(
                f"- [{item['id']}] {item['text']}" for item in candidates)
            reply = get_llm().invoke([
                SystemMessage(content=SELECT_SYSTEM),
                HumanMessage(content=f"当前问题：{question}\n\n候选规则：\n{listing}"),
            ])
            text = str(getattr(reply, "content", "") or "")
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                return []
            data = json.loads(text[start:end + 1])
            ids = data.get("ids") if isinstance(data, dict) else []
            valid = {item["id"] for item in candidates}
            return [str(x) for x in (ids or []) if str(x) in valid]
        except Exception as exc:  # noqa: BLE001 - 规则精筛失败不该影响回答
            applog.raw_line(f"[rules] 规则精筛失败，改用关键词排序：{exc!r}")
            return []


# 进程内单例
store = RuleStore()
