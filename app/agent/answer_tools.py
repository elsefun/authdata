"""回答模型的工具：把「每轮都背」的长内容改成「要用才取」。

为什么要有这一层：
  · 字段清单可能有上万列，样例行可能是宽表的几十万字符 —— 每轮注入等于每轮都在付；
  · 事件 payload、dataset.json 的实现细节，多数轮次根本用不上；
  · 但模型不能「什么都不知道」：轻画像（哪份数据、几行几列、什么状态、有没有失败）
    仍然写死注入，工具只负责明细。这样模型知道有数据、该调什么，也不至于乱猜。

三条纪律，写在每个工具的实现里而不是只在提示词里：
  1. **单个结果不超过 1500 字**：超了截断并注明，宁可少给也不让一次工具调用吃掉窗口。
  2. **只读本地元数据，不执行 Spark**：行级明细始终由用户去「数据会话」翻页看，
     模型若以为工具能查任意明细，会反复追着要。
  3. **id 必须白名单校验**：模型可能编 dataset_id，编了就回它一份可用清单。

★ 纯模块：只依赖本地文件与事件内存，不触发集群、不调模型。
"""
from __future__ import annotations

import csv
import json

from langchain_core.tools import tool

MAX_TOOL_CHARS = 1500      # 单次工具结果的字数上限
MAX_COLUMNS = 40           # 字段清单/样例行最多几列
MAX_SAMPLE_ROWS = 8        # 样例最多几行
MAX_EVENT_ROWS = 15        # 事件明细最多几条
MAX_LIST_ROWS = 30         # 数据集索引最多几份
MAX_TURNS_READ = 5         # 一条记忆最多回读几轮原始对话
MAX_TURN_TEXT = 300        # 原话每段最多多少字

DOMAIN_LABELS = {
    "auto": "通用（未指定）", "finance": "财务金融", "academic": "学术科研",
    "macro": "宏观经济", "retail": "电商零售", "industry": "工业制造",
    "medical": "医疗健康", "hr": "人力资源",
}
TYPE_LABELS = {"numeric": "数值", "date": "日期", "text": "文本"}
STATUS_LABELS = {"ready": "已清洗，待跑四层", "running": "四层处理中",
                 "done": "四层已完成", "failed": "处理失败"}
LAYER_LABELS = {"hdfs": "HDFS 落地", "ods": "ODS", "dwd": "DWD", "dws": "DWS", "ads": "ADS"}


def _clip(text: str) -> str:
    """硬上限 + 明确标注，避免模型以为被截掉的部分不存在。"""
    if len(text) <= MAX_TOOL_CHARS:
        return text
    return text[:MAX_TOOL_CHARS] + f"\n（已截断，只显示前 {MAX_TOOL_CHARS} 字）"


def _datasets() -> list[dict]:
    from dataflow import pipeline

    return pipeline.list_datasets()


def _find_meta(dataset_id: str) -> tuple[dict | None, str]:
    """按 id 取 dataset.json；取不到时给出一份可用清单，让模型自己改。"""
    from dataflow import pipeline

    ds_id = (dataset_id or "").strip()
    if not ds_id:
        return None, "缺少 dataset_id。可先用 list_datasets 查可用数据。"
    try:
        return pipeline.load_meta(ds_id), ""
    except (KeyError, OSError, json.JSONDecodeError):
        pass
    available = "、".join(
        f"{item.get('id')}（{item.get('name') or '未命名'}）" for item in _datasets()[:8])
    return None, f"没有 id 为 {ds_id} 的数据集。当前可用的是：{available or '（还没有数据集）'}"


def _preview_rows(meta: dict, limit: int = MAX_SAMPLE_ROWS) -> list[list[str]]:
    """读清洗后 CSV 的前几行；宽表在这里就按列截断，别等拼成字符串再截。"""
    path = meta.get("csv") or ""
    if not path:
        return []
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            rows = []
            for index, row in enumerate(csv.reader(fh)):
                if index > limit:
                    break
                rows.append(row[:MAX_COLUMNS])
            return rows
    except (OSError, UnicodeDecodeError):
        return []


