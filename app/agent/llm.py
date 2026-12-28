"""DeepSeek 模型接入。

DeepSeek 官方接口兼容 OpenAI 协议，用 langchain_openai.ChatOpenAI 指一下 base_url 即可，
不必额外安装 langchain-deepseek。Key 从环境变量读，不写进代码。
"""
from __future__ import annotations

import os
from functools import lru_cache

from langchain_openai import ChatOpenAI

DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"
API_KEY_ENV = "DEEPSEEK_API_KEY"


class LLMNotConfigured(RuntimeError):
    """没找到 API Key 时抛出，由接口层转成可读提示。"""


def has_api_key() -> bool:
    return bool(os.environ.get(API_KEY_ENV, "").strip())


@lru_cache(maxsize=1)
def get_llm() -> ChatOpenAI:
    """进程内复用同一个客户端，避免每次请求重建连接池。"""
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        raise LLMNotConfigured(
            f"没有找到环境变量 {API_KEY_ENV}。设置后重启应用即可使用对话功能。"
        )
    return ChatOpenAI(
        model=os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        api_key=api_key,
        base_url=(os.environ.get("DEEPSEEK_BASE_URL", "").strip() or DEFAULT_BASE_URL),
        temperature=0.3,
        timeout=90,
        max_retries=1,  # 默认 3 次，有时会卡住
    )


def reset_llm() -> None:
    """改了模型配置后清掉缓存，下次调用重新建客户端。"""
    get_llm.cache_clear()
