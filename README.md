# Shishui — Autonomous Agentic AI Data Analyst

Shishui is an autonomous data-analysis agent powered by the **OpenAI API** that works on your behalf across local files, SQL databases, Google Sheets, and REST APIs — available as both a **Web Dashboard** and a **CLI**.

## Features
- **Multi-Source Data Ingestion:** CSV, Excel (`.xlsx`/`.xls`), Parquet, JSON, SQL (SQLite, PostgreSQL, MySQL), public Google Sheets, and REST APIs.
- **Autonomous Analysis Agent:** OpenAI tool-calling loop that profiles datasets, runs pandas/numpy analysis, and generates verified insights.
- **Interactive Charts & Exports:** Live Plotly charts in the web UI plus automatic PNG exports saved to `reports/`.
- **Autonomous Scheduling & Report Delivery:** Persistent APScheduler jobs (SQLite-backed) that run analysis prompts on cron/interval schedules and deliver Markdown/HTML reports via local archive, Webhook (Slack/Discord), or SMTP email.
- **Dual Interface:** Sleek dark-mode Web Dashboard (`--web`) and Rich CLI assistant.

## Quick Setup
```powershell
cd D:\Subrat\shishui
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```
Edit `.env` and set your `OPENAI_API_KEY` (and optional `DEFAULT_DB_URL`, `REPORT_WEBHOOK_URL`, or SMTP settings).

## Running Shishui

### Web Dashboard (Chat + Data Sources + Live Charts + Jobs + Reports)
```powershell
python -m shishui.cli --web
```
Open `http://127.0.0.1:8000` in your browser.

### Interactive CLI
```powershell
python -m shishui.cli
```

### One-Shot Autonomous Query
```powershell
python -m shishui.cli --ask "Profile sample_sales and summarize top revenue regions"
```

### Run Tests
```powershell
pytest -q
```

## Security Defaults
- Read-only SQL enforcement (blocks INSERT/UPDATE/DELETE/DROP/ALTER/multi-statements).
- Path containment inside `data/` and `reports/` (blocks path traversal).
- SSRF protection on REST API fetches (blocks private/loopback IPs unless `ALLOW_PRIVATE_URLS=true`).
