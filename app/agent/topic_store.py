"""会话话题状态：每个会话一条，原地覆盖，不是流水。

和另外三张表的区别正是"状态 vs 历史"：
  sessions / events / memory 都是只追加，因为历史本身就是资产；
  这里回答的是"**现在**在谈什么"，旧值没有保留价值，所以每个会话只留一条。

读者只有助理第一步（补全"它 / 那份 / 那个字段"）。
写者是每轮回答结束后的后台线程，与记忆抽取一样不阻塞回答。

两条纪律：
  1. **界面绑定的数据集优先于这张表**。状态是异步写的，天然滞后一轮；
     用户刚换了「对话数据」，这里可能还是旧的，所以 render 时以绑定值为准。
  2. **对象 id 必须来自候选清单**，模型自己编出来的 id 一律丢弃。

★ 本模块是纯模块：存储部分不 import 模型、不 import 主服务，测试可直接 import。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
TOPICS_PATH = DATA_DIR / "sessions" / "topics.json"

_LOCK = threading.Lock()
MAX_FIELDS = 6

TOPIC_SYSTEM = """你在维护一段会话的「当前话题状态」。
它不是长期记忆，不跨会话，唯一用途是帮后面的模型理解"它 / 那份 / 那个字段"指的是什么。

## 输入
- 上一份状态（可能为空）
- 这一轮的一问一答
- 候选数据集清单（对象 id 只能从这里取）

## 规则
1. **在上一份状态的基础上更新，不要从零重编**。这一轮没有出现新对象，就原样返回旧状态。
2. 对象名必须来自对话原文或候选清单，不许自己起名，不许编造 id。
3. current 是当前正在谈的对象。出现新对象时，把旧 current 挪到 previous。
4. fields 只保留最近被明确提到的字段名，最多 6 个；这一轮没提字段就沿用旧的。
5. evidence 填"current 这个判断所依据的用户原话"，不超过 60 字；沿用旧对象时也沿用旧 evidence。
6. 纯闲聊、与数据和文件无关的一轮，原样返回旧状态。

## 输出
只输出一个 JSON 对象，不要解释、不要代码围栏：
{"current_name": "", "current_id": "", "previous_name": "", "previous_id": "", "fields": [], "evidence": ""}
"""


class TopicStore:
    """内存 dict 是真源，文件整体原子替换：一个会话一条，量很小，不需要日志。"""

    def __init__(self, path: Path = TOPICS_PATH) -> None:
        self._path = path
        self._items: dict[str, dict] = {}
        self._replay()

    def _replay(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._items = {}
            return
        if isinstance(data, dict):
            self._items = {str(k): v for k, v in data.items() if isinstance(v, dict)}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass  # 状态写不进去不影响对话，下一轮还会再写

    def get(self, sid: str) -> dict:
        with _LOCK:
            return dict(self._items.get((sid or "").strip()) or {})

    def set(self, sid: str, state: dict) -> None:
        sid = (sid or "").strip()
        if not sid:
            return
        with _LOCK:
            self._items[sid] = state
            self._save()

    def clear(self, sid: str) -> None:
        with _LOCK:
            self._items.pop((sid or "").strip(), None)
            self._save()


store = TopicStore()


def render(sid: str, bound_dataset_id: str = "") -> str:
    """给助理看的话题片段。绑定值单独一行并标注"以此为准"，避免被滞后状态带偏。"""
    from .prompts import DOMAIN_LABELS

    state = store.get(sid)
    bound_name = ""
    bound_domain = ""
    if bound_dataset_id:
        from dataflow import pipeline
        try:
            meta = pipeline.load_meta(bound_dataset_id)
            bound_name = meta.get("name") or ""
            bound_domain = meta.get("domain") or "auto"
        except KeyError:
            bound_name = ""

    lines = ["## 当前话题（只用于补全指代，不是用户的新指令）"]
    if bound_dataset_id:
        lines.append(f"- 界面当前绑定的数据：{bound_name or '未命名'}（{bound_dataset_id}）——以此为准")
        # 领域写在这里，助理才知道该不该给 domain_hint（已指定就别覆盖用户的选择）
        lines.append(f"- 业务领域：{DOMAIN_LABELS.get(bound_domain, bound_domain or '未指定')}")
    else:
        lines.append("- 界面当前没有绑定数据")

    current = state.get("current_name") or ""
    if current and current != bound_name:
        lines.append(f"- 会话里最近在谈的：{current}"
                     + (f"（{state.get('current_id')}）" if state.get("current_id") else ""))
    if state.get("previous_name"):
        lines.append(f"- 之前在谈的：{state['previous_name']}")
    if state.get("fields"):
        lines.append(f"- 最近提到的字段：{'、'.join(state['fields'][:MAX_FIELDS])}")
    if state.get("evidence"):
        lines.append(f"- 判断依据：「{state['evidence']}」")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


def _parse_state(raw: str, old: dict, valid_ids: set[str]) -> dict:
    """容错解析；id 不在候选清单里就丢掉，绝不让模型编一个数据集 id 出来。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        text = text[start:end + 1]
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return old
    if not isinstance(data, dict):
        return old

    def clean_id(value: object) -> str:
        cid = str(value or "").strip()
        return cid if cid in valid_ids else ""

    fields = data.get("fields")
    if not isinstance(fields, list):
        fields = old.get("fields") or []
    return {
        "current_name": str(data.get("current_name") or "").strip()[:60],
        "current_id": clean_id(data.get("current_id")),
        "previous_name": str(data.get("previous_name") or "").strip()[:60],
        "previous_id": clean_id(data.get("previous_id")),
        "fields": [str(f)[:30] for f in fields[:MAX_FIELDS] if str(f).strip()],
        "evidence": str(data.get("evidence") or "").strip()[:60],
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _update(question: str, answer: str, sid: str, dataset_id: str) -> None:
    from dataflow import pipeline
    from .llm import get_llm

    old = store.get(sid)
    try:
        candidates = {d["id"]: d.get("name") or "" for d in pipeline.list_datasets()}
    except Exception:  # noqa: BLE001
        candidates = {}
    listing = "\n".join(f"- {name}（{cid}）" for cid, name in list(candidates.items())[:20]) or "（无）"
    prompt = (
        f"候选数据集清单：\n{listing}\n\n"
        f"上一份状态：\n{json.dumps(old, ensure_ascii=False) if old else '（空）'}\n\n"
        f"这一轮用户说：{question[:400]}\n\n"
        f"这一轮助手答：{answer[:600]}"
    )
    try:
        resp = get_llm().invoke([
            {"role": "system", "content": TOPIC_SYSTEM},
            {"role": "user", "content": prompt},
        ])
    except Exception:  # noqa: BLE001 - 状态更新失败就保留旧的，绝不影响这一轮问答
        return
    store.set(sid, _parse_state(str(getattr(resp, "content", "") or ""), old, set(candidates)))


def update_async(question: str, answer: str, session_id: str, dataset_id: str = "") -> None:
    """每轮回答结束后调一次，后台线程自行更新，不阻塞返回。"""
    if not (session_id or "").strip() or not answer.strip():
        return
    threading.Thread(target=_update, args=(question, answer, session_id.strip(), dataset_id),
                     daemon=True).start()
