import asyncio
import json
import re
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from agent.main_agent import run_deep_agent
from api.analysis_report import build_analysis_markdown, write_markdown_pdf
from api.data_profiler import build_cross_file_summary, is_supported_data_file, profile_data_file, query_data_file
from api.monitor import manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    manager.set_loop(asyncio.get_running_loop())
    yield


app = FastAPI(title="Insight Agent", docs_url="/docs", redoc_url=None, lifespan=lifespan)

output_dir = project_root / "output"
updated_dir = project_root / "updated"
web_dir = project_root / "web"
output_dir.mkdir(exist_ok=True)
updated_dir.mkdir(exist_ok=True)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

if web_dir.exists():
    app.mount("/assets", StaticFiles(directory=web_dir), name="assets")


@app.middleware("http")
async def no_cache_frontend(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-store"
    return response


class TaskRequest(BaseModel):
    query: str = Field(min_length=1, max_length=20000)
    thread_id: Optional[str] = None
    output_format: str = "answer"


class AnalysisExportRequest(BaseModel):
    query: str = Field(min_length=1, max_length=20000)
    output_format: str = "markdown"
    date_from: Optional[str] = None
    date_to: Optional[str] = None


class AnalysisConfigRequest(BaseModel):
    dedup_strategy: str = "exact"
    refund_warning: float = 0.1
    refund_critical: float = 0.2
    store_gap_ratio: float = 0.25
    field_mappings: Dict[str, Dict[str, str]] = Field(default_factory=dict)


DEFAULT_ANALYSIS_CONFIG: Dict[str, Any] = {
    "dedup_strategy": "exact",
    "refund_warning": 0.1,
    "refund_critical": 0.2,
    "store_gap_ratio": 0.25,
    "field_mappings": {},
}

background_tasks: Dict[str, asyncio.Task] = {}
THREAD_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024


def _validate_thread_id(thread_id: str) -> str:
    value = str(thread_id or "").strip()
    if not THREAD_ID_PATTERN.fullmatch(value):
        raise HTTPException(status_code=422, detail="会话 ID 格式无效")
    return value


def _compose_analysis_query(query: str, date_from: Optional[str] = None, date_to: Optional[str] = None) -> str:
    normalized = str(query or "").strip()
    if bool(date_from) != bool(date_to):
        raise HTTPException(status_code=422, detail="日期范围必须同时填写开始日期和结束日期")
    if date_from and date_to:
        try:
            start = datetime.fromisoformat(date_from).date()
            end = datetime.fromisoformat(date_to).date()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="日期格式必须为 YYYY-MM-DD") from exc
        if start > end:
            start, end = end, start
        normalized += f"\n日期范围：{start.isoformat()} 至 {end.isoformat()}"
    return normalized[:20000]


def _normalize_analysis_config(value: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    source = value or {}
    strategy = str(source.get("dedup_strategy") or "exact").strip().lower()
    if strategy not in {"none", "exact", "order_id", "store_order_id"}:
        strategy = "exact"

    def number(name: str, default: float, minimum: float, maximum: float) -> float:
        try:
            result = float(source.get(name, default))
        except (TypeError, ValueError):
            result = default
        return round(min(max(result, minimum), maximum), 4)

    warning = number("refund_warning", 0.1, 0.0, 1.0)
    critical = number("refund_critical", 0.2, warning, 1.0)
    mappings: Dict[str, Dict[str, str]] = {}
    raw_mappings = source.get("field_mappings")
    if isinstance(raw_mappings, dict):
        for file_name, mapping in list(raw_mappings.items())[:50]:
            if not isinstance(mapping, dict):
                continue
            safe_file_name = Path(str(file_name)).name
            if not safe_file_name:
                continue
            mappings[safe_file_name] = {
                str(field)[:80]: str(column)[:240]
                for field, column in list(mapping.items())[:30]
                if str(field).strip() and str(column).strip()
            }
    return {
        "dedup_strategy": strategy,
        "refund_warning": warning,
        "refund_critical": critical,
        "store_gap_ratio": number("store_gap_ratio", 0.25, 0.01, 1.0),
        "field_mappings": mappings,
    }


def _analysis_config_path(thread_id: str) -> Path:
    valid_thread_id = _validate_thread_id(thread_id)
    session_dir = (updated_dir / f"session_{valid_thread_id}").resolve()
    if not session_dir.is_relative_to(updated_dir.resolve()):
        raise HTTPException(status_code=403, detail="分析配置目录无效")
    return session_dir / ".analysis-config.json"


def _load_analysis_config(thread_id: str) -> Dict[str, Any]:
    path = _analysis_config_path(thread_id)
    if not path.is_file():
        return dict(DEFAULT_ANALYSIS_CONFIG)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULT_ANALYSIS_CONFIG)
    return _normalize_analysis_config(value if isinstance(value, dict) else None)


