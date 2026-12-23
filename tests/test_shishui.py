"""Unit tests for Shishui core modules (no OpenAI API key required)."""

from __future__ import annotations

import pandas as pd
import pytest

from shishui.charts import generate_chart
from shishui.config import settings
from shishui.data_sources import DataRegistry
from shishui.reporter import save_report
from shishui.safety import resolve_safe_path, validate_outbound_url, validate_read_only_sql
from shishui.scheduler import ShishuiScheduler
from shishui.tools import execute_tool


def test_path_traversal_blocked() -> None:
    with pytest.raises(ValueError):
        resolve_safe_path("../../secret.txt", settings.data_dir)


def test_sql_guard_allows_select_and_blocks_mutations() -> None:
    assert validate_read_only_sql("SELECT * FROM sales;") == "SELECT * FROM sales"
    with pytest.raises(ValueError):
        validate_read_only_sql("DROP TABLE sales")
    with pytest.raises(ValueError):
        validate_read_only_sql("SELECT 1; DELETE FROM sales")


def test_ssrf_guard_blocks_loopback() -> None:
    with pytest.raises(ValueError):
        validate_outbound_url("http://127.0.0.1:8000/api/status", allow_private=False)
    with pytest.raises(ValueError):
        validate_outbound_url("file:///etc/passwd", allow_private=False)


def test_registry_loads_and_profiles_sample() -> None:
    reg = DataRegistry()
    info = reg.load_local_file("sample_sales.csv")
    assert info["dataset"] == "sample_sales"
    assert info["rows"] == 12
    profile = reg.profile_dataset("sample_sales")
    assert "revenue" in profile["numeric_summary"]
    assert profile["duplicate_rows"] == 0


def test_chart_and_report_generation(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "reports_dir", tmp_path)
    df = pd.DataFrame({"region": ["North", "South"], "revenue": [100, 250]})
    chart = generate_chart(df, "bar", x="region", y="revenue", title="Test Rev")
    assert (tmp_path / chart["png_file"]).exists()
    assert "data" in chart["plotly_json"]

    saved = save_report("Test Report", "## Summary\nAll metrics look healthy.")
    assert (tmp_path / saved["markdown_file"]).exists()
    assert (tmp_path / saved["html_file"]).exists()


def test_scheduler_crud(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "jobs_db_path", tmp_path / "jobs.db")
    sched = ShishuiScheduler()
    job = sched.add_job("Daily Brief", "Summarize sales", "cron", "0 9 * * *", "local")
    jobs = sched.list_jobs()
    assert len(jobs) == 1
    assert jobs[0]["name"] == "Daily Brief"
    assert sched.delete_job(job["id"]) is True
    assert sched.list_jobs() == []


def test_tool_run_python_analysis() -> None:
    import json
    raw = execute_tool("run_python_analysis", {
        "dataset_name": "sample_sales",
        "code": "result = float(df['revenue'].sum())",
    })
    parsed = json.loads(raw)
    assert parsed["result"] == 24440.0


def test_chart_count_fallback_and_validation(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "reports_dir", tmp_path)
    df = pd.DataFrame({"region": ["North", "North", "South"], "revenue": [100, 150, 200]})
    bar = generate_chart(df, "bar", x="region")
    pie = generate_chart(df, "pie", x="region")
    assert (tmp_path / bar["png_file"]).exists()
    assert (tmp_path / pie["png_file"]).exists()
    with pytest.raises(ValueError):
        generate_chart(df, "scatter", x="region")


def test_api_smoke_endpoints() -> None:
    from fastapi.testclient import TestClient
    from shishui.web import app

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/datasets").status_code == 200
        assert client.get("/api/datasets/sample_sales/profile").status_code == 200
        assert client.get("/api/datasets/nope/profile").status_code == 404
        assert client.post("/api/chat", json={"message": "hello"}).status_code == 200

