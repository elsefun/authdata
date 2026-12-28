"""基础智能体：助理 → 回答 的两段式工作流。

START → assist（意图 + 指代补全 + 是否反问）
          ├─ 有反问 → clarify（直接以反问结束这一轮）
          ├─ chat → prepare（拼系统提示 + 数据集上下文）
          └─ 其余 → ┌ recall_memory（全局向量召回 + 精筛）─┐
                     └ recall_event（选数据集 ID + 精确取事件）┘
                                  ↓ 两路汇合
                               prepare → chat（调模型）→ END

助理不回答用户，只决定"这句话在问什么、补全后是什么、要不要先问清楚"。
只有 chat 跳过检索，其余意图的两路召回由代码固定执行，模型没有跳过权。
数据集上下文只注入轻画像（名称、规模、状态），字段清单与样例走工具按需读取。
"""
from __future__ import annotations

from . import applog

from datetime import date
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.messages import (AIMessage, BaseMessage, HumanMessage, SystemMessage)
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from dataflow import pipeline

from .prompts import DOMAIN_LABELS, build_system_prompt

# 一轮最多让模型调几次工具（由中间件按住）。超限时框架结束循环；
# 已经发出去的那一批调用仍会执行，所以实际次数可能比这个值多一次。
# 收尾由 chat() 负责：最后一条是空的 tool_call 时，换不带工具的调用再问一遍。
MAX_TOOL_CALLS = 2

STATUS_LABELS = {"ready": "已清洗，待跑四层", "running": "四层处理中",
                 "done": "四层已完成", "failed": "处理失败"}


class AgentState(TypedDict):
    """图里流转的状态。

    messages 用 add_messages 做追加合并，多轮对话直接靠它累积；
    system_prompt 由 prepare 节点算好后给 chat 节点用。
    question / recent / allow_clarify 是给助理节点的输入，不进 messages：
    用户原句要留在短期记忆里，模型看到的是补全后的那句。
    """

    messages: Annotated[list[BaseMessage], add_messages]  # 允许往里追加message
    dataset_id: str  # 数据集ID
    system_prompt: str  # 系统提示
    question: str  # 用户原句
    recent: list[dict]  # 近期对话
    topic: str  # 主题
    allow_clarify: bool  # 是否允许反问
    intent: str  # 意图
    rewritten: str  # 重写后的句子
    domain_hint: str  # 领域提示
    clarify: str  # 反问
    memory_context: str  # 记忆上下文
    event_context: str  # 事件上下文
    # 是否把回答逐字推给上层（SSE/NDJSON）。默认 False：普通 ask() 一次拿全文即可
    stream_deltas: bool
    # 任务单按会话存，prepare 要用它拼「这次要交付什么」
    session_id: str
    # 助理判断出的「这次任务还缺哪些参数」，prepare 用它提醒回答角色先确认
    missing: list[str]
    # 规则支路的注入片段（strict / domain / dataset / topic 命中）
    rule_context: str


def _light_context(meta: dict | None, ds_id: str) -> str:
    """只注入「一眼就得知道」的几十个字，明细走工具。

    字段清单和样例行不在这里：宽表实测 16385 列、单行二十多万字，每轮注入等于
    每轮都在付，而多数问题根本不看字段。模型需要时用 read_dataset 取。
    """
    lines = [f"- 当前日期：{date.today():%Y-%m-%d}（用于理解「这个月」「最近」这类说法）"]
    if not ds_id:
        lines.insert(0, "## 当前数据")
        lines.append("- 没有绑定数据集。与数据无关的问题直接回答；"
                     "若用户在说某份数据，可用 list_datasets 查，再用 read_dataset 看明细。")
        return "\n".join(lines)

    if meta is None:
        lines.insert(0, "## 当前数据")
        lines.append(f"- 用户选择的 {ds_id} 已经不存在，请提醒他重新选择一份。")
        return "\n".join(lines)

    columns = meta.get("columns") or []
    layers = meta.get("layers") or {}
    done = [pipeline.LAYER_NAMES.get(key, key) for key, value in layers.items() if value == "done"]
    lines = [
        "## 当前数据（界面已绑定，明细请用工具读取）",
        f"- 名称：{meta.get('name')}（ID：{ds_id}）",
        f"- 规模：{meta.get('rows')} 行 × {len(columns)} 列",
        f"- 业务领域：{DOMAIN_LABELS.get(meta.get('domain'), meta.get('domain') or '未指定')}",
        f"- 处理状态：{STATUS_LABELS.get(meta.get('status'), meta.get('status') or '未知')}",
        f"- 字段清单与样例：调 read_dataset（part=columns / sample），不要凭印象回答字段名或行数",
        "- 清单只列前 40 列：用户提到的字段没在清单里时，先用 search_columns 搜，"
        "搜过仍是 0 个匹配才能说「没有这个字段」",
        f"- 事件明细（哪一步失败、跑过几次）：调 read_events",
        *lines,
    ]
    files = meta.get("files") or []
    if files:
        names = "、".join(f"{item.get('name')}（{item.get('rows')} 行）" for item in files[:6])
        lines.append(f"- 来源文件：{names}")
    if done:
        lines.append(f"- 已完成分层：{'、'.join(done)}")
    error = str(meta.get("error") or "").strip()
    if error:
        lines.append(f"- 最近错误：{error[:120]}")
    return "\n".join(lines)


