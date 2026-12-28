"""AuthData 智能体 · 本地 HTTP 服务

只负责起服务、托管静态界面；桌面窗口由 desktop.py 用原生窗口打开。
平时调试也可以直接跑这个文件，然后在浏览器里访问 http://127.0.0.1:8770/

对话由 app/agent 里的 DeepSeek + LangGraph 处理（需要环境变量 DEEPSEEK_API_KEY）。
启动：F:\\deep learning__venv\\venv\\Scripts\\python.exe app\\main.py
"""
from __future__ import annotations

import json
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent import applog
from agent import graph as agent_graph
from agent import recall as agent_recall
from agent.llm import LLMNotConfigured, has_api_key
from dataflow import cluster, pipeline
from dataflow.api import router as data_router

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = BASE_DIR.parent / "assets"
HOST = "127.0.0.1"
PORT = int(os.environ.get("AUTHDATA_UI_PORT", "8770"))

@asynccontextmanager
async def lifespan(_: FastAPI):
    """服务一起来就在后台唤醒 WSL 并拉起 Hadoop，不拖慢窗口出现。"""
    pipeline.reconcile_stale()  # 上次被中断的任务先收尾，避免一直挂在 running
    cluster.autostart()
    agent_recall.warmup_async()  # 向量模型后台预热，不拖慢窗口出现
    yield


app = FastAPI(title="AuthData", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")
app.include_router(data_router)


@app.middleware("http")
async def revalidate_static(request, call_next):
    """静态资源每次都回源校验。

    WebView2 会按启发式规则长期缓存 css/js，改完前端重开窗口还是旧样子；
    带上 no-cache 后走 ETag 协商，没改就 304，改了立刻生效。

    顺便兜一层异常日志：接口里抛出的异常会在这里被记下（带路径和堆栈），
    再原样抛回去 —— 用户看到的是人话，排查看到的是 traceback。
    """
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001
        applog.error("http", f"{request.method} {request.url.path} 未捕获异常",
                     exc, {"query": str(request.url.query)})
        raise
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    if response.status_code >= 500:
        applog.warn("http", f"{request.method} {request.url.path} → {response.status_code}")
    return response


class ChatIn(BaseModel):
    message: str
    dataset_id: str = ""
    session_id: str = ""
    request_id: str = ""      # 前端生成，用于「终止」时找回这一轮


class SyncIn(BaseModel):
    messages: list[dict] = []


class RuleIn(BaseModel):
    text: str
    # strict 每轮注入 / domain 按领域 / dataset 按数据集 / topic 关键词 + 模型精筛
    kind: str = "topic"
    target: str = ""          # domain / dataset 类必填
    tags: list[str] = []


class MemoryIn(BaseModel):
    text: str
    scope: str = "global"
    kind: str = "fact"


class PinIn(BaseModel):
    text: str
    dataset_id: str = ""
    session_id: str = ""


class ProfileIn(BaseModel):
    slot: str
    value: str = ""


class ProfileSessionIn(BaseModel):
    session_id: str = ""


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/chat/status")
def chat_status() -> dict:
    """前端启动时问一下模型是否就绪，好在界面上给出提示。"""
    return {"ok": True, "model_ready": has_api_key()}


@app.get("/api/logs")
def list_logs(limit: int = 100, level: str = "") -> dict:
    """错误日志（最新的在前）。level=error 只看异常。"""
    return {"ok": True, "items": applog.tail(limit, level)}


@app.delete("/api/logs")
def clear_logs() -> dict:
    return {"ok": applog.clear()}


@app.get("/api/rules")
def list_rules() -> dict:
    """业务规则列表：最新的在前。"""
    from agent.rule_store import store as rule_store

    return {"ok": True, "items": rule_store.list()}


@app.get("/api/rules/last")
def last_rule_injection() -> dict:
    """上一轮注入了哪些规则、跳过了哪些 —— 排查「写了规则却没生效」用。"""
    from agent.rule_store import store as rule_store

    return {"ok": True, "last": rule_store.last()}


@app.post("/api/rules")
def add_rule(payload: RuleIn) -> dict:
    """新增一条业务规则。kind=strict 每轮注入；kind=domain/dataset 必须给 target。"""
    from agent.rule_store import store as rule_store

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="规则不能为空")
    if payload.kind not in ("strict", "domain", "dataset", "topic"):
        raise HTTPException(status_code=400, detail="kind 只能是 strict / domain / dataset / topic")
    if payload.kind in ("domain", "dataset") and not payload.target.strip():
        raise HTTPException(status_code=400, detail="domain / dataset 类规则必须给 target")
    rule_id = rule_store.add(text, kind=payload.kind, target=payload.target, tags=payload.tags)
    if not rule_id:
        raise HTTPException(status_code=400, detail="规则重复，或缺少 target")
    return {"ok": True, "id": rule_id}


