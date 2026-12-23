"""FastAPI web dashboard and REST API for Shishui."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from shishui.agent import agent
from shishui.charts import generate_chart
from shishui.config import settings
from shishui.data_sources import registry
from shishui.reporter import deliver_report, list_reports
from shishui.safety import resolve_safe_path, sanitize_filename
from shishui.scheduler import scheduler


@asynccontextmanager
async def lifespan(_app: FastAPI):
    scheduler.set_runner(agent.run_background)
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Shishui — Agentic AI Data Analyst", lifespan=lifespan)

if settings.reports_dir.exists():
    app.mount("/reports", StaticFiles(directory=str(settings.reports_dir)), name="reports")


class ChatRequest(BaseModel):
    message: str


class SqlRequest(BaseModel):
    query: str
    db_url: str | None = None
    dataset_name: str = "sql_result"


class ApiSourceRequest(BaseModel):
    url: str
    dataset_name: str = "api_data"
    json_path: str | None = None


class SheetRequest(BaseModel):
    sheet_url: str
    dataset_name: str = "google_sheet"
    gid: str = "0"


class ChartRequest(BaseModel):
    dataset_name: str
    chart_type: str = "bar"
    x: str
    y: str | None = None
    title: str = ""
    color: str | None = None
    agg: str = "sum"


class JobRequest(BaseModel):
    name: str
    prompt: str
    schedule_type: str = "cron"
    schedule_expr: str = "0 9 * * *"
    delivery_channel: str = "all"


class ReportRequest(BaseModel):
    title: str
    markdown_body: str
    channel: str = "all"


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_file = settings.static_dir / "index.html"
    if not html_file.exists():
        return HTMLResponse("<h1>Shishui dashboard missing static/index.html</h1>", status_code=500)
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/status")
def status() -> dict[str, Any]:
    return {
        "agent": settings.agent_name,
        "openai_configured": settings.has_openai_key,
        "model": settings.openai_model,
        "datasets": len(registry.list_info()),
        "jobs": len(scheduler.list_jobs()),
        "reports": len(list_reports()),
        "email_configured": bool(settings.smtp_host and settings.report_recipient_email),
        "webhook_configured": bool(settings.report_webhook_url),
    }


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict[str, Any]:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    return agent.run(req.message.strip())


@app.post("/api/chat/reset")
def reset_chat() -> dict[str, str]:
    agent.reset()
    return {"status": "cleared"}


@app.get("/api/datasets")
def get_datasets() -> list[dict[str, Any]]:
    return registry.list_info()


@app.get("/api/datasets/{name}/profile")
def get_profile(name: str) -> dict[str, Any]:
    try:
        return registry.profile_dataset(name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/datasets/{name}")
def delete_dataset(name: str) -> dict[str, Any]:
    return {"deleted": registry.remove(name)}


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")
    suffix = Path(file.filename).suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xls", ".parquet", ".json"}:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix}")
    safe_name = f"{sanitize_filename(Path(file.filename).stem, 'upload')}{suffix}"
    dest = resolve_safe_path(safe_name, settings.data_dir)
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 50 MB limit.")
    dest.write_bytes(content)
    try:
        return registry.load_local_file(safe_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sources/sql")
def connect_sql(req: SqlRequest) -> dict[str, Any]:
    try:
        return registry.load_sql(req.query, db_url=req.db_url, dataset_name=req.dataset_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sources/api")
def connect_api(req: ApiSourceRequest) -> dict[str, Any]:
    try:
        return registry.load_rest_api(req.url, dataset_name=req.dataset_name, json_path=req.json_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sources/sheets")
def connect_sheet(req: SheetRequest) -> dict[str, Any]:
    try:
        return registry.load_google_sheet(req.sheet_url, dataset_name=req.dataset_name, gid=req.gid)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/charts")
def make_chart(req: ChartRequest) -> dict[str, Any]:
    try:
        df = registry.get(req.dataset_name)
        return generate_chart(
            df=df,
            chart_type=req.chart_type,
            x=req.x,
            y=req.y,
            title=req.title,
            color=req.color,
            agg=req.agg,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/jobs")
def get_jobs() -> list[dict[str, Any]]:
    return scheduler.list_jobs()


@app.post("/api/jobs")
def create_job(req: JobRequest) -> dict[str, Any]:
    try:
        return scheduler.add_job(
            name=req.name,
            prompt=req.prompt,
            schedule_type=req.schedule_type,
            schedule_expr=req.schedule_expr,
            delivery_channel=req.delivery_channel,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/jobs/{job_id}")
def remove_job(job_id: str) -> dict[str, Any]:
    return {"deleted": scheduler.delete_job(job_id)}


@app.get("/api/reports")
def get_reports() -> list[dict[str, Any]]:
    return list_reports()


@app.post("/api/reports")
def create_report(req: ReportRequest) -> dict[str, Any]:
    return deliver_report(req.title, req.markdown_body, channel=req.channel)


@app.get("/api/reports/{filename}")
def download_report(filename: str) -> FileResponse:
    path = resolve_safe_path(filename, settings.reports_dir)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report not found.")
    return FileResponse(path)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("shishui.web:app", host=settings.host, port=settings.port, reload=False)