def _save_analysis_config(thread_id: str, value: Dict[str, Any]) -> Dict[str, Any]:
    path = _analysis_config_path(thread_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = _normalize_analysis_config(value)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)
    return normalized


def _history_trend(history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    trend: List[Dict[str, Any]] = []
    previous: Optional[Dict[str, Any]] = None
    for item in history[-20:]:
        totals = item.get("totals") or {}
        point = {
            "id": item.get("id"),
            "created_at": item.get("created_at"),
            "query": item.get("query"),
            "output_format": item.get("output_format"),
            "order_count": int(totals.get("order_count") or 0),
            "sales_amount": round(float(totals.get("sales_amount") or 0), 2),
            "refund_rate": totals.get("refund_rate"),
            "average_order_value": totals.get("average_order_value"),
        }
        if previous:
            point["sales_amount_change"] = round(point["sales_amount"] - float(previous.get("sales_amount") or 0), 2)
            point["order_count_change"] = point["order_count"] - int(previous.get("order_count") or 0)
        else:
            point["sales_amount_change"] = None
            point["order_count_change"] = None
        trend.append(point)
        previous = point
    return trend

def _history_path(session_dir: Path) -> Path:
    return session_dir / ".analysis-history.json"


def _load_analysis_history(session_dir: Path) -> List[Dict[str, Any]]:
    path = _history_path(session_dir)
    if not path.is_file():
        return []
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value[-20:] if isinstance(value, list) else []
    except (OSError, ValueError, TypeError):
        return []


def _save_analysis_history(session_dir: Path, item: Dict[str, Any]) -> List[Dict[str, Any]]:
    history = _load_analysis_history(session_dir)
    history.append(item)
    history = history[-20:]
    _history_path(session_dir).write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return history

def _compare_cross_file_summary(current: Dict[str, Any], previous: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not previous:
        return None
    current_totals = current.get("totals") or {}
    previous_totals = previous.get("totals") or {}
    return {
        "previous_created_at": previous.get("created_at"),
        "order_count_change": int(current_totals.get("order_count") or 0) - int(previous_totals.get("order_count") or 0),
        "sales_amount_change": round(float(current_totals.get("sales_amount") or 0) - float(previous_totals.get("sales_amount") or 0), 2),
        "refund_rate_change": round(float(current_totals.get("refund_rate") or 0) - float(previous_totals.get("refund_rate") or 0), 4),
    }


@app.get("/")
async def index():
    index_file = web_dir / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="前端页面尚未安装")
    return FileResponse(index_file)


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "insight-agent"}



@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)

def _format_instruction(output_format: str) -> str:
    instructions = {
        "answer": "\n\n【输出要求】直接在对话中给出清晰、结构化的最终答案，不必为了保存而创建文件。",
        "markdown": "\n\n【输出要求】请使用 generate_markdown 工具生成一份 Markdown 文件，并在最终回答中概括结论和文件名。",
        "pdf": "\n\n【输出要求】请先生成 Markdown，再使用 convert_md_to_pdf 工具生成 PDF，并在最终回答中概括结论和文件名。",
    }
    return instructions.get(output_format, instructions["answer"])


async def _execute_task(thread_id: str, query: str):
    try:
        await run_deep_agent(query, thread_id)
        await asyncio.sleep(0.05)
        state = manager.get_task(thread_id)
        if state and state.get("status") == "running":
            await manager.send_to_thread(
                {
                    "type": "monitor_event",
                    "event": "error",
                    "message": "任务已结束，但没有收到最终结果，请重试。",
                    "data": {},
                },
                thread_id,
            )
    except asyncio.CancelledError:
        await manager.send_to_thread(
            {
                "type": "monitor_event",
                "event": "cancelled",
                "message": "任务已由用户停止",
                "data": {},
            },
            thread_id,
        )
        raise
    except Exception as exc:
        await manager.send_to_thread(
            {
                "type": "monitor_event",
                "event": "error",
                "message": f"任务执行失败：{exc}",
                "data": {},
            },
            thread_id,
        )
    finally:
        background_tasks.pop(thread_id, None)