@app.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: str) -> dict:
    from agent.rule_store import store as rule_store

    if not rule_store.remove(rule_id):
        raise HTTPException(status_code=404, detail="没有这条规则")
    return {"ok": True}


def _after_turn(text: str, reply: str, sid: str, ds_id: str, turn_id: str) -> None:
    """一轮回答结束后的后台事：记忆抽取、话题更新、任务单、画像抽取。

    每一件都单独 try：后台出错不该让「回答已经给出」的请求失败，
    但必须进错误日志，否则这类问题永远没人发现。
    """
    # 事件表只记「对文件做了什么」，问答本身在 sessions.jsonl 里有全文，不写事件。
    # 长期记忆在下一轮两路召回中读取；本轮结束后的抽取仍跑在后台线程
    from agent import task_store, topic_store
    from agent.memory_store import remember_turn
    from agent.memory_store import store as memory_store
    from agent.profile_store import after_turn_async

    try:
        remember_turn(text, reply, session_id=sid, dataset_id=ds_id, turn_id=turn_id)
    except Exception as exc:  # noqa: BLE001
        applog.error("memory", "记忆抽取启动失败", exc, {"sid": sid})
    # 话题状态：每轮结束后由模型自行更新（后台线程），供下一轮助理解代词用
    try:
        topic_store.update_async(text, reply, session_id=sid, dataset_id=ds_id)
    except Exception as exc:  # noqa: BLE001
        applog.error("topic", "话题状态更新启动失败", exc, {"sid": sid})
    # 任务单：这次要交付什么、参数有哪些。参数既不是长期偏好也撑不过 5 轮，必须单独存
    try:
        task_store.store.update_async(text, reply, session_id=sid)
    except Exception as exc:  # noqa: BLE001
        applog.error("task", "任务单更新启动失败", exc, {"sid": sid})
    # 用户画像：后台线程里攒够几轮才抽一次，且只抽「用户是谁」，不抽发生过什么
    try:
        after_turn_async(sid, [item.get("text") or "" for item in memory_store.list()][:30])
    except Exception as exc:  # noqa: BLE001
        applog.error("profile", "画像抽取启动失败", exc, {"sid": sid})


def chat(payload: ChatIn) -> dict:
    """接入 DeepSeek：历史由服务端短期记忆维护，前端只传会话 id 和数据集。"""
    text = payload.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="消息不能为空")

    from agent.session_store import new_turn_id

    ds_id = payload.dataset_id.strip()
    sid = payload.session_id.strip()
    # 一轮一个 turn_id：短期记忆两条消息共用，长期记忆靠它指回原始对话
    turn_id = new_turn_id()

    try:
        reply = agent_graph.ask(text, ds_id, sid, turn_id=turn_id)
    except LLMNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        # 完整堆栈进日志，接口只回一句人话；用户照着「请求失败」来问时能对上
        applog.error("chat", "对话处理失败", exc,
                     {"sid": sid, "dataset_id": ds_id, "turn_id": turn_id, "q": text[:60]})
        message = str(exc) or exc.__class__.__name__
        raise HTTPException(status_code=502, detail=f"模型调用失败：{message}") from exc

    if not reply.strip():
        reply = "模型没有返回内容，请换个说法再问一次。"

    _after_turn(text, reply, sid, ds_id, turn_id)
    return {"ok": True, "reply": reply}


