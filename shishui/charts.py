"""Chart generator producing both interactive Plotly JSON and static PNGs."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import plotly.express as px

from shishui.config import settings
from shishui.safety import sanitize_filename


def generate_chart(
    df: pd.DataFrame,
    chart_type: str,
    x: str,
    y: str | None = None,
    title: str = "",
    color: str | None = None,
    agg: str = "sum",
) -> dict[str, Any]:
    """Generate a Plotly chart spec JSON and a matching static PNG inside reports/."""
    chart_type = chart_type.lower().strip()
    if x not in df.columns:
        raise ValueError(f"Column '{x}' not found. Available: {list(df.columns)}")
    if y and y not in df.columns:
        raise ValueError(f"Column '{y}' not found. Available: {list(df.columns)}")
    if color and color not in df.columns:
        raise ValueError(f"Column '{color}' not found. Available: {list(df.columns)}")

    plot_df = df.copy()
    if chart_type in {"bar", "pie"} and not y:
        plot_df = plot_df[x].astype(str).value_counts().reset_index()
        plot_df.columns = [x, "count"]
        y = "count"
    elif chart_type in {"bar", "line", "pie"} and y and pd.api.types.is_numeric_dtype(plot_df[y]):
        group_cols = [x] + ([color] if color else [])
        agg_fn = agg if agg in {"sum", "mean", "count", "max", "min"} else "sum"
        plot_df = plot_df.groupby(group_cols, as_index=False)[y].agg(agg_fn)
    elif chart_type in {"line", "scatter"} and not y:
        raise ValueError(f"Column 'y' is required for '{chart_type}' charts.")

    label = title or f"{chart_type.title()} Chart: {y or x} by {x}"

    if chart_type == "bar":
        fig = px.bar(plot_df, x=x, y=y, color=color, title=label, template="plotly_dark")
    elif chart_type == "line":
        fig = px.line(plot_df, x=x, y=y, color=color, title=label, template="plotly_dark", markers=True)
    elif chart_type == "scatter":
        fig = px.scatter(plot_df, x=x, y=y, color=color, title=label, template="plotly_dark")
    elif chart_type == "histogram":
        fig = px.histogram(plot_df, x=x, color=color, title=label, template="plotly_dark")
    elif chart_type == "pie":
        fig = px.pie(plot_df, names=x, values=y, title=label, template="plotly_dark")
    else:
        raise ValueError("chart_type must be one of: bar, line, scatter, histogram, pie")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = sanitize_filename(label, fallback="chart")
    png_path = settings.reports_dir / f"{stem}_{ts}.png"

    # Also save a crisp static PNG via matplotlib (zero browser dependency)
    mfig, ax = plt.subplots(figsize=(9, 4.8))
    if chart_type == "bar" and y:
        ax.bar(plot_df[x].astype(str), plot_df[y], color="#6366f1")
        ax.set_ylabel(y)
        plt.xticks(rotation=30, ha="right")
    elif chart_type == "line" and y:
        ax.plot(plot_df[x].astype(str), plot_df[y], marker="o", color="#22d3ee")
        ax.set_ylabel(y)
        plt.xticks(rotation=30, ha="right")
    elif chart_type == "scatter" and y:
        ax.scatter(plot_df[x], plot_df[y], color="#a855f7", alpha=0.8)
        ax.set_ylabel(y)
    elif chart_type == "histogram":
        ax.hist(plot_df[x].dropna(), bins=20, color="#10b981", edgecolor="white")
    elif chart_type == "pie" and y:
        ax.pie(plot_df[y], labels=plot_df[x].astype(str), autopct="%1.1f%%")
    ax.set_title(label)
    ax.set_xlabel(x if chart_type != "pie" else "")
    mfig.tight_layout()
    mfig.savefig(png_path, dpi=130)
    plt.close(mfig)

    return {
        "title": label,
        "chart_type": chart_type,
        "png_file": png_path.name,
        "png_path": str(png_path),
        "plotly_json": json.loads(fig.to_json()),
    }