@app.post("/api/task")
async def run_task(request: TaskRequest):
    thread_id = _validate_thread_id(request.thread_id or str(uuid.uuid4()))
    running = background_tasks.get(thread_id)
    if running and not running.done():
        raise HTTPException(status_code=409, detail="该会话已有任务正在运行")

    output_format = request.output_format if request.output_format in {"answer", "markdown", "pdf"} else "answer"
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="请输入任务内容")

    manager.start_task(thread_id, query, output_format)
    task = asyncio.create_task(_execute_task(thread_id, query + _format_instruction(output_format)))
    background_tasks[thread_id] = task
    return {"status": "started", "thread_id": thread_id, "output_format": output_format}


@app.post("/api/tasks/{thread_id}/cancel")
async def cancel_task(thread_id: str):
    task = background_tasks.get(thread_id)
    if not task or task.done():
        state = manager.get_task(thread_id)
        if not state:
            raise HTTPException(status_code=404, detail="任务不存在")
        return {"status": state.get("status"), "thread_id": thread_id}
    task.cancel()
    return {"status": "cancelling", "thread_id": thread_id}


@app.get("/api/tasks")
async def list_tasks():
    return {"tasks": manager.list_tasks()}


def _session_files(thread_id: str):
    session_dir = (output_dir / f"session_{thread_id}").resolve()
    if not session_dir.is_relative_to(output_dir.resolve()) or not session_dir.exists():
        return []

    files = []
    for file_path in session_dir.rglob("*"):
        if file_path.is_file() and not file_path.name.startswith("."):
            stat = file_path.stat()
            files.append(
                {
                    "name": file_path.name,
                    "path": str(file_path),
                    "relative_path": str(file_path.relative_to(session_dir)).replace("\\", "/"),
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                }
            )
    files.sort(key=lambda item: item["mtime"], reverse=True)
    return files


@app.get("/api/tasks/{thread_id}")
async def get_task(thread_id: str):
    state = manager.get_task(thread_id)
    if not state:
        return {
            "thread_id": thread_id,
            "status": "missing",
            "query": "",
            "output_format": "answer",
            "created_at": None,
            "updated_at": None,
            "result": None,
            "error": "任务状态已随服务重启清理",
            "session_dir": None,
            "sources": [],
            "events": [],
            "files": _session_files(thread_id),
        }
    state["files"] = _session_files(thread_id)
    return state


@app.get("/api/tasks/{thread_id}/files")
async def get_task_files(thread_id: str):
    return {"files": _session_files(thread_id)}


def _session_data_files(thread_id: str) -> List[Path]:
    valid_thread_id = _validate_thread_id(thread_id)
    files_by_name: Dict[str, Path] = {}
    for root in (updated_dir, output_dir):
        session_dir = (root / f"session_{valid_thread_id}").resolve()
        if not session_dir.is_relative_to(root.resolve()) or not session_dir.is_dir():
            continue
        for file_path in session_dir.rglob("*"):
            if file_path.is_file() and is_supported_data_file(file_path):
                files_by_name.setdefault(file_path.name.lower(), file_path)
    return sorted(files_by_name.values(), key=lambda item: item.name.lower())


def _safe_profile(file_path: Path, query: Optional[str] = None, config: Optional[Dict[str, Any]] = None):
    try:
        settings = _normalize_analysis_config(config)
        field_mapping = (settings.get("field_mappings") or {}).get(file_path.name) or {}
        thresholds = {
            "refund_warning": settings["refund_warning"],
            "refund_critical": settings["refund_critical"],
            "store_gap_ratio": settings["store_gap_ratio"],
        }
        profile = profile_data_file(
            file_path,
            field_mapping=field_mapping,
            dedup_strategy=settings["dedup_strategy"],
            anomaly_thresholds=thresholds,
        )
        if query:
            profile["query_analysis"] = query_data_file(
                file_path,
                query,
                field_mapping=field_mapping,
                dedup_strategy=settings["dedup_strategy"],
                anomaly_thresholds=thresholds,
            )
        return profile
    except Exception as exc:
        return {
            "file_name": file_path.name,
            "extension": file_path.suffix.lower(),
            "error": str(exc),
            "warnings": [],
        }


@app.get("/api/tasks/{thread_id}/analysis-config")
async def get_analysis_config(thread_id: str):
    valid_thread_id = _validate_thread_id(thread_id)
    return {"config": _load_analysis_config(valid_thread_id)}


@app.put("/api/tasks/{thread_id}/analysis-config")
async def update_analysis_config(thread_id: str, request: AnalysisConfigRequest):
    valid_thread_id = _validate_thread_id(thread_id)
    config = _save_analysis_config(valid_thread_id, request.model_dump())
    return {"status": "saved", "config": config}


