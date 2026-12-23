"""Core autonomous agent loop for Shishui powered by OpenAI tool calling."""

from __future__ import annotations

import json
from typing import Any

from openai import OpenAI

from shishui.config import settings
from shishui.tools import TOOL_SCHEMAS, execute_tool

SYSTEM_PROMPT = """You are Shishui, an autonomous agentic AI data analyst working on behalf of your user.

Your job:
- Load, inspect, profile, and analyze data from local files (CSV, Excel, Parquet, JSON), SQL databases (SQLite, PostgreSQL, MySQL), Google Sheets, and REST APIs.
- Use `profile_dataset` and `run_python_analysis` to verify numbers directly — never guess or fabricate statistics.
- Produce clear, actionable insights with key metrics, anomalies, and concise recommendations.
- Create charts with `create_chart` whenever visuals strengthen the answer.
- When asked to run recurring tasks or send reports, use `schedule_autonomous_job` and `save_and_deliver_report`.

Style: sharp, concise, structured with headings/bullets, and always transparent about which dataset/columns you analyzed."""


class ShishuiAgent:
    """Stateful conversational & autonomous data-analysis agent."""

    def __init__(self, max_steps: int = 8) -> None:
        self.max_steps = max_steps
        self.history: list[dict[str, Any]] = []
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI:
        if not settings.has_openai_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not configured. Copy .env.example to .env and set your OpenAI API key."
            )
        if self._client is None:
            self._client = OpenAI(api_key=settings.openai_api_key)
        return self._client

    def reset(self) -> None:
        self.history.clear()

    def run(self, user_message: str, remember: bool = True) -> dict[str, Any]:
        """Run Shishui on a user request and return reply text + generated charts."""
        if not settings.has_openai_key:
            return {
                "reply": (
                    "**Shishui is running in offline mode** because `OPENAI_API_KEY` is not set yet.\n\n"
                    "You can still upload files, explore datasets, generate charts, run SQL queries, "
                    "and schedule jobs in the dashboard. To enable autonomous AI chat:\n"
                    "1. Copy `.env.example` to `.env`\n"
                    "2. Add your `OPENAI_API_KEY`\n"
                    "3. Restart Shishui"
                ),
                "charts": [],
                "tool_calls": [],
            }

        client = self._get_client()
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if remember:
            messages.extend(self.history[-16:])
        messages.append({"role": "user", "content": user_message})

        charts: list[dict[str, Any]] = []
        used_tools: list[str] = []
        final_text = ""

        for _ in range(self.max_steps):
            try:
                response = client.chat.completions.create(
                    model=settings.openai_model,
                    messages=messages,  # type: ignore[arg-type]
                    tools=TOOL_SCHEMAS,  # type: ignore[arg-type]
                    tool_choice="auto",
                )
            except Exception as exc:
                return {
                    "reply": (
                        f"**Shishui encountered an OpenAI API error:** `{type(exc).__name__}: {exc}`\n\n"
                        "Check that your `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env` are valid and have available quota."
                    ),
                    "charts": charts,
                    "tool_calls": used_tools,
                }
            msg = response.choices[0].message

            if msg.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for tc in msg.tool_calls
                        ],
                    }
                )
                for tc in msg.tool_calls:
                    used_tools.append(tc.function.name)
                    try:
                        parsed_args = json.loads(tc.function.arguments or "{}")
                    except json.JSONDecodeError:
                        parsed_args = {}
                    tool_output = execute_tool(tc.function.name, parsed_args, chart_collector=charts)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": tool_output,
                        }
                    )
            else:
                final_text = msg.content or ""
                break
        else:
            final_text = (
                "Shishui reached the maximum autonomous step limit before finishing. "
                "Try breaking the request into a smaller question."
            )

        if remember:
            self.history.append({"role": "user", "content": user_message})
            self.history.append({"role": "assistant", "content": final_text})

        return {"reply": final_text, "charts": charts, "tool_calls": used_tools}

    def run_background(self, prompt: str) -> str:
        """Stateless runner used by the autonomous scheduler."""
        return self.run(prompt, remember=False)["reply"]


agent = ShishuiAgent()