def _profile_text(meta: dict) -> str:
    columns = list(meta.get("columns") or [])
    lines = [
        f"数据集 {meta.get('id')}（{meta.get('name') or '未命名'}）",
        f"- 规模：{meta.get('rows')} 行 × {len(columns)} 列",
        f"- 业务领域：{DOMAIN_LABELS.get(meta.get('domain'), meta.get('domain') or '未指定')}",
        f"- 处理状态：{STATUS_LABELS.get(meta.get('status'), meta.get('status') or '未知')}",
    ]
    files = meta.get("files") or []
    if files:
        lines.append("- 来源文件：" + "、".join(
            f"{item.get('name')}（{item.get('rows')} 行）" for item in files[:6]))
    layers = meta.get("layers") or {}
    if layers:
        lines.append("- 分层状态：" + "、".join(
            f"{LAYER_LABELS.get(key, key)}={value}" for key, value in layers.items()))
    error = str(meta.get("error") or "").strip()
    if error:
        lines.append(f"- 最近错误：{error[:150]}")
    if meta.get("ods_rows") is not None:
        lines.append(f"- ODS 行数：{meta.get('ods_rows')}")
    lines.append("（要字段清单用 part=columns，要看样例行用 part=sample）")
    return "\n".join(lines)


def _columns_text(meta: dict) -> str:
    columns = list(meta.get("columns") or [])
    types = list(meta.get("column_types") or [])
    distinct = list(meta.get("column_distinct") or [])
    if not columns:
        return "这份数据没有记录字段清单（可能还没完成清洗）。"
    lines = [f"字段清单（共 {len(columns)} 列，此处列出前 {min(len(columns), MAX_COLUMNS)} 列）："]
    for index, name in enumerate(columns[:MAX_COLUMNS]):
        kind = TYPE_LABELS.get(types[index] if index < len(types) else "", "未知")
        count = distinct[index] if index < len(distinct) else "未知"
        lines.append(f"{index + 1}. {name} / {kind} / 唯一值 {count}")
    if len(columns) > MAX_COLUMNS:
        lines.append(
            f"（其余 {len(columns) - MAX_COLUMNS} 列未列出。**没列出不等于不存在**："
            "要用 search_columns(dataset_id, 关键词) 搜过，才能说「没有这个字段」。）")
    return "\n".join(lines)


def search_columns_impl(dataset_id: str, keyword: str) -> str:
    """按关键词在字段名里找；宽表（上万列）靠它，而不是把清单全塞进窗口。"""
    meta, error = _find_meta(dataset_id)
    if meta is None:
        return error
    word = (keyword or "").strip().lower()
    if not word:
        return "缺少关键词。例如 search_columns(dataset_id, \"金额\")。"

    columns = list(meta.get("columns") or [])
    types = list(meta.get("column_types") or [])
    distinct = list(meta.get("column_distinct") or [])
    hits = [(index, name) for index, name in enumerate(columns) if word in str(name).lower()]
    if not hits:
        return (f"在 {len(columns)} 个字段里没有匹配「{keyword}」的名称。"
                "可以换更短的关键词再搜一次（例如只搜「额」「率」「日期」）。")

    lines = [f"匹配「{keyword}」的字段：共 {len(hits)} 个（列出前 {min(len(hits), MAX_COLUMNS)} 个）"]
    for index, name in hits[:MAX_COLUMNS]:
        kind = TYPE_LABELS.get(types[index] if index < len(types) else "", "未知")
        count = distinct[index] if index < len(distinct) else "未知"
        lines.append(f"- {name} / {kind} / 唯一值 {count}")
    if len(hits) > MAX_COLUMNS:
        lines.append(f"（其余 {len(hits) - MAX_COLUMNS} 个匹配字段未列出，请用更具体的关键词）")
    return "\n".join(lines)


