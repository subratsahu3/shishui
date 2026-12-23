"""Command-line interface for Shishui."""

from __future__ import annotations

import argparse
import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from shishui.agent import agent
from shishui.config import settings
from shishui.data_sources import registry
from shishui.reporter import list_reports
from shishui.scheduler import scheduler

console = Console()


def show_datasets() -> None:
    items = registry.list_info()
    table = Table(title="Loaded Datasets")
    table.add_column("Name", style="cyan")
    table.add_column("Rows", justify="right")
    table.add_column("Cols", justify="right")
    table.add_column("Source", style="dim")
    for item in items:
        table.add_row(item["name"], str(item["rows"]), str(item["columns"]), item["source"])
    if not items:
        console.print("[yellow]No datasets loaded yet. Put CSV/Excel/Parquet files in data/ or use /load <file>.[/yellow]")
    else:
        console.print(table)


def show_jobs() -> None:
    jobs = scheduler.list_jobs()
    table = Table(title="Scheduled Autonomous Jobs")
    table.add_column("ID", style="cyan")
    table.add_column("Name")
    table.add_column("Schedule")
    table.add_column("Channel")
    table.add_column("Last Status")
    for j in jobs:
        table.add_row(
            j["id"], j["name"], f"{j['schedule_type']}: {j['schedule_expr']}",
            j["delivery_channel"], j.get("last_status") or "-",
        )
    if not jobs:
        console.print("[yellow]No scheduled jobs yet.[/yellow]")
    else:
        console.print(table)


def show_reports() -> None:
    reports = list_reports()
    table = Table(title="Saved Reports")
    table.add_column("File", style="cyan")
    table.add_column("Created")
    table.add_column("Size", justify="right")
    for r in reports:
        table.add_row(r["filename"], r["created_at"], f"{r['size_bytes']} B")
    if not reports:
        console.print("[yellow]No reports generated yet.[/yellow]")
    else:
        console.print(table)


def interactive_loop() -> None:
    scheduler.set_runner(agent.run_background)
    scheduler.start()
    status_tag = "[green]OpenAI Ready[/green]" if settings.has_openai_key else "[yellow]Offline Mode (set OPENAI_API_KEY)[/yellow]"
    console.print(
        Panel.fit(
            f"[bold indigo1]Shishui[/bold indigo1] — Autonomous Data Analysis Agent ({status_tag})\n"
            "Commands: [cyan]/datasets[/cyan]  [cyan]/load <file>[/cyan]  [cyan]/profile <name>[/cyan]  "
            "[cyan]/jobs[/cyan]  [cyan]/reports[/cyan]  [cyan]/reset[/cyan]  [cyan]/exit[/cyan]",
            border_style="indigo1",
        )
    )
    try:
        while True:
            try:
                user_input = console.input("\n[bold cyan]You >[/bold cyan] ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_input:
                continue
            if user_input.lower() in {"/exit", "/quit", "exit", "quit"}:
                break
            if user_input == "/datasets":
                show_datasets()
                continue
            if user_input == "/jobs":
                show_jobs()
                continue
            if user_input == "/reports":
                show_reports()
                continue
            if user_input == "/reset":
                agent.reset()
                console.print("[green]Conversation memory cleared.[/green]")
                continue
            if user_input.startswith("/load "):
                fname = user_input[6:].strip()
                try:
                    info = registry.load_local_file(fname)
                    console.print(f"[green]Loaded '{info['dataset']}' ({info['rows']} rows, {len(info['columns'])} cols).[/green]")
                except Exception as exc:
                    console.print(f"[red]Error:[/red] {exc}")
                continue
            if user_input.startswith("/profile "):
                ds = user_input[9:].strip()
                try:
                    console.print_json(data=registry.profile_dataset(ds))
                except Exception as exc:
                    console.print(f"[red]Error:[/red] {exc}")
                continue

            with console.status("[indigo1]Shishui is thinking...[/indigo1]"):
                res = agent.run(user_input)
            console.print()
            console.print(Panel(Markdown(res["reply"]), title="Shishui", border_style="cyan"))
            if res["charts"]:
                files = ", ".join(c["png_file"] for c in res["charts"])
                console.print(f"[dim]Charts saved to reports/: {files}[/dim]")
    finally:
        scheduler.stop()
        console.print("[dim]Shishui stopped.[/dim]")


def main() -> None:
    parser = argparse.ArgumentParser(description="Shishui — Autonomous Agentic AI Data Analyst")
    parser.add_argument("--ask", type=str, help="Run a single analysis prompt and exit")
    parser.add_argument("--web", action="store_true", help="Launch the Shishui web dashboard")
    parser.add_argument("--datasets", action="store_true", help="List loaded datasets and exit")
    args = parser.parse_args()

    if args.web:
        import uvicorn
        uvicorn.run("shishui.web:app", host=settings.host, port=settings.port, reload=False)
        return
    if args.datasets:
        show_datasets()
        return
    if args.ask:
        res = agent.run(args.ask, remember=False)
        console.print(Markdown(res["reply"]))
        sys.exit(0)
    interactive_loop()


if __name__ == "__main__":
    main()