def assist(state: AgentState) -> dict:
    """助理：判断意图、补全指代，必要时给出一句反问。"""
    from .assistant import run_assistant

    question = state.get("question") or ""
    # 任务单给助理用一次：它只负责判断「这次任务还缺哪些参数」，不负责回答
    try:
        from .task_store import store as task_store

        task_text = task_store.render(state.get("session_id") or "")
    except Exception:  # noqa: BLE001 - 读不到任务单就当作没有任务
        task_text = ""
    result = run_assistant(question, state.get("recent") or [],
                           allow_clarify=state.get("allow_clarify", True),
                           topic=state.get("topic") or "",
                           task=task_text)
    rewritten = result.rewritten or question
    return {
        "intent": result.intent,
        "rewritten": rewritten,
        "domain_hint": result.domain_hint,
        "missing": result.missing,
        "clarify": result.clarify,
        # 回答角色看到的是补全后的句子；用户原句由 ask() 写进短期记忆
        "messages": [HumanMessage(content=rewritten)],
    }


def clarify(state: AgentState) -> dict:
    """反问出口：这一轮不再往下走，把问题直接交给用户。"""
    return {"messages": [AIMessage(content=state.get("clarify") or "")]}


def recall_memory(state: AgentState) -> dict:
    """记忆支路只写 memory_context，避免并行节点更新同一个状态键。"""
    from .recall import memory_context

    question = state.get("rewritten") or state.get("question") or ""
    return {"memory_context": memory_context(question)}


def recall_event(state: AgentState) -> dict:
    """事件支路只写 event_context，与向量编码同时进行。"""
    from .recall import event_context

    question = state.get("rewritten") or state.get("question") or ""
    return {"event_context": event_context(
        question, topic=state.get("topic") or "",
        bound_dataset_id=state.get("dataset_id") or "",
    )}


def recall_rule(state: AgentState) -> dict:
    """规则支路：作用域规则直接取，topic 规则捞候选后由模型挑。

    放在并行支路而不是 prepare 里，是因为 topic 精筛要调一次模型；
    和记忆、事件一起跑，等于不额外增加延迟。
    """
    from .rule_store import store as rule_store

    question = state.get("rewritten") or state.get("question") or ""
    ds_id = (state.get("dataset_id") or "").strip()
    domain = ""
    if ds_id:
        try:
            domain = str((pipeline.load_meta(ds_id) or {}).get("domain") or "")
        except KeyError:
            domain = ""
    result = rule_store.select(question, domain=domain, dataset_id=ds_id, allow_llm=True)
    return {"rule_context": result.get("block") or ""}


def _after_assist(state: AgentState) -> str | list[str]:
    if (state.get("clarify") or "").strip():
        return "clarify"
    if state.get("intent") == "chat":
        return "prepare"
    # LangGraph 收到节点列表会在同一步扇出；prepare 等三路都结束后再执行。
    return ["recall_memory", "recall_event", "recall_rule"]


