"""助理角色的执行与解析。

一次模型调用拿到 {intent, rewritten, ambiguity, clarify}，然后：
- 解析失败一律退回默认值（intent=other、rewritten=原句、不反问），绝不让助理拖垮主流程；
- **反问额度由代码保证**：上一轮是反问时，这一轮即使模型又输出了 clarify 也强制清空，
  降级成"带假设回答"。只靠提示词写"不要重复反问"是挡不住的，
  模型看到历史里那句歧义话会再问一遍。

★ 本模块只在被调用时 import 模型客户端，测试可以直接 import 解析函数。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .assistant_prompts import INTENTS, build_messages
from .llm import LLMNotConfigured, get_llm
from .prompts import known_domains


@dataclass
class AssistResult:
    """助理这一轮的判断结果。默认值就是"什么都没判断出来"的安全形态。"""

    intent: str = "other"
    rewritten: str = ""
    domain_hint: str = ""
    ambiguity: str = ""
    clarify: str = ""
    # 这次任务缺哪些参数（年份 / 付款条件…）。只做提示，不自动反问 ——
    # 反问额度已经由代码卡住，这里再抢一次会变成连续追问。
    missing: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.missing is None:
            self.missing = []


def parse_output(raw: str, question: str) -> AssistResult:
    """容错解析模型输出。

    允许 ```json 围栏、前后废话、字段缺失；intent 不在枚举内一律归 other。
    解析不出来时返回"原句 + other + 不反问"，让后面的流程按没有助理来处理。
    """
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
        return AssistResult(rewritten=question)
    if not isinstance(data, dict):
        return AssistResult(rewritten=question)

    intent = str(data.get("intent") or "").strip()
    if intent not in INTENTS:
        intent = "other"
    # 领域兜底只认有专属提示词的枚举值；模型自造的领域名一律丢弃，避免
    # prepare 映射不到而静默回退通用，用户却以为生效了。
    domain_hint = str(data.get("domain_hint") or "").strip()
    if domain_hint not in known_domains():
        domain_hint = ""
    return AssistResult(
        intent=intent,
        # 空串一律回填原句：下游不需要再判一次" rewritten 为空怎么办 "
        rewritten=str(data.get("rewritten") or "").strip() or question,
        domain_hint=domain_hint,
        ambiguity=str(data.get("ambiguity") or "").strip(),
        clarify=str(data.get("clarify") or "").strip(),
        missing=[str(item).strip() for item in (data.get("missing") or [])
                 if isinstance(item, (str, int, float)) and str(item).strip()][:5],
    )


def run_assistant(question: str, history: list[dict] | None = None,
                  allow_clarify: bool = True, topic: str = "",
                  task: str = "") -> AssistResult:
    """跑助理这一步。allow_clarify=False 表示上一轮已经反问过，本轮禁止再反问。"""
    try:
        resp = get_llm().invoke(build_messages(
            question, history, last_was_clarify=not allow_clarify,
            topic=topic, task=task))
    except LLMNotConfigured:
        raise  # 没配 key 要让接口层报 503，不能吞成"助理没工作"
    except Exception:  # noqa: BLE001 - 助理是附加层，挂了也不能让这轮问答失败
        return AssistResult(rewritten=question)

    result = parse_output(str(getattr(resp, "content", "") or ""), question)
    if not allow_clarify:
        result.clarify = ""
    return result
