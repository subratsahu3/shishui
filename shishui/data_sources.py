"""Unified data source loaders and in-memory dataset registry for Shishui."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from sqlalchemy import create_engine, inspect, text

from shishui.config import settings
from shishui.safety import resolve_safe_path, sanitize_filename, validate_outbound_url, validate_read_only_sql


class DataRegistry:
    """Manages loaded datasets in memory so Shishui can analyze across sources."""

    def __init__(self) -> None:
        self._datasets: dict[str, pd.DataFrame] = {}
        self._sources: dict[str, str] = {}

    def register(self, name: str, df: pd.DataFrame, source: str) -> str:
        key = sanitize_filename(name, fallback="dataset")
        self._datasets[key] = df
        self._sources[key] = source
        return key

    def get(self, name: str) -> pd.DataFrame:
        if name not in self._datasets:
            available = ", ".join(sorted(self._datasets)) or "(none)"
            raise KeyError(f"Dataset '{name}' not found. Available: {available}")
        return self._datasets[name]

    def all(self) -> dict[str, pd.DataFrame]:
        return dict(self._datasets)

    def list_info(self) -> list[dict[str, Any]]:
        result = []
        for name, df in self._datasets.items():
            result.append(
                {
                    "name": name,
                    "source": self._sources.get(name, "unknown"),
                    "rows": int(df.shape[0]),
                    "columns": int(df.shape[1]),
                    "column_names": list(df.columns),
                }
            )
        return result

    def remove(self, name: str) -> bool:
        existed = name in self._datasets
        self._datasets.pop(name, None)
        self._sources.pop(name, None)
        return existed

    def load_local_file(self, filename: str, dataset_name: str | None = None) -> dict[str, Any]:
        """Load a CSV, Excel, Parquet, or JSON file from settings.data_dir."""
        path = resolve_safe_path(filename, settings.data_dir)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path.name}")

        suffix = path.suffix.lower()
        if suffix == ".csv":
            df = pd.read_csv(path)
        elif suffix in {".xlsx", ".xls"}:
            df = pd.read_excel(path)
        elif suffix == ".parquet":
            df = pd.read_parquet(path)
        elif suffix == ".json":
            df = pd.read_json(path)
        else:
            raise ValueError(f"Unsupported file type '{suffix}'. Use CSV, XLSX, XLS, Parquet, or JSON.")

        key = self.register(dataset_name or path.stem, df, f"file:{path.name}")
        return {"dataset": key, "rows": int(df.shape[0]), "columns": list(df.columns)}

    def auto_load_data_dir(self) -> list[str]:
        """Load supported files already present in data/ on startup."""
        loaded: list[str] = []
        for ext in ("*.csv", "*.xlsx", "*.parquet"):
            for path in sorted(settings.data_dir.glob(ext)):
                try:
                    info = self.load_local_file(path.name)
                    loaded.append(info["dataset"])
                except Exception:
                    continue
        return loaded

    def load_sql(
        self,
        query: str,
        db_url: str | None = None,
        dataset_name: str = "sql_result",
        max_rows: int = 10_000,
    ) -> dict[str, Any]:
        """Execute a read-only SQL query and store the result as a dataset."""
        url = (db_url or settings.default_db_url).strip()
        if not url:
            raise ValueError("No database URL provided. Pass db_url or set DEFAULT_DB_URL in .env.")
        safe_sql = validate_read_only_sql(query)
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                df = pd.read_sql_query(text(safe_sql), conn)
                if len(df) > max_rows:
                    df = df.head(max_rows)
        finally:
            engine.dispose()

        key = self.register(dataset_name, df, f"sql:{url.split('@')[-1]}")
        return {
            "dataset": key,
            "rows": int(df.shape[0]),
            "columns": list(df.columns),
            "preview": df.head(5).to_dict(orient="records"),
        }

    def list_sql_tables(self, db_url: str | None = None) -> list[str]:
        url = (db_url or settings.default_db_url).strip()
        if not url:
            raise ValueError("No database URL provided.")
        engine = create_engine(url)
        try:
            return inspect(engine).get_table_names()
        finally:
            engine.dispose()

    def load_rest_api(
        self,
        url: str,
        dataset_name: str = "api_data",
        json_path: str | None = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        """Fetch JSON or CSV data from an external REST API URL (with SSRF protection)."""
        safe_url = validate_outbound_url(url, allow_private=settings.allow_private_urls)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            resp = client.get(safe_url)
            resp.raise_for_status()

        content_type = resp.headers.get("content-type", "").lower()
        if "csv" in content_type or safe_url.lower().endswith(".csv"):
            df = pd.read_csv(io.StringIO(resp.text))
        else:
            payload: Any = resp.json()
            if json_path:
                for key_part in json_path.split("."):
                    payload = payload[key_part]
            if isinstance(payload, list):
                df = pd.json_normalize(payload)
            elif isinstance(payload, dict):
                df = pd.json_normalize([payload])
            else:
                raise ValueError("API response did not contain tabular JSON object or list.")

        key = self.register(dataset_name, df, f"api:{safe_url}")
        return {"dataset": key, "rows": int(df.shape[0]), "columns": list(df.columns)}

    def load_google_sheet(
        self,
        sheet_url: str,
        dataset_name: str = "google_sheet",
        gid: str = "0",
    ) -> dict[str, Any]:
        """Load a public Google Sheet via its CSV export URL."""
        match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", sheet_url)
        if not match:
            raise ValueError("Invalid Google Sheets URL. Expected .../spreadsheets/d/<SHEET_ID>/...")
        sheet_id = match.group(1)
        export_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
        return self.load_rest_api(export_url, dataset_name=dataset_name)

    def profile_dataset(self, name: str) -> dict[str, Any]:
        """Return a structured statistical profile of a loaded dataset."""
        df = self.get(name)
        missing = {col: int(cnt) for col, cnt in df.isna().sum().items() if cnt > 0}
        numeric_df = df.select_dtypes(include="number")
        numeric_summary: dict[str, dict[str, float]] = {}
        if not numeric_df.empty:
            desc = numeric_df.describe().round(4)
            numeric_summary = {
                col: {stat: float(val) for stat, val in desc[col].items() if pd.notna(val)}
                for col in desc.columns
            }
        return {
            "dataset": name,
            "rows": int(df.shape[0]),
            "columns": int(df.shape[1]),
            "dtypes": {col: str(dtype) for col, dtype in df.dtypes.items()},
            "missing_values": missing,
            "duplicate_rows": int(df.duplicated().sum()),
            "numeric_summary": numeric_summary,
            "sample_rows": df.head(5).fillna("").to_dict(orient="records"),
        }


registry = DataRegistry()
registry.auto_load_data_dir()
