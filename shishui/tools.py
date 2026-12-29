"""OpenAI function-calling tool schemas and dispatcher for Shishui."""

from __future__ import annotations

import ast
import builtins
import contextlib
import io
import json
from typing import Any

import numpy as np
import pandas as pd

from shishui.charts import generate_chart
from shishui.data_sources import registry
from shishui.reporter import deliver_report, list_reports
from shishui.scheduler import scheduler

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_datasets",
            "description": "List all datasets currently loaded in Shishui's memory.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_local_file",
            "description": "Load a local CSV, Excel (.xlsx/.xls), Parquet, or JSON file from the data/ directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "Filename inside data/ directory"},
                    "dataset_name": {"type": "string", "description": "Optional alias for the dataset"},
                },
                "required": ["filename"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_sql",
            "description": "Run a read-only SQL query against SQLite, PostgreSQL, or MySQL and store results as a dataset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Read-only SQL query (SELECT/WITH/etc.)"},
                    "db_url": {"type": "string", "description": "Optional SQLAlchemy DB URL (defaults to DEFAULT_DB_URL)"},
                    "dataset_name": {"type": "string", "description": "Name to save query results under"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_rest_api",
            "description": "Fetch JSON or CSV data from an external REST API URL and register it as a dataset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "HTTP/HTTPS endpoint URL"},
                    "dataset_name": {"type": "string", "description": "Dataset alias"},
                    "json_path": {"type": "string", "description": "Optional dot-path to list inside JSON response"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_google_sheet",
            "description": "Load a public Google Sheet from its sharing URL as a dataset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sheet_url": {"type": "string", "description": "Google Sheets URL"},
                    "dataset_name": {"type": "string", "description": "Dataset alias"},
                    "gid": {"type": "string", "description": "Optional sheet tab gid (default '0')"},
                },
                "required": ["sheet_url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "profile_dataset",
            "description": "Get schema, missing values, duplicates, numeric summary stats, and sample rows for a dataset.",
            "parameters": {
                "type": "object",
                "properties": {"dataset_name": {"type": "string"}},
                "required": ["dataset_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python_analysis",
            "description": (
                "Execute Python data-analysis code with pandas (`pd`), numpy (`np`), `df` (selected dataset), "
                "and `dfs` (dict of all loaded datasets). Assign final answer to `result` or print() it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Concise pandas/numpy analysis code"},
                    "dataset_name": {"type": "string", "description": "Optional primary dataset name bound to `df`"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_chart",
            "description": "Create an interactive chart (bar, line, scatter, histogram, pie) and save a PNG copy.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dataset_name": {"type": "string"},
                    "chart_type": {"type": "string", "enum": ["bar", "line", "scatter", "histogram", "pie"]},
                    "x": {"type": "string"},
                    "y": {"type": "string"},
                    "title": {"type": "string"},
                    "color": {"type": "string"},
                    "agg": {"type": "string", "enum": ["sum", "mean", "count", "max", "min"]},
                },
                "required": ["dataset_name", "chart_type", "x"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_and_deliver_report",
            "description": "Generate a Markdown + HTML report and autonomously deliver via configured webhook/email.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "markdown_body": {"type": "string"},
                    "channel": {"type": "string", "enum": ["all", "webhook", "email", "local"]},
                },
                "required": ["title", "markdown_body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_autonomous_job",
            "description": "Schedule a recurring autonomous analysis job and report delivery on behalf of the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "prompt": {"type": "string", "description": "Analysis instructions Shishui should run"},
                    "schedule_type": {"type": "string", "enum": ["cron", "interval_minutes", "interval_hours"]},
                    "schedule_expr": {"type": "string", "description": "Cron string (e.g. '0 9 * * *') or integer interval"},
                    "delivery_channel": {"type": "string", "enum": ["all", "webhook", "email", "local"]},
                },
                "required": ["name", "prompt", "schedule_type", "schedule_expr"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_scheduled_jobs",
            "description": "List all scheduled autonomous analysis jobs.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_reports",
            "description": "List previously generated reports saved in reports/.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

_SAFE_BUILTINS = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "float": float, "int": int, "len": len,
    "list": list, "max": max, "min": min, "print": print, "range": range,
    "round": round, "set": set, "sorted": sorted, "str": str, "sum": sum,
    "tuple": tuple, "zip": zip,
}


def execute_tool(name: str, args: dict[str, Any], chart_collector: list[dict[str, Any]] | None = None) -> str:
    """Execute a named Shishui tool and return a JSON string result."""
    try:
        if name == "list_datasets":
            return json.dumps(registry.list_info(), default=str)

        if name == "load_local_file":
            return json.dumps(registry.load_local_file(args["filename"], args.get("dataset_name")), default=str)

        if name == "query_sql":
            return json.dumps(
                registry.load_sql(
                    query=args["query"],
                    db_url=args.get("db_url"),
                    dataset_name=args.get("dataset_name", "sql_result"),
                ),
                default=str,
            )

        if name == "fetch_rest_api":
            return json.dumps(
                registry.load_rest_api(
                    url=args["url"],
                    dataset_name=args.get("dataset_name", "api_data"),
                    json_path=args.get("json_path"),
                ),
                default=str,
            )

        if name == "load_google_sheet":
            return json.dumps(
                registry.load_google_sheet(
                    sheet_url=args["sheet_url"],
                    dataset_name=args.get("dataset_name", "google_sheet"),
                    gid=args.get("gid", "0"),
                ),
                default=str,
            )

        if name == "profile_dataset":
            return json.dumps(registry.profile_dataset(args["dataset_name"]), default=str)

        if name == "run_python_analysis":
            code_str = args["code"]
            _forbidden_nodes = (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.Delete, ast.Lambda, ast.ClassDef, ast.AsyncFunctionDef)
            _forbidden_calls = {"eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "input"}
            parsed = ast.parse(code_str, mode="exec")
            for node in ast.walk(parsed):
                if isinstance(node, _forbidden_nodes):
                    raise ValueError(f"Disallowed construct in analysis snippet: {type(node).__name__}")
                if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
                    raise ValueError(f"Disallowed private/dunder attribute access: {node.attr}")
                if isinstance(node, ast.Name) and node.id.startswith("__"):
                    raise ValueError(f"Disallowed dunder identifier: {node.id}")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _forbidden_calls:
                    raise ValueError(f"Disallowed call in analysis snippet: {node.func.id}")
            dfs = registry.all()
            ds_name = args.get("dataset_name")
            df = registry.get(ds_name) if ds_name else (next(iter(dfs.values())) if dfs else pd.DataFrame())
            stdout_buf = io.StringIO()
            env: dict[str, Any] = {
                "__builtins__": _SAFE_BUILTINS,
                "pd": pd,
                "np": np,
                "df": df.copy(),
                "dfs": {k: v.copy() for k, v in dfs.items()},
                "result": None,
            }
            compiled = builtins.compile(parsed, "<shishui-analysis>", "exec")
            with contextlib.redirect_stdout(stdout_buf):
                builtins.exec(compiled, env, env)  # nosec B102 - AST-validated above
            out = stdout_buf.getvalue().strip()
            res = env.get("result")
            if isinstance(res, pd.DataFrame):
                res_repr: Any = res.head(30).to_dict(orient="records")
            elif isinstance(res, pd.Series):
                res_repr = res.head(30).to_dict()
            else:
                res_repr = res
            return json.dumps({"stdout": out[:4000], "result": res_repr}, default=str)

        if name == "create_chart":
            df = registry.get(args["dataset_name"])
            chart = generate_chart(
                df=df,
                chart_type=args["chart_type"],
                x=args["x"],
                y=args.get("y"),
                title=args.get("title", ""),
                color=args.get("color"),
                agg=args.get("agg", "sum"),
            )
            if chart_collector is not None:
                chart_collector.append(chart)
            return json.dumps(
                {"status": "created", "title": chart["title"], "png_file": chart["png_file"]},
                default=str,
            )

        if name == "save_and_deliver_report":
            return json.dumps(
                deliver_report(
                    title=args["title"],
                    markdown_body=args["markdown_body"],
                    channel=args.get("channel", "all"),
                ),
                default=str,
            )

        if name == "schedule_autonomous_job":
            job = scheduler.add_job(
                name=args["name"],
                prompt=args["prompt"],
                schedule_type=args["schedule_type"],
                schedule_expr=args["schedule_expr"],
                delivery_channel=args.get("delivery_channel", "all"),
            )
            return json.dumps({"status": "scheduled", "job": job}, default=str)

        if name == "list_scheduled_jobs":
            return json.dumps(scheduler.list_jobs(), default=str)

        if name == "list_reports":
            return json.dumps(list_reports(), default=str)

        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"})