@app.post("/api/chat/stream")
def chat_stream(payload: ChatIn):
    """流式版对话：NDJSON 一行一个事件（delta / tool / done / error）。

    为什么用 NDJSON 而不是 SSE：前端用 fetch 发 POST，SSE 的 EventSource 只支持 GET；
    而 fetch + ReadableStream 逐行解析 NDJSON 是最省事的组合。
    """
    from fastapi.responses import StreamingResponse

    from agent.session_store import new_turn_id

    text = payload.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="消息不能为空")
    if not has_api_key():
        raise HTTPException(status_code=503, detail="没有配置 DEEPSEEK_API_KEY")

    ds_id = payload.dataset_id.strip()
    sid = payload.session_id.strip()
    turn_id = new_turn_id()
    # 终止开关：前端点「终止」时把 request_id 发过来，这里置位。
    # 用 Event 而不是布尔：置位是另一个线程（请求线程），读的是流式生成线程。
    cancel = _register_cancel(payload.request_id)

    def gen():
        answer = ""
        cancelled = False
        try:
            for event in agent_graph.ask_stream(text, ds_id, sid, turn_id=turn_id):
                if cancel.is_set():
                    cancelled = True
                    break
                if event.get("type") == "done":
                    answer = str(event.get("reply") or "")
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception as exc:  # noqa: BLE001 - 流式接口抓不到已发出的头，只能把错误写进流
            applog.error("chat.stream", "流式对话失败", exc,
                         {"sid": sid, "dataset_id": ds_id, "turn_id": turn_id, "q": text[:60]})
            yield json.dumps({"type": "error",
                              "detail": f"模型调用失败：{exc}"}, ensure_ascii=False) + "\n"
            return
        finally:
            _unregister_cancel(payload.request_id)
        if cancelled:
            # 终止的这一轮不写短期记忆、不跑后台抽取：用户没看到完整回答，
            # 记进去反而会让下一轮以为「已经答过了」。
            applog.info("chat", "用户终止了这一轮", {"sid": sid, "request_id": payload.request_id})
            yield json.dumps({"type": "cancelled"}, ensure_ascii=False) + "\n"
            return
        if not answer.strip():
            answer = "模型没有返回内容，请换个说法再问一次。"
            yield json.dumps({"type": "done", "reply": answer, "clarify": ""},
                             ensure_ascii=False) + "\n"
        _after_turn(text, answer, sid, ds_id, turn_id)

    return StreamingResponse(gen(), media_type="application/x-ndjson")


# 正在跑的流式请求：request_id → 终止开关。只活在这一轮里，结束后立刻删掉。
_CANCELS: dict[str, threading.Event] = {}
_CANCEL_LOCK = threading.Lock()


def _register_cancel(request_id: str) -> threading.Event:
    event = threading.Event()
    key = (request_id or "").strip()
    if key:
        with _CANCEL_LOCK:
            _CANCELS[key] = event
    return event


def _unregister_cancel(request_id: str) -> None:
    key = (request_id or "").strip()
    if not key:
        return
    with _CANCEL_LOCK:
        _CANCELS.pop(key, None)


class CancelIn(BaseModel):
    request_id: str = ""


@app.post("/api/chat/cancel")
def cancel_chat(payload: CancelIn) -> dict:
    """终止正在跑的那一轮。找不到（已经结束）就当成功，前端不用区分。"""
    key = payload.request_id.strip()
    with _CANCEL_LOCK:
        event = _CANCELS.get(key)
    if event is not None:
        event.set()
    return {"ok": True, "found": event is not None}


@app.delete("/api/sessions/{session_id}")
def drop_session(session_id: str) -> dict:
    """前端删对话时同步清掉服务端短期记忆，避免孤儿历史一直留着。"""
    from agent.session_store import store
    from agent import task_store
    from agent import topic_store

    store.clear(session_id)
    topic_store.store.clear(session_id)  # 话题状态随会话消亡，不跨会话保留
    task_store.store.clear(session_id)   # 任务单同理：没有会话就没有「这次任务」
    return {"ok": True}


@app.get("/api/sessions/{session_id}")
def session_stats(session_id: str) -> dict:
    """看一眼这段会话在服务端存了多少条，排查用。"""
    from agent.session_store import store

    return {"ok": True, **store.stats(session_id)}


@app.post("/api/sessions/{session_id}/sync")
def sync_session(session_id: str, payload: SyncIn) -> dict:
    """把前端已有的对话一次性导入服务端。

    给老会话迁移用：这些对话只存在于浏览器 localStorage，服务端没有，
    切回去继续问时模型会失忆。整段覆盖写，所以幂等，前端重复调也安全。
    """
    from agent.session_store import new_turn_id, store

    store.clear(session_id)
    count = 0
    turn_id = new_turn_id()
    for item in payload.messages:
        role = str(item.get("role") or "")
        # 一条 user 开一轮，紧跟的 assistant 归到同一轮；这样导入的历史也能被溯源
        if role == "user":
            turn_id = new_turn_id()
        if store.append(session_id, role, str(item.get("text") or ""), turn_id=turn_id):
            count += 1
    return {"ok": True, "imported": count}


# —— 长期记忆：事件表（给人看）与记忆表（喂模型）分开存，读接口也分开 ——
@app.get("/api/events")
def events(dataset_id: str = "", session_id: str = "", limit: int = 100) -> dict:
    """活动记录时间线：最新的在前。"""
    from agent.event_store import store

    return {"ok": True, "items": store.list(dataset_id.strip(), session_id.strip(), limit)}


