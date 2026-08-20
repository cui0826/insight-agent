import asyncio
import copy
import datetime
from typing import Any, Dict, List, Optional

from fastapi import WebSocket

from api.context import get_thread_context
from api.session_store import SessionStore
from api.sources import merge_sources

try:
    import builtins
except ImportError:
    builtins = None


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


class ToolMonitor:
    """把 Agent 运行事件同时发送到 WebSocket 与脚本运行时。"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.websocket_manager = None
        return cls._instance

    def set_websocket_manager(self, manager):
        self.websocket_manager = manager

    def _emit(self, event_type: str, message: str, data: Optional[Dict[str, Any]] = None):
        payload = {
            "type": "monitor_event",
            "event": event_type,
            "message": message,
            "data": data or {},
            "timestamp": _now(),
        }

        if self.websocket_manager:
            thread_id = get_thread_context()
            manager_loop = self.websocket_manager.loop
            if thread_id and manager_loop:
                try:
                    current_loop = asyncio.get_running_loop()
                except RuntimeError:
                    current_loop = None

                try:
                    coroutine = self.websocket_manager.send_to_thread(payload, thread_id)
                    if current_loop is manager_loop:
                        current_loop.create_task(coroutine)
                    else:
                        asyncio.run_coroutine_threadsafe(coroutine, manager_loop)
                except Exception as exc:
                    print(f"[Monitor] WebSocket send failed: {exc}")

        if builtins and hasattr(builtins, "runtime") and hasattr(builtins.runtime, "stream_writer"):
            try:
                builtins.runtime.stream_writer(payload)
            except Exception:
                pass

        print(f"[Monitor:{event_type}] {message}")

    def report_tool(self, tool_name: str, args: Dict[str, Any] = None):
        self._emit("tool_start", f"开始执行工具：{tool_name}", {"tool_name": tool_name, "args": args or {}})

    def report_assistant(self, assistant_name: str, args: Dict[str, Any] = None):
        self._emit(
            "assistant_call",
            f"正在调用助手：{assistant_name}",
            {"assistant_name": assistant_name, "args": args or {}},
        )

    def report_task_result(self, result: str):
        self._emit("task_result", "任务执行完成", {"result": result})

    def report_sources(self, sources: List[Dict[str, Any]]):
        """同步写入当前任务来源，再把来源事件推送到前端。"""
        normalized_sources = merge_sources([], sources)
        if not normalized_sources:
            return

        thread_id = get_thread_context()
        manager = self.websocket_manager or globals().get("manager")
        if thread_id and manager and hasattr(manager, "add_sources"):
            manager.add_sources(thread_id, normalized_sources)
        self._emit(
            "sources_found",
            f"已收集 {len(normalized_sources)} 条联网来源",
            {"sources": normalized_sources, "count": len(normalized_sources)},
        )

    def get_sources(self) -> List[Dict[str, Any]]:
        thread_id = get_thread_context()
        manager = self.websocket_manager or globals().get("manager")
        if not thread_id or not manager or not hasattr(manager, "get_sources"):
            return []
        return manager.get_sources(thread_id)

    def report_session_dir(self, path: str):
        self._emit("session_created", "任务工作区已创建", {"path": path})


monitor = ToolMonitor()


class ConnectionManager:
    """管理会话连接，同时保存任务快照和事件历史。"""

    def __init__(self, store: Optional[SessionStore] = None):
        self.active_connections: Dict[str, WebSocket] = {}
        self.store = store or SessionStore()
        self.task_states: Dict[str, Dict[str, Any]] = {}
        for saved_state in self.store.load_all():
            # 兼容来源功能上线前的旧快照。
            if not isinstance(saved_state.get("sources"), list):
                saved_state["sources"] = []
                self.store.save(saved_state)
            # 服务重启时，不能把中断中的任务伪装成仍在运行。
            if saved_state.get("status") in {"running", "uploading", "pending"}:
                saved_state["status"] = "failed"
                saved_state["error"] = "服务已重启，未完成的任务已中断"
                saved_state["updated_at"] = _now()
                self.store.save(saved_state)
            self.task_states[saved_state["thread_id"]] = saved_state
        self.loop = None
        self.max_events = 300

    def set_loop(self, loop):
        self.loop = loop
        monitor.set_websocket_manager(self)
        print(f"[Monitor] ConnectionManager bound to loop: {id(loop)}")

    def start_task(self, thread_id: str, query: str, output_format: str = "answer") -> Dict[str, Any]:
        timestamp = _now()
        previous = self.task_states.get(thread_id, {})
        state = {
            "thread_id": thread_id,
            "query": query,
            "output_format": output_format,
            "status": "running",
            "created_at": previous.get("created_at", timestamp),
            "updated_at": timestamp,
            "result": None,
            "error": None,
            "session_dir": previous.get("session_dir"),
            "sources": [],
            "events": [],
        }
        self.task_states[thread_id] = state
        self.store.save(state)
        return copy.deepcopy(state)

    def get_task(self, thread_id: str) -> Optional[Dict[str, Any]]:
        state = self.task_states.get(thread_id) or self.store.get(thread_id)
        if state:
            if not isinstance(state.get("sources"), list):
                state["sources"] = []
            self.task_states[thread_id] = state
        return copy.deepcopy(state) if state else None

    def list_tasks(self) -> List[Dict[str, Any]]:
        tasks = [copy.deepcopy(item) for item in self.task_states.values()]
        for task in tasks:
            if not isinstance(task.get("sources"), list):
                task["sources"] = []
        tasks.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        return tasks

    def get_sources(self, thread_id: str) -> List[Dict[str, Any]]:
        state = self.task_states.get(thread_id) or self.store.get(thread_id)
        if not state:
            return []
        return copy.deepcopy(state.get("sources") or [])

    def add_sources(self, thread_id: str, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        state = self.task_states.setdefault(
            thread_id,
            {
                "thread_id": thread_id,
                "query": "",
                "output_format": "answer",
                "status": "running",
                "created_at": _now(),
                "updated_at": _now(),
                "result": None,
                "error": None,
                "session_dir": None,
                "sources": [],
                "events": [],
            },
        )
        state["sources"] = merge_sources(state.get("sources"), sources)
        state["updated_at"] = _now()
        self.store.save(state)
        return copy.deepcopy(state["sources"])

    def fail_task(self, thread_id: str, error: str):
        self._update_from_event(
            thread_id,
            {
                "type": "monitor_event",
                "event": "error",
                "message": error,
                "data": {},
                "timestamp": _now(),
            },
        )

    def cancel_task(self, thread_id: str):
        state = self.task_states.get(thread_id)
        if not state:
            return
        event = {
            "type": "monitor_event",
            "event": "cancelled",
            "message": "任务已停止",
            "data": {},
            "timestamp": _now(),
        }
        self._update_from_event(thread_id, event)

    def _update_from_event(self, thread_id: str, message: Dict[str, Any]):
        state = self.task_states.setdefault(
            thread_id,
            {
                "thread_id": thread_id,
                "query": "",
                "output_format": "answer",
                "status": "running",
                "created_at": _now(),
                "updated_at": _now(),
                "result": None,
                "error": None,
                "session_dir": None,
                "sources": [],
                "events": [],
            },
        )
        event = copy.deepcopy(message)
        event.setdefault("timestamp", _now())
        state["events"].append(event)
        if len(state["events"]) > self.max_events:
            state["events"] = state["events"][-self.max_events :]

        event_type = event.get("event")
        data = event.get("data") or {}
        if event_type == "sources_found":
            state["sources"] = merge_sources(state.get("sources"), data.get("sources") or [])
        if event_type == "task_result":
            state["status"] = "completed"
            state["result"] = data.get("result", "")
            state["error"] = None
        elif event_type == "error":
            state["status"] = "failed"
            state["error"] = event.get("message") or "任务执行失败"
        elif event_type == "cancelled":
            state["status"] = "cancelled"
        elif event_type == "session_created":
            state["session_dir"] = data.get("path")
            state["status"] = "running"
        elif state.get("status") not in {"completed", "failed", "cancelled"}:
            state["status"] = "running"
        state["updated_at"] = event.get("timestamp") or _now()
        self.store.save(state)

    async def connect(self, websocket: WebSocket, thread_id: str):
        await websocket.accept()
        old_connection = self.active_connections.get(thread_id)
        if old_connection and old_connection is not websocket:
            try:
                await old_connection.close(code=1000)
            except Exception:
                pass
        self.active_connections[thread_id] = websocket
        await websocket.send_json(
            {
                "type": "connection_ready",
                "thread_id": thread_id,
                "task": self.get_task(thread_id),
                "timestamp": _now(),
            }
        )
        print(f"[WebSocket] connected: {thread_id}")

    def disconnect(self, websocket: WebSocket, thread_id: str):
        if self.active_connections.get(thread_id) is websocket:
            self.active_connections.pop(thread_id, None)
        print(f"[WebSocket] disconnected: {thread_id}")

    async def send_personal_message(self, message: str, websocket: WebSocket):
        await websocket.send_text(message)

    async def send_to_thread(self, message: Dict[str, Any], thread_id: str):
        self._update_from_event(thread_id, message)
        websocket = self.active_connections.get(thread_id)
        if not websocket:
            return
        try:
            await websocket.send_json(message)
        except Exception as exc:
            print(f"[WebSocket] send failed for {thread_id}: {exc}")
            self.disconnect(websocket, thread_id)


manager = ConnectionManager()