def _sample_text(meta: dict) -> str:
    rows = _preview_rows(meta)
    if len(rows) < 2:
        return "这份数据读不到样例行（可能还没完成清洗，或文件已被删除）。"
    header, body = rows[0], rows[1:]
    total = len(meta.get("columns") or [])
    lines = [f"清洗后前 {len(body)} 行" + (
        f"（列太多，只显示前 {MAX_COLUMNS} 列，共 {total} 列）" if total > MAX_COLUMNS else "")]
    lines.append(" | ".join(header))
    for row in body:
        lines.append(" | ".join(row))
    lines.append("（完整数据请用户在「数据会话」里逐层翻页查看）")
    return "\n".join(lines)


def read_dataset_impl(dataset_id: str, part: str = "profile") -> str:
    meta, error = _find_meta(dataset_id)
    if meta is None:
        return error
    part = (part or "profile").strip().lower()
    if part == "columns":
        return _columns_text(meta)
    if part == "sample":
        return _sample_text(meta)
    return _profile_text(meta)


def related_events(dataset_id: str) -> list[dict]:
    """最近若干条，再补最近的关键事件（失败、四层收尾），按时间顺序去重。"""
    from .event_store import store

    events = store.list(dataset_id=dataset_id, limit=500)
    important = [
        item for item in events
        if item.get("status") == "failed"
        or (item.get("type") == "pipeline" and item.get("stage") == "finish")
    ][:10]
    ids = {item.get("id") for item in events[:10] + important}
    return [item for item in events if item.get("id") in ids]


def _event_line(item: dict) -> str:
    payload = json.dumps(item.get("payload") or {}, ensure_ascii=False, default=str)
    if len(payload) > 200:
        payload = payload[:200] + "…"
    return (f"- [{item.get('id')}] {item.get('ts')}｜{item.get('type')}/{item.get('stage') or '-'}"
            f"｜{item.get('status')}｜{payload}")


def read_events_impl(dataset_id: str, limit: int = MAX_EVENT_ROWS) -> str:
    meta, error = _find_meta(dataset_id)
    if meta is None:
        return error
    try:
        limit = min(max(int(limit or MAX_EVENT_ROWS), 1), MAX_EVENT_ROWS)
    except (TypeError, ValueError):
        limit = MAX_EVENT_ROWS
    events = list(reversed(related_events(meta.get("id") or dataset_id)))
    if not events:
        return f"数据集 {meta.get('id')} 还没有任何事件记录。"
    lines = [f"数据集 {meta.get('id')}（{meta.get('name') or '未命名'}）的事件，最新的在前："]
    used = 0
    picked = 0
    for item in events:
        line = _event_line(item)
        if picked >= limit or (used + len(line) > MAX_TOOL_CHARS and picked):
            break
        lines.append(line)
        used += len(line)
        picked += 1
    if len(events) > picked:
        lines.append(f"（另有 {len(events) - picked} 条未列出；问具体某次处理时可再说明）")
    return "\n".join(lines)


def list_datasets_impl() -> str:
    items = _datasets()
    if not items:
        return "还没有任何数据集。用户可以上传 CSV 后在这里查看。"
    lines = [f"共 {len(items)} 份数据集（列出最近 {min(len(items), MAX_LIST_ROWS)} 份）："]
    for item in items[:MAX_LIST_ROWS]:
        files = "、".join(str(name) for name in (item.get("files") or [])[:3])
        lines.append(
            f"- {item.get('id')}｜{item.get('name') or '未命名'}｜"
            f"{item.get('rows')} 行 × {len(item.get('columns') or [])} 列｜"
            f"{STATUS_LABELS.get(item.get('status'), item.get('status') or '未知')}"
            + (f"｜{files}" if files else ""))
    return "\n".join(lines)


@tool
def read_dataset(dataset_id: str, part: str = "profile") -> str:
    """读取一份数据集的元信息（只读本地记录，不查询具体数据行）。

    涉及字段名、类型、行数、样例行时**必须**先调本工具，不要凭印象回答。
    part 取值：
      · profile：规模、领域、处理状态、来源文件、分层状态（默认）
      · columns：字段清单（名称/类型/唯一值数）
      · sample：清洗后的前几行样例
    dataset_id 必须是真实存在的 id；不确定时先调 list_datasets。
    """
    try:
        return _clip(read_dataset_impl(dataset_id, part))
    except Exception as exc:  # noqa: BLE001 - 工具永远不抛，错误也要回给模型看
        return f"读取失败：{exc}"


