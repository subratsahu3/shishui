"""Autonomous background job scheduler persisted in SQLite."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from typing import Any, Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from shishui.config import settings
from shishui.reporter import deliver_report


class ShishuiScheduler:
    """Schedules autonomous recurring data-analysis jobs and report deliveries."""

    def __init__(self, runner: Callable[[str], str] | None = None) -> None:
        self._runner = runner
        self._scheduler = BackgroundScheduler()
        self._db_path = settings.jobs_db_path
        self._init_db()

    def set_runner(self, runner: Callable[[str], str]) -> None:
        self._runner = runner

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    schedule_type TEXT NOT NULL,
                    schedule_expr TEXT NOT NULL,
                    delivery_channel TEXT NOT NULL DEFAULT 'all',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run TEXT,
                    last_status TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def start(self) -> None:
        if not self._scheduler.running:
            self._scheduler.start()
            self._reload_jobs()

    def stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    def _reload_jobs(self) -> None:
        for job in self.list_jobs():
            if job["enabled"]:
                self._register_apscheduler(job)

    def _build_trigger(self, schedule_type: str, schedule_expr: str):
        if schedule_type == "interval_minutes":
            minutes = max(1, int(schedule_expr))
            return IntervalTrigger(minutes=minutes)
        if schedule_type == "interval_hours":
            hours = max(1, int(schedule_expr))
            return IntervalTrigger(hours=hours)
        if schedule_type == "cron":
            return CronTrigger.from_crontab(schedule_expr)
        raise ValueError("schedule_type must be 'interval_minutes', 'interval_hours', or 'cron'.")

    def _execute_job(self, job_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            if not self._runner:
                raise RuntimeError("No agent runner attached to scheduler.")
            output = self._runner(row["prompt"])
            deliver_report(
                title=f"Scheduled Report: {row['name']}",
                markdown_body=output,
                channel=row["delivery_channel"],
            )
            status = "success"
        except Exception as exc:
            status = f"error: {exc}"
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET last_run = ?, last_status = ? WHERE id = ?",
                (now, status, job_id),
            )
            conn.commit()

    def _register_apscheduler(self, job: dict[str, Any]) -> None:
        trigger = self._build_trigger(job["schedule_type"], job["schedule_expr"])
        self._scheduler.add_job(
            self._execute_job,
            trigger=trigger,
            id=job["id"],
            args=[job["id"]],
            replace_existing=True,
        )

    def add_job(
        self,
        name: str,
        prompt: str,
        schedule_type: str = "cron",
        schedule_expr: str = "0 9 * * *",
        delivery_channel: str = "all",
    ) -> dict[str, Any]:
        # Validate trigger before persisting
        self._build_trigger(schedule_type, schedule_expr)
        job_id = str(uuid.uuid4())[:8]
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        job = {
            "id": job_id,
            "name": name.strip(),
            "prompt": prompt.strip(),
            "schedule_type": schedule_type,
            "schedule_expr": schedule_expr.strip(),
            "delivery_channel": delivery_channel,
            "enabled": 1,
            "last_run": None,
            "last_status": "scheduled",
            "created_at": created_at,
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, name, prompt, schedule_type, schedule_expr, delivery_channel, enabled, created_at, last_status)
                VALUES (:id, :name, :prompt, :schedule_type, :schedule_expr, :delivery_channel, :enabled, :created_at, :last_status)
                """,
                job,
            )
            conn.commit()
        if self._scheduler.running:
            self._register_apscheduler(job)
        return job

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def delete_job(self, job_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()
        if self._scheduler.running and self._scheduler.get_job(job_id):
            self._scheduler.remove_job(job_id)
        return cur.rowcount > 0


scheduler = ShishuiScheduler()
