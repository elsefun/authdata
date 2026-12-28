"""任务单：这段会话「这次要交付什么」，以及它的参数。

和另外几张表的分工，别混：
  · 话题状态（topics.json）：在聊哪个对象，用来解开「它」「这份」；
  · 任务单（tasks.json）：这次要产出什么，参数有哪些（年份、条件、格式）；
  · 长期记忆（memory.jsonl）：换一份数据仍然成立的判断（口径、偏好、纠正）；
  · 事件表（events.jsonl）：对文件实际做了什么。

为什么任务参数必须单独存：
「2024 年」「30% 预付」这类限定条件，换一份数据就不成立，所以进不了长期记忆；
又会在 5 轮之后滚出短期历史窗口。不单独存，用户 20 轮后说「把这些合同导出来」
时，年份和付款条件就丢了，只能反问。

为什么一个会话可以有多条：
同一段对话里常常先导合同、再看销量趋势、再重跑四层。只留最后一条，
用户回头说「再把刚才那批合同导一次」时就对不上参数了。所以按任务存多条，
但**注入只取最近活跃的两条** —— 三条以上参数会互相污染，
「导出这些」到底用哪套年份，模型没有任何依据。

存 data/sessions/tasks.json，一个会话一个列表，整份写回。
"""
from __future__ import annotations

from . import applog

import json
import os
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
TASKS_PATH = DATA_DIR / "sessions" / "tasks.json"

MAX_TASKS = 5           # 一个会话最多留几条任务，多了说明这不算「一次交付」
MAX_PARAMS = 8          # 单条任务最多几个参数
MAX_KEY_CHARS = 12      # 参数名（年份 / 付款条件）
MAX_VALUE_CHARS = 40    # 参数值
MAX_GOAL_CHARS = 60
MAX_INJECT = 2          # 每轮最多注入几条活跃任务
MAX_RENDER_CHARS = 500  # 注入窗口的上限：任务单每轮都在，不能没有天花板

_LOCK = threading.Lock()

TASK_SYSTEM = """你负责维护一段对话的「任务单」：用户这次要交付什么。

只输出 JSON，不要解释，不要加代码围栏：
{"task_id": "t1 或 new", "goal": "一句话的交付物", "params": {"参数名": "值"},
 "status": "active 或 done"}

判断是哪一条任务：
- 给你的是这段会话已有的任务（id、目标、状态、参数）。
- 用户这一轮在**继续或修改**某一件事，就返回那条的 task_id，把整体状态更新后来。
- 用户开始**另一件事**，返回 task_id = "new"。
- 用户只是闲聊、问概念、没有要交付的东西：goal 和 params 都留空，task_id 留空，
  表示这一轮不动任务单。

字段规则：
- goal：一句话说清交付物，例如「把 2024 年合同导出成表格」。
- params：只放**这次任务**的限定条件：年份、时间范围、地区、金额门槛、付款条件、
  输出格式、筛选条件。参数名用短词（年份 / 地区 / 付款条件 / 输出格式）。
- 不要把长期偏好写进 params（那是画像），也不要把指标口径写进去（那是长期记忆）。
- **保留仍然有效的参数，丢掉已经失效的**：用户换了对象或改了口径，旧参数不要带过来。
  宁可少记，也不要留一个过期参数误导下一轮。
- 任务已经交付完成，返回那条的 task_id 并把 status 改为 done（参数可以留着备查）。
"""