@tool
def read_events(dataset_id: str, limit: int = MAX_EVENT_ROWS) -> str:
    """读取一份数据集的事件明细：上传、四层处理、出图、预览、失败原因。

    用户问「哪一步失败了」「之前跑过几次」「上次处理是什么时候」时使用。
    返回最新的在前，失败事件优先保留。limit 最多 15 条。
    """
    try:
        return _clip(read_events_impl(dataset_id, limit))
    except Exception as exc:  # noqa: BLE001
        return f"读取失败：{exc}"


@tool
def list_datasets() -> str:
    """列出所有数据集（id、名称、规模、状态、来源文件）。

    用户没有指明是哪份数据、或需要确认某个名字对应哪个 id 时使用。
    不要用它来猜数据内容，内容要用 read_dataset。
    """
    try:
        return _clip(list_datasets_impl())
    except Exception as exc:  # noqa: BLE001
        return f"读取失败：{exc}"


def _short(text: str) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= MAX_TURN_TEXT:
        return text or "（无内容）"
    return text[:MAX_TURN_TEXT] + "…"


def read_conversation_impl(memory_id: str, limit: int = MAX_TURNS_READ) -> str:
    """按记忆 id 回读当时的原始对话；轮次找不到要如实说明，不能编。"""
    from .memory_store import store as memory_store
    from .session_store import store as session_store

    mid = (memory_id or "").strip().strip("[]")
    if not mid:
        return "缺少 memory_id。长期记忆小节里方括号中的就是 id。"

    refs = memory_store.turns_of(mid)
    if not refs:
        return ("这条记忆没有关联的对话轮次（可能是手工记下的，或记录时间较早）。"
                "只能按记忆正文参考，不要编造当时的原话。")

    try:
        limit = min(max(int(limit or MAX_TURNS_READ), 1), MAX_TURNS_READ)
    except (TypeError, ValueError):
        limit = MAX_TURNS_READ

    lines = [f"记忆 {mid} 关联的对话（最新在后，最多 {limit} 轮）："]
    shown = 0
    for ref in refs[-limit:]:
        sid = str(ref.get("session_id") or "")
        tid = str(ref.get("turn_id") or "")
        turn = session_store.turn(sid, tid)
        if not turn:
            lines.append(f"- 会话 {sid} / 轮次 {tid}：原始对话已删除，无法还原。")
            continue
        lines.append(f"- 会话 {sid} / 轮次 {tid}")
        lines.append(f"  用户：{_short(turn.get('user'))}")
        lines.append(f"  助手：{_short(turn.get('assistant'))}")
        shown += 1
    if not shown:
        lines.append("（这几轮的原始对话都已不存在）")
    return "\n".join(lines)


@tool
def read_conversation(memory_id: str, limit: int = MAX_TURNS_READ) -> str:
    """按一条长期记忆的 id，回读它当时关联的原始对话（最多 5 轮）。

    什么时候用：用户问「我之前原话是怎么说的」「那条口径是在哪次对话里定的」
    「当时我到底怎么要求的」，需要核对原话而不只是记忆摘要时。

    memory_id 取长期记忆小节里方括号中的那串。轮次已删除时会明确说明，
    此时只能引用记忆正文，不要编造对话内容。limit 最多 5。
    """
    try:
        return _clip(read_conversation_impl(memory_id, limit))
    except Exception as exc:  # noqa: BLE001
        return f"读取失败：{exc}"


@tool
def search_columns(dataset_id: str, keyword: str) -> str:
    """按关键词搜索字段名，宽表找字段时用这个，不要要求列全量清单。

    什么时候用：字段清单只列了前 40 列；用户提到的字段没在清单里、
    或者你不确定某类字段（金额、日期、地区）是否存在时，必须先搜再下结论。
    「清单里没看到」不等于「不存在」，只有搜过并且返回 0 个匹配才能这么说。
    关键词尽量短（「金额」「率」「日期」），匹配是包含式、不区分大小写。
    """
    try:
        return _clip(search_columns_impl(dataset_id, keyword))
    except Exception as exc:  # noqa: BLE001
        return f"搜索失败：{exc}"