def prepare(state: AgentState) -> dict:
    """定回答角色用哪套提示词，再把数据画像、记忆、事件拼进去。

    领域优先级：**界面/上传时选的 domain > 助理的兜底判断 > 通用**。
    用户的显式选择永远压过模型猜测 —— 猜错会换掉整个回答口吻，而用户看不出来；
    只有数据集没指定领域（auto）时，助理的 domain_hint 才起作用。
    """
    ds_id = (state.get("dataset_id") or "").strip()
    question = state.get("rewritten") or state.get("question") or ""
    meta = None
    if ds_id:
        try:
            meta = pipeline.load_meta(ds_id)
        except KeyError:
            meta = None
    bound_domain = ((meta or {}).get("domain") or "auto").strip() or "auto"
    hint = (state.get("domain_hint") or "").strip()
    domain = bound_domain if bound_domain != "auto" else (hint or "auto")

    contexts = [_light_context(meta, ds_id)]
    # 画像在记忆之前：一个是「用户是谁」（每轮都在），一个是「以前说过什么」（按需召回）。
    # 两者都低于数据快照的优先级，所以都排在数据集画像之后。
    profile_block = ""
    try:
        from .profile_store import store as profile_store

        profile_block = profile_store.render()
    except Exception as exc:  # noqa: BLE001 - 画像读不出来不该让这一轮失败
        applog.raw_line(f"[profile] 画像读取失败，本轮不注入：{exc!r}")
    if profile_block:
        contexts.append(profile_block)
    # 任务单：这次要交付什么、参数有哪些。排在记忆之前 ——
    # 「这次任务的年份」比「用户以前的口径」更贴当前这一句。
    try:
        from .task_store import store as task_store

        task_block = task_store.render(state.get("session_id") or "")
    except Exception as exc:  # noqa: BLE001
        applog.raw_line(f"[task] 任务单读取失败，本轮不注入：{exc!r}")
        task_block = ""
    if task_block:
        contexts.append(task_block)
    # 业务规则排在记忆之前：规则是「这个业务怎么定」，记忆是「这个人怎么说」，
    # 冲突时以规则为准（用户当轮明确反对时才让位）。
    # 召回支路已经算过就直接用；chat 意图不走召回，这里补一次严格规则，
    # 保证「金额统一万元」这类红线在闲聊轮也不会消失。
    rule_block = (state.get("rule_context") or "").strip()
    if not rule_block:
        try:
            from .rule_store import store as rule_store

            meta_domain = str(((meta or {}).get("domain")) or "")
            rule_block = (rule_store.select(
                question, domain=meta_domain, dataset_id=ds_id,
                allow_llm=False).get("block") or "").strip()
        except Exception as exc:  # noqa: BLE001
            applog.raw_line(f"[rules] 规则读取失败，本轮不注入：{exc!r}")
    if rule_block:
        contexts.append(rule_block)
    # 参数自检：助理发现任务参数不齐，就在回答里先确认，而不是用默认值硬做
    missing = [str(item).strip() for item in (state.get("missing") or []) if str(item).strip()]
    if missing:
        contexts.append(
            "## 回答前自检\n"
            f"这次任务还缺这些参数：{'、'.join(missing)}。\n"
            "先用一句话向用户确认缺的参数，不要自己填默认值，也不要假装已经知道；"
            "已确定的部分可以照常给出。")
    if (state.get("memory_context") or "").strip():
        contexts.append(state["memory_context"])
    if (state.get("event_context") or "").strip():
        contexts.append(state["event_context"])
    return {"system_prompt": build_system_prompt(domain, "\n\n".join(contexts))}


def _to_ai(reply) -> AIMessage:
    if isinstance(reply, AIMessage):
        return reply
    return AIMessage(content=str(getattr(reply, "content", reply)))


@lru_cache(maxsize=2)
def _get_agent(with_tools: bool):
    """预构建 agent：模型 ↔ 工具 的循环交给框架，不再手写 while。

    with_tools=False 时不挂工具，等于「一次模型调用」，给 chat 意图用 ——
    闲聊不该为了统一而多背一份工具定义和一次路由判断。

    工具次数用中间件卡住（ToolCallLimitMiddleware），而不是靠手写计数器：
    超限时框架直接结束循环，最后一条可能是个空内容的 tool_call，
    由 chat() 兜一层「不带工具再问一次」，保证一定有回答。
    """
    from langchain.agents import create_agent
    from langchain.agents.middleware import ToolCallLimitMiddleware

    from .llm import get_llm

    if not with_tools:
        return create_agent(get_llm(), tools=None)

    from .answer_tools import TOOLS

    return create_agent(
        get_llm(), TOOLS,
        middleware=[ToolCallLimitMiddleware(run_limit=MAX_TOOL_CALLS, exit_behavior="end")],
    )