@app.get("/api/tasks/{thread_id}/data-profiles")
async def get_task_data_profiles(
    thread_id: str,
    query: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    valid_thread_id = _validate_thread_id(thread_id)
    files = _session_data_files(valid_thread_id)
    config = _load_analysis_config(valid_thread_id)
    normalized_query = _compose_analysis_query(query or "", date_from, date_to) or None
    profiles = await asyncio.gather(
        *(asyncio.to_thread(_safe_profile, file_path, normalized_query, config) for file_path in files)
    )
    analyses = [
        profile["query_analysis"]
        for profile in profiles
        if isinstance(profile, dict) and profile.get("query_analysis")
    ]
    thresholds = {
        "refund_warning": config["refund_warning"],
        "refund_critical": config["refund_critical"],
        "store_gap_ratio": config["store_gap_ratio"],
    }
    cross_file_summary = build_cross_file_summary(analyses, thresholds) if analyses else None
    for analysis in analyses:
        analysis.pop("order_records", None)
    session_dir = (output_dir / f"session_{valid_thread_id}").resolve()
    history = _load_analysis_history(session_dir) if session_dir.is_dir() else []
    return {
        "profiles": profiles,
        "cross_file_summary": cross_file_summary,
        "history": history,
        "history_trend": _history_trend(history),
        "config": config,
    }


@app.get("/api/tasks/{thread_id}/analysis-history")
async def get_analysis_history(thread_id: str):
    valid_thread_id = _validate_thread_id(thread_id)
    session_dir = (output_dir / f"session_{valid_thread_id}").resolve()
    if not session_dir.is_relative_to(output_dir.resolve()):
        raise HTTPException(status_code=403, detail="输出目录无效")
    history = _load_analysis_history(session_dir)
    return {"history": history, "trend": _history_trend(history)}


@app.delete("/api/tasks/{thread_id}/analysis-history/{history_id}")
async def delete_analysis_history_item(thread_id: str, history_id: str):
    valid_thread_id = _validate_thread_id(thread_id)
    session_dir = (output_dir / f"session_{valid_thread_id}").resolve()
    if not session_dir.is_relative_to(output_dir.resolve()):
        raise HTTPException(status_code=403, detail="输出目录无效")
    history = _load_analysis_history(session_dir)
    filtered = [item for item in history if str(item.get("id") or "") != str(history_id)]
    if len(filtered) == len(history):
        raise HTTPException(status_code=404, detail="历史报告不存在")
    _history_path(session_dir).write_text(
        json.dumps(filtered, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"status": "deleted", "history": filtered, "trend": _history_trend(filtered)}


@app.delete("/api/tasks/{thread_id}/analysis-history")
async def clear_analysis_history(thread_id: str):
    valid_thread_id = _validate_thread_id(thread_id)
    session_dir = (output_dir / f"session_{valid_thread_id}").resolve()
    if not session_dir.is_relative_to(output_dir.resolve()):
        raise HTTPException(status_code=403, detail="输出目录无效")
    path = _history_path(session_dir)
    if path.is_file():
        path.unlink()
    return {"status": "cleared", "history": [], "trend": []}


@app.post("/api/tasks/{thread_id}/analysis-export")
async def export_task_analysis(thread_id: str, request: AnalysisExportRequest):
    valid_thread_id = _validate_thread_id(thread_id)
    output_format = request.output_format.lower().strip()
    if output_format not in {"markdown", "pdf"}:
        raise HTTPException(status_code=422, detail="导出格式仅支持 markdown 或 pdf")

    effective_query = _compose_analysis_query(request.query, request.date_from, request.date_to)
    files = _session_data_files(valid_thread_id)
    if not files:
        raise HTTPException(status_code=404, detail="当前会话没有可分析的 CSV 或 Excel 文件")
    config = _load_analysis_config(valid_thread_id)
    thresholds = {
        "refund_warning": config["refund_warning"],
        "refund_critical": config["refund_critical"],
        "store_gap_ratio": config["store_gap_ratio"],
    }
    analyses = await asyncio.gather(
        *(
            asyncio.to_thread(
                query_data_file,
                file_path,
                effective_query,
                (config.get("field_mappings") or {}).get(file_path.name) or {},
                config["dedup_strategy"],
                thresholds,
            )
            for file_path in files
        )
    )
    cross_file_summary = build_cross_file_summary(analyses, thresholds)

    session_dir = (output_dir / f"session_{valid_thread_id}").resolve()
    if not session_dir.is_relative_to(output_dir.resolve()):
        raise HTTPException(status_code=403, detail="输出目录无效")
    session_dir.mkdir(parents=True, exist_ok=True)
    history = _load_analysis_history(session_dir)
    history_comparison = _compare_cross_file_summary(
        cross_file_summary,
        history[-1] if history else None,
    )

    markdown_text = build_analysis_markdown(
        effective_query,
        analyses,
        cross_file_summary,
        history_comparison,
    )
    markdown_path = session_dir / "data-analysis-report.md"
    markdown_path.write_text(markdown_text, encoding="utf-8")
    exported_path = markdown_path

    if output_format == "pdf":
        pdf_path = session_dir / "data-analysis-report.pdf"
        try:
            await asyncio.to_thread(write_markdown_pdf, markdown_text, pdf_path)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"PDF 生成失败：{exc}") from exc
        exported_path = pdf_path

    created_at = datetime.now().astimezone().isoformat(timespec="seconds")
    snapshot = {
        "id": datetime.now().strftime("%Y%m%d%H%M%S%f"),
        "created_at": created_at,
        "query": effective_query,
        "output_format": output_format,
        "totals": cross_file_summary.get("totals") or {},
        "stores": cross_file_summary.get("stores") or [],
        "anomalies": cross_file_summary.get("anomalies") or [],
        "quality": cross_file_summary.get("quality") or {},
        "deduplication": cross_file_summary.get("deduplication") or {},
        "config": config,
        "file_name": exported_path.name,
    }
    history = _save_analysis_history(session_dir, snapshot)

    stat = exported_path.stat()
    return {
        "status": "created",
        "file": {
            "name": exported_path.name,
            "path": str(exported_path),
            "size": stat.st_size,
            "mtime": stat.st_mtime,
        },
        "cross_file_summary": cross_file_summary,
        "history_comparison": history_comparison,
        "history": history,
        "history_trend": _history_trend(history),
        "config": config,
    }

@app.post("/api/upload")
async def upload_files(files: List[UploadFile] = File(...), thread_id: str = Form(...)):
    valid_thread_id = _validate_thread_id(thread_id)
    target_dir = (updated_dir / f"session_{valid_thread_id}").resolve()
    if not target_dir.is_relative_to(updated_dir.resolve()):
        raise HTTPException(status_code=403, detail="上传目录无效")
    target_dir.mkdir(parents=True, exist_ok=True)
    saved_files = []
    data_files = []

    for file in files:
        safe_name = Path(file.filename or "").name
        if not safe_name:
            continue
        file_path = target_dir / safe_name
        temp_path = target_dir / f".{safe_name}.{uuid.uuid4().hex}.uploading"
        total_size = 0
        try:
            with temp_path.open("wb") as buffer:
                while True:
                    chunk = await file.read(UPLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail=f"文件 {safe_name} 超过 50 MB 上传限制")
                    buffer.write(chunk)
            temp_path.replace(file_path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()
        saved_files.append(safe_name)
        if is_supported_data_file(file_path):
            data_files.append(safe_name)

    return {"status": "uploaded", "files": saved_files, "data_files": data_files}


@app.get("/api/download")
async def download_file(path: str):
    try:
        abs_path = Path(path).resolve()
        if not abs_path.is_relative_to(output_dir.resolve()):
            raise HTTPException(status_code=403, detail="只能下载输出目录中的文件")
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="无效的文件路径")

    if not abs_path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(abs_path, filename=abs_path.name)


@app.get("/api/files")
async def list_files(path: str):
    try:
        abs_path = Path(path).resolve()
        if not abs_path.is_relative_to(output_dir.resolve()):
            raise HTTPException(status_code=403, detail="只能访问输出目录")
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="无效的目录路径")

    if not abs_path.is_dir():
        raise HTTPException(status_code=404, detail="目录不存在")

    files = []
    for file_path in abs_path.rglob("*"):
        if file_path.is_file() and not file_path.name.startswith("."):
            stat = file_path.stat()
            files.append({"name": file_path.name, "path": str(file_path), "size": stat.st_size, "mtime": stat.st_mtime})
    files.sort(key=lambda item: item["mtime"], reverse=True)
    return {"files": files}


@app.websocket("/ws/{thread_id}")
async def websocket_endpoint(websocket: WebSocket, thread_id: str):
    await manager.connect(websocket, thread_id)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, thread_id)
    except Exception as exc:
        print(f"[WebSocket] connection error: {exc}")
        manager.disconnect(websocket, thread_id)


if __name__ == "__main__":
    uvicorn.run("api.server:app", host="127.0.0.1", port=8000, reload=False)