def _short(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _clean_params(raw) -> dict[str, str]:
    params: dict[str, str] = {}
    if not isinstance(raw, dict):
        return params
    for key, value in raw.items():
        name = _short(key, MAX_KEY_CHARS)
        text = _short(value, MAX_VALUE_CHARS)
        if not name or not text or name in params:
            continue
        params[name] = text
        if len(params) >= MAX_PARAMS:
            break
    return params


def _clean_task(raw: dict, task_id: str = "") -> dict:
    """把一条任务洗成能存储的形状；调用方负责决定是新建还是替换。"""
    return {
        "id": task_id or uuid.uuid4().hex[:8],
        "goal": _short(raw.get("goal"), MAX_GOAL_CHARS),
        "params": _clean_params(raw.get("params")),
        "status": "done" if str(raw.get("status") or "").strip().lower() == "done" else "active",
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


class TaskStore:
    """整库读一次放内存，每次更新整份写回（文件小，每个会话最多几条）。"""

    def __init__(self, path: Path = TASKS_PATH) -> None:
        self._path = path
        self._items: dict[str, list[dict]] = {}
        self._read()

    def _read(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            self._items = {}
            return
        if not isinstance(raw, dict):
            return
        for sid, value in raw.items():
            # 兼容旧格式：以前一个会话只有一条，dict 直接当列表里的一条
            if isinstance(value, dict):
                tasks = [value] if (value.get("goal") or value.get("params")) else []
            elif isinstance(value, list):
                tasks = [item for item in value if isinstance(item, dict)]
            else:
                continue
            cleaned = []
            for item in tasks:
                task = _clean_task(item, str(item.get("id") or ""))
                task["updated_at"] = str(item.get("updated_at") or task["updated_at"])
                cleaned.append(task)
            if cleaned:
                self._items[str(sid)] = cleaned[-MAX_TASKS:]

    def _write(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            pass

    def list(self, session_id: str) -> list[dict]:
        """这段会话的任务，最久在前（注入时会倒过来取最近的）。"""
        with _LOCK:
            return [dict(item) for item in self._items.get((session_id or "").strip(), [])]

    def find(self, task_id: str) -> tuple[str, dict] | tuple[None, None]:
        """按任务 id 跨会话查一条（id 是 uuid，全局唯一）。"""
        target = (task_id or "").strip()
        if not target:
            return None, None
        with _LOCK:
            for sid, tasks in self._items.items():
                for item in tasks:
                    if item.get("id") == target:
                        return sid, dict(item)
        return None, None

    def clear(self, session_id: str) -> None:
        with _LOCK:
            if self._items.pop((session_id or "").strip(), None) is not None:
                self._write()

    def render(self, session_id: str) -> str:
        """给回答角色看的任务单片段：只带最近活跃的两条；没有就返回空串。"""
        tasks = [t for t in self.list(session_id) if t.get("status") != "done"]
        if not tasks:
            return ""
        picked = tasks[-MAX_INJECT:]
        lines = ["## 本次任务单（活跃任务，最近使用的排在后面）"]
        for task in picked:
            params = "；".join(f"{k}={v}" for k, v in (task.get("params") or {}).items())
            lines.append(f"- [{task.get('id')}] {task.get('goal')}"
                         + (f"｜参数：{params}" if params else ""))
        if len(tasks) > len(picked):
            lines.append(f"（另有 {len(tasks) - len(picked)} 条较早的任务未列出，需要时用 read_task 取）")
        lines.append("用户追问时直接沿用这些参数，不要重复询问已经确定的项；"
                     "只有一条任务时按它执行；有多条且无法判断说的是哪一条，才反问，"
                     "而且一轮最多问一次。")
        return "\n".join(lines)[:MAX_RENDER_CHARS]

    def apply_update(self, session_id: str, raw: dict) -> None:
        """按模型输出更新：命中 id 就改那条，给了 new 就新建，空输出不动任务单。"""
        sid = (session_id or "").strip()
        if not sid or not isinstance(raw, dict):
            return
        task_id = str(raw.get("task_id") or "").strip().strip("[]")
        goal = _short(raw.get("goal"), MAX_GOAL_CHARS)
        params = _clean_params(raw.get("params"))

        with _LOCK:
            tasks = list(self._items.get(sid, []))
            ids = {item.get("id"): item for item in tasks}

            if not goal and not params:
                # 这一轮没提交付物：只在明确说「那条完成了」时改状态，绝不整片清空
                if task_id in ids and str(raw.get("status")).lower() == "done":
                    ids[task_id]["status"] = "done"
                    ids[task_id]["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._items[sid] = tasks
                    self._write()
                return

            if task_id in ids:
                updated = _clean_task(raw, task_id)
                tasks = [updated if item.get("id") == task_id else item for item in tasks]
            else:
                tasks.append(_clean_task(raw))

            self._items[sid] = self._trim(tasks)
            self._write()

    @staticmethod
    def _trim(tasks: list[dict]) -> list[dict]:
        """超上限先淘汰已交付且最久没动的，再淘汰最久没动的。"""
        if len(tasks) <= MAX_TASKS:
            return tasks
        done = [t for t in tasks if t.get("status") == "done"]
        active = [t for t in tasks if t.get("status") != "done"]
        room = MAX_TASKS - len(active)
        if room <= 0:
            return active[-MAX_TASKS:]
        return done[-room:] + active if room > 0 else active[-MAX_TASKS:]

    def update_async(self, question: str, answer: str, session_id: str) -> None:
        """后台按这一轮更新任务单；失败就保持原状，绝不打断对话。"""
        sid = (session_id or "").strip()
        if not sid:
            return
        existing = self.list(sid)
        if not existing and not (question or "").strip():
            return

        def run() -> None:
            try:
                from .llm import get_llm
                from langchain_core.messages import HumanMessage, SystemMessage

                payload = json.dumps(
                    [{"id": t.get("id"), "goal": t.get("goal"), "status": t.get("status"),
                      "params": t.get("params") or {}} for t in existing],
                    ensure_ascii=False)
                messages = [
                    SystemMessage(content=TASK_SYSTEM),
                    HumanMessage(content=(
                        f"这段会话已有的任务：{payload or '（无）'}\n\n"
                        f"这一轮用户说：{question}\n\n助手回答：{str(answer)[:600]}\n\n"
                        "请输出更新后的任务 JSON。"))
                ]
                reply = get_llm().invoke(messages)
                raw = _loads(str(getattr(reply, "content", "") or ""))
                if raw is not None:
                    self.apply_update(sid, raw)
            except Exception as exc:  # noqa: BLE001 - 后台失败只留日志
                applog.raw_line(f"[task] 任务单更新失败：{exc!r}")

        threading.Thread(target=run, daemon=True).start()


def _loads(text: str) -> dict | None:
    """容忍代码围栏和前后废话；解析不出就返回 None，不硬凑。"""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        raw = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return raw if isinstance(raw, dict) else None


# 进程内单例：模块级创建，启动时读一次
store = TaskStore()