def _plain_invoke(messages: list[BaseMessage]):
    """不带工具的一次调用，兜底用。"""
    from .llm import get_llm

    return get_llm().invoke(messages)


def _is_limit_notice(text: str) -> bool:
    """识别框架写的「工具次数用完」提示。

    ToolCallLimitMiddleware 在 exit_behavior="end" 时，会把
    `Tool call limit reached: run limit exceeded (4/2 calls).` 当成助手内容写进消息。
    它只有一行英文、没有任何业务信息，既不该推给界面，也不该当成回答收下。
    """
    lowered = str(text or "").strip().lower()
    return lowered.startswith("tool call limit") or "tool call limit reached" in lowered


def _chunk_text(chunk) -> str:
    """从流式块里取纯文本；工具调用块的内容为空，自然被过滤掉。"""
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text") or "") for part in content if isinstance(part, dict))
    return ""


# 工具执行期间给界面一句人话。不写的话用户会以为卡住了。
# 新增工具时这里要一起补，否则界面只能显示兜底的「正在调用工具…」。
TOOL_PROGRESS = {
    "read_dataset": "正在读取数据集信息…",
    "read_events": "正在读取事件记录…",
    "list_datasets": "正在查找数据集…",
    "search_columns": "正在查找字段…",
    "read_conversation": "正在回读当时的对话…",
    "read_task": "正在读取任务参数…",
    "search_history": "正在翻找历史对话…",
}


def _tool_progress(name: str, args: dict | None) -> str:
    if name == "read_dataset":
        part = (args or {}).get("part") or "profile"
        return {"columns": "正在读取字段清单…",
                "sample": "正在读取数据样例…"}.get(part, "正在读取数据集信息…")
    return TOOL_PROGRESS.get(name or "", "正在调用工具…")


def _chat_streaming(state: AgentState, messages: list[BaseMessage],
                    use_tools: bool) -> dict:
    """流式跑 agent：token 和工具进度推给上层，最后仍返回一条完整 AIMessage。

    为什么在节点内部自己流、不靠外层 graph 的 messages 模式：
    外层的 messages 模式会把 assist 那段 JSON 也流出去，过滤起来更绕；
    这里直接拿 agent 自己的流，哪些是回答、哪些是工具进度一目了然。
    """
    from langgraph.config import get_stream_writer

    try:
        writer = get_stream_writer()
    except Exception:  # noqa: BLE001 - 没人在流式消费时 writer 不存在，正常
        writer = None

    def emit(event: dict) -> None:
        if writer is not None:
            writer(event)

    texts: list[str] = []
    final: AIMessage | None = None
    # 攒够一小段再推：避免把框架的「工具次数用完」提示当成回答推到屏幕上。
    # 30 字以内的延迟肉眼看不出来，但足够识别那行英文提示。
    buffer: list[str] = []
    flushed = False
    try:
        for mode, payload in _get_agent(use_tools).stream(
                {"messages": messages}, {"recursion_limit": 13},
                stream_mode=["messages", "updates"]):
            if mode == "messages":
                text = _chunk_text(payload[0])
                if not text:
                    continue
                texts.append(text)
                if flushed:
                    emit({"type": "delta", "text": text})
                else:
                    buffer.append(text)
                    joined = "".join(buffer)
                    if _is_limit_notice(joined):
                        continue        # 框架提示，别推给用户，交给下面兜底
                    if len(joined) >= 30:
                        flushed = True
                        emit({"type": "delta", "text": joined})
                continue
            for update in (payload or {}).values():
                if not isinstance(update, dict):
                    continue
                for msg in update.get("messages") or []:
                    if isinstance(msg, AIMessage):
                        final = msg
                        for call in getattr(msg, "tool_calls", None) or []:
                            emit({"type": "tool",
                                  "text": _tool_progress(call.get("name"), call.get("args"))})
    except Exception as exc:  # noqa: BLE001 - 流式失败退回一次普通调用
        applog.raw_line(f"[chat] 流式失败，退回单次调用：{exc!r}")
        answer = str(_to_ai(_plain_invoke(messages)).content)
        if answer:
            emit({"type": "delta", "text": answer})
        return {"messages": [AIMessage(content=answer)]}

    answer = "".join(texts).strip()
    if not answer or _is_limit_notice(answer):
        # 模型没吐 token（比如额度用完停在空 tool_call）：补一次不带工具的调用
        hint = messages + [SystemMessage(
            content="请直接回答；仍然缺的信息就说明「需要你在数据会话里确认」，不要猜。")]
        reply = _to_ai(_plain_invoke(hint))
        answer = str(reply.content or "").strip()
        if answer:
            emit({"type": "delta", "text": answer})
    return {"messages": [AIMessage(content=answer)]}