@app.get("/api/memory")
def memories(scope: str = "") -> dict:
    """列出记忆（最新的在前）。scope 给 global 或 ds_xxx，不给就是全部。"""
    from agent.memory_store import KINDS, store

    return {"ok": True, "items": store.list(scope.strip()), "kinds": list(KINDS)}


@app.post("/api/memory")
def add_memory(payload: MemoryIn) -> dict:
    """手动记一条（用户在记忆面板里手写）。重复或为空都不算错误，只是没写进去。"""
    from agent.memory_store import store

    mid = store.append(payload.text, scope=payload.scope.strip() or "global",
                       kind=payload.kind, source={"manual": True})
    if not mid:
        return {"ok": False, "detail": "内容为空，或者这条已经记过了"}
    return {"ok": True, "id": mid}


@app.post("/api/memory/pin")
def pin_memory(payload: PinIn) -> dict:
    """「记住这条」：把一段回答压成一两条长期记忆。会调一次模型，所以同步返回。"""
    from agent.memory_store import pin

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="没有可记的内容")
    try:
        saved = pin(text, payload.session_id.strip(), payload.dataset_id.strip())
    except LLMNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"抽取记忆失败：{exc}") from exc
    return {"ok": True, "saved": saved}


@app.get("/api/memory/{memory_id}/turns")
def memory_turns(memory_id: str) -> dict:
    """这条记忆是从哪几轮对话来的，直接带上一问一答。

    查不到轮次的两种正常情况：会话被用户删了、或者这条是手工记的 ——
    用 missing 标出来，让界面照实说，不编造内容。
    """
    from agent.memory_store import store
    from agent.session_store import store as session_store

    turns = []
    for ref in store.turns_of(memory_id):
        turn = session_store.turn(ref.get("session_id"), ref.get("turn_id"))
        if turn is None:
            turns.append({"session_id": ref.get("session_id"), "turn_id": ref.get("turn_id"),
                          "missing": True})
        else:
            turns.append({"session_id": turn["session_id"], "turn_id": turn["turn_id"],
                          "user": turn["user"], "assistant": turn["assistant"],
                          "ts": turn["ts"], "missing": False})
    return {"ok": True, "turns": turns}


@app.delete("/api/memory/{memory_id}")
def drop_memory(memory_id: str) -> dict:
    from agent.memory_store import store

    return {"ok": True, "deleted": store.delete(memory_id)}


@app.get("/api/profile")
def profile() -> dict:
    """用户画像：全部条目 + 槽位清单 + 实际注入的那段文本。

    同时返回 block，是为了让用户能直接看到「我的画像到底往模型里塞了什么」，
    而不是只看一堆槽位自己脑补。
    """
    from agent.profile_store import LIST_SLOTS, SLOT_LABELS, SLOTS, store

    return {
        "ok": True,
        "items": store.entries(),
        "slots": [{"key": slot, "label": SLOT_LABELS.get(slot, slot),
                   "list": slot in LIST_SLOTS} for slot in SLOTS],
        "block": store.render(),
    }


@app.post("/api/profile")
def add_profile(payload: ProfileIn) -> dict:
    """手动加一条（等于把这一条设为生效值）。空值、槽位不认识、重复都不算错误。"""
    from agent.profile_store import store

    eid = store.add(payload.slot, payload.value, source_turn="manual")
    if not eid:
        return {"ok": False, "detail": "槽位不认识、内容为空，或者已经有一样的了"}
    return {"ok": True, "id": eid}


@app.delete("/api/profile/{entry_id}")
def drop_profile(entry_id: str) -> dict:
    """删一条。删掉单值槽位最新那条，就等于回滚到上一条。"""
    from agent.profile_store import store

    return {"ok": True, "deleted": store.delete(entry_id)}


@app.post("/api/profile/refresh")
def refresh_profile(payload: ProfileSessionIn) -> dict:
    """按当前会话重新抽一次画像（面板上的「重新分析」）。会调模型，同步返回。"""
    from agent.memory_store import store as memory_store
    from agent.profile_store import refresh
    from agent.session_store import store as session_store

    sid = payload.session_id.strip()
    if not sid:
        raise HTTPException(status_code=400, detail="缺少 session_id")
    messages = session_store.recent(sid, turns=12, max_chars=400)
    if not messages:
        return {"ok": True, "saved": []}
    known = [item.get("text") or "" for item in memory_store.list()][:30]
    try:
        saved = refresh(sid, messages, known)
    except LLMNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"抽取画像失败：{exc}") from exc
    return {"ok": True, "saved": saved}


def main() -> None:
    import uvicorn

    print(f"[AuthData] 界面地址: http://{HOST}:{PORT}/  (Ctrl+C 退出)")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    sys.exit(main())