def read_task_impl(task_id: str) -> str:
    """按任务 id 取完整参数；任务单每轮只注入最近两条，更早的靠这里取。"""
    from .task_store import store as task_store

    tid = (task_id or "").strip().strip("[]")
    if not tid:
        return "缺少 task_id。任务单里方括号中的就是 id。"
    _, task = task_store.find(tid)
    if not task:
        return f"没有找到任务 {tid}（可能所属会话已删除）。"
    params = "；".join(f"{k}={v}" for k, v in (task.get("params") or {}).items()) or "（无参数）"
    status = "已交付" if task.get("status") == "done" else "进行中"
    return "\n".join([
        f"任务 {tid}（{status}）",
        f"- 目标：{task.get('goal') or '未写明'}",
        f"- 参数：{params}",
        f"- 更新时间：{task.get('updated_at') or '未知'}",
    ])


@tool
def read_task(task_id: str) -> str:
    """按任务 id 读取一条任务的完整目标与参数。

    什么时候用：任务单里只注入了最近两条活跃任务；用户提到的任务更早、
    或需要核对某次交付的具体参数（年份、付款条件、输出格式）时用它。
    任务 id 取任务单里方括号中的那串。
    """
    try:
        return _clip(read_task_impl(task_id))
    except Exception as exc:  # noqa: BLE001
        return f"读取失败：{exc}"


def search_history_impl(keyword: str, limit: int = 6) -> str:
    """按关键词翻所有会话的聊天记录，按轮次聚合成一问一答。"""
    from .session_store import store as session_store

    terms = (keyword or "").strip()
    if not terms:
        return "缺少关键词。例如 search_history(\"导出 合同\")，多个词用空格分隔（需同时出现）。"

    hits = session_store.search(terms, limit=limit * 2)
    if not hits:
        return (f"没有找到包含「{terms}」的历史对话。"
                "可以换更短的词再搜一次，或者用户确实没提过这件事。")

    grouped: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for hit in hits:
        key = (hit["session_id"], hit["turn_id"])
        if key not in grouped:
            grouped[key] = {"session_id": hit["session_id"], "turn_id": hit["turn_id"],
                            "user": "", "assistant": "", "ts": hit["ts"]}
            order.append(key)
        slot = "user" if hit["role"] == "user" else "assistant"
        if not grouped[key][slot]:
            grouped[key][slot] = hit["text"]

    lines = [f"包含「{terms}」的历史对话（最新在前，最多 {limit} 轮）："]
    for key in order[:limit]:
        item = grouped[key]
        lines.append(f"- 会话 {item['session_id']} / 轮次 {item['turn_id'] or '无'}")
        if item["user"]:
            lines.append(f"  用户：{_short(item['user'])}")
        if item["assistant"]:
            lines.append(f"  助手：{_short(item['assistant'])}")
    return "\n".join(lines)


@tool
def search_history(keyword: str, limit: int = 6) -> str:
    """在所有会话的聊天记录里按关键词搜索，返回命中的那几轮问答。

    什么时候用：用户问「我们之前是不是聊过 X」「上次提到导出是什么时候」
    这类**不确定在哪段对话**的问题。多个关键词用空格分隔，需同时出现。
    只做关键词包含匹配，不支持正则；要精确还原某一轮原话，用 read_conversation。
    """
    try:
        return _clip(search_history_impl(keyword, limit))
    except Exception as exc:  # noqa: BLE001
        return f"搜索失败：{exc}"


TOOLS = [read_dataset, read_events, list_datasets, read_conversation,
         search_columns, read_task, search_history]

# 执行交给框架（ToolNode / create_agent）按 BaseTool 直接调用，
# 所以这里不再需要「名字 → 函数」的手工分发表：多一份映射就多一处会写错的地方。