def chat(state: AgentState) -> dict:
    """调预构建 agent；系统提示当成消息的第一条，其后才是多轮历史。

    除 chat 意图外挂上只读工具（read_dataset / read_events / list_datasets），
    由模型自己决定要不要看字段、样例或事件明细 —— 这些内容不再每轮注入。

    三点刻意保留：
      · 中间的工具往返（AIMessage(tool_calls)、ToolMessage）**不进图状态**，
        只把最后一条 AIMessage 交出去，否则下一轮历史会带上一堆工具日志；
      · 超限收尾走「不带工具再问一次」，不把空回答漏给用户；
      · 任何异常（含递归超限）都退回一次普通调用，回答节点不该把整轮拖垮。
    """
    fallback = build_system_prompt("auto", "")
    messages: list[BaseMessage] = [SystemMessage(content=state.get("system_prompt") or fallback)]
    messages.extend(state.get("messages") or [])

    use_tools = (state.get("intent") or "") != "chat"
    if state.get("stream_deltas"):
        return _chat_streaming(state, messages, use_tools)

    try:
        # recursion_limit 数的是超步：一次「模型 + 工具」循环算 2 步，
        # 2 次工具调用就要 6 步起步，留到 13 免得还没到工具上限就先撞递归墙。
        result = _get_agent(use_tools).invoke(
            {"messages": messages}, {"recursion_limit": 13})
        out = list(result.get("messages") or [])
    except Exception as exc:  # noqa: BLE001 - 回答节点失败要能退化，不是抛到接口层
        applog.raw_line(f"[chat] 预构建 agent 失败，退回单次调用：{exc!r}")
        return {"messages": [_to_ai(_plain_invoke(messages))]}

    final = _to_ai(out[-1]) if out else AIMessage(content="")
    # 超限结束时最后一条往往是空的 tool_call，或框架写的一行「Tool call limit reached」：
    # 两种都不是答案，次数已用完，逼它用已有信息作答。
    if use_tools and (getattr(final, "tool_calls", None)
                     or not str(final.content).strip()
                     or _is_limit_notice(str(final.content))):
        try:
            final = _to_ai(_plain_invoke(
                out + [SystemMessage(
                    content="工具调用次数已用完。请基于已获得的信息直接回答；"
                            "仍然缺的信息就说明「需要你在数据会话里确认」，不要猜。")]))
        except Exception as exc:  # noqa: BLE001
            applog.raw_line(f"[chat] 收尾调用失败：{exc!r}")
    return {"messages": [final]}


@lru_cache(maxsize=1)
def get_graph():
    """编译并缓存图；进程内只建一次。"""
    builder = StateGraph(AgentState)
    builder.add_node("assist", assist)
    builder.add_node("recall_memory", recall_memory)
    builder.add_node("recall_event", recall_event)
    builder.add_node("recall_rule", recall_rule)
    builder.add_node("prepare", prepare)
    builder.add_node("clarify", clarify)
    builder.add_node("chat", chat)
    builder.add_edge(START, "assist")
    # 扇出返回的是节点名列表，LangGraph 会拿每一项去这张表里查；
    # 漏写一个名字就会在运行时报 KeyError('节点名')，而不是启动时报错。
    builder.add_conditional_edges("assist", _after_assist, {
        "clarify": "clarify",
        "prepare": "prepare",
        "recall_memory": "recall_memory",
        "recall_event": "recall_event",
        "recall_rule": "recall_rule",
    })
    builder.add_edge("clarify", END)
    builder.add_edge("recall_memory", "prepare")
    builder.add_edge("recall_event", "prepare")
    builder.add_edge("recall_rule", "prepare")
    builder.add_edge("prepare", "chat")
    builder.add_edge("chat", END)
    return builder.compile()


def to_messages(history: list[dict]) -> list[BaseMessage]:
    """把前端传来的 [{role, content}] 转成 LangChain 消息。"""
    result: list[BaseMessage] = []
    for item in history:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        role = (item.get("role") or "").lower()
        if role == "user":
            result.append(HumanMessage(content=content))
        elif role == "assistant":
            result.append(AIMessage(content=content))
    return result


def _turn_inputs(question: str, dataset_id: str, session_id: str) -> tuple[list[dict], dict]:
    """一轮开始前要准备的东西：历史消息 + 图状态初值。两条入口共用，避免抄两遍。"""
    from .session_store import store
    from . import topic_store

    # 回答角色看 5 轮；助理同样 5 轮，但每条只截 200 字（只要"刚提到了什么名字"）。
    # 连续多轮用代词的场景由话题状态补足，不靠无限加大轮数。
    history = store.recent(session_id, turns=5) if session_id else []
    recent = store.recent(session_id, turns=5, max_chars=200) if session_id else []
    topic = topic_store.render(session_id, dataset_id or "") if session_id else ""
    # 反问额度在这里定：上一轮是反问，这一轮就不许再问，由代码保证而非提示词
    allow_clarify = store.last_assistant_kind(session_id) != "clarify" if session_id else True

    state = {
        "messages": to_messages(history),
        "dataset_id": dataset_id or "",
        "system_prompt": "",
        "question": question,
        "recent": recent,
        "topic": topic,
        "allow_clarify": allow_clarify,
        "domain_hint": "",
        "stream_deltas": False,
        "session_id": session_id or "",
    }
    return history, state


def _persist_turn(session_id: str, question: str, answer: str,
                  clarify: str, turn_id: str) -> None:
    """成对写回短期记忆。反问也写，否则下一轮看不到「上一轮在反问」。"""
    from .session_store import store, new_turn_id

    if not (session_id and answer.strip()):
        return
    kind = "clarify" if (clarify or "").strip() else ""
    tid = turn_id or new_turn_id()
    store.append(session_id, "user", question, turn_id=tid)
    store.append(session_id, "assistant", answer, kind=kind, turn_id=tid)


def ask(question: str, dataset_id: str = "", session_id: str = "",
        turn_id: str = "") -> str:
    """对外入口：历史从服务端短期记忆取，成功后把这一轮成对写回。

    成对写（user + assistant 一起）而不是先写 user：模型失败时不留一条
    没有回复的孤立 user 消息，否则后面按轮裁剪会对不上奇偶。

    turn_id 由调用方传入并复用给这一轮的两条消息，长期记忆靠它指回原始对话；
    不传就现场生成一个，保证每条消息都有轮次标识。
    """
    _, state = _turn_inputs(question, dataset_id, session_id)
    result = get_graph().invoke(state)
    replies = [m for m in result.get("messages") or [] if isinstance(m, AIMessage)]
    answer = str(replies[-1].content) if replies else ""
    _persist_turn(session_id, question, answer, result.get("clarify") or "", turn_id)
    return answer


def ask_stream(question: str, dataset_id: str = "", session_id: str = "",
               turn_id: str = ""):
    """流式入口：逐条产出事件，最后一条是 done。

    事件形状：
      {"type": "delta", "text": "…"}          回答的一个增量
      {"type": "tool",  "text": "…"}          正在读字段清单 / 事件这类进度
      {"type": "done",  "reply": "…", "clarify": ""}
      {"type": "error", "detail": "…"}

    只有 chat 节点的输出会变成 delta：外层的 messages 流式模式会把 assist 那段
    JSON 也吐出来，所以这里走 custom 流，由 chat 节点自己决定推什么。
    """
    _, state = _turn_inputs(question, dataset_id, session_id)
    state["stream_deltas"] = True

    answer = ""
    clarify = ""
    try:
        for mode, payload in get_graph().stream(state, stream_mode=["custom", "updates"]):
            if mode == "custom":
                if isinstance(payload, dict):
                    yield payload
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("clarify"):
                clarify = str(payload["clarify"])
            for node, update in payload.items():
                if node not in ("chat", "clarify") or not isinstance(update, dict):
                    continue
                for msg in update.get("messages") or []:
                    if isinstance(msg, AIMessage):
                        answer = str(msg.content or "")
    except Exception as exc:  # noqa: BLE001 - 断流也要给前端一个明确的结束
        applog.raw_line(f"[stream] 本轮流式失败：{exc!r}")
        yield {"type": "error", "detail": f"模型调用失败：{exc}"}
        return

    _persist_turn(session_id, question, answer, clarify, turn_id)
    yield {"type": "done", "reply": answer, "clarify": clarify}
