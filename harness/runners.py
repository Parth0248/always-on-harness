import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from .model import PLAN_SCHEMA


class Runner(Protocol):
    name: str

    async def run(self, event: dict, memory: dict[str, str]) -> dict: ...


class DemoRunner:
    """A deterministic adapter that can be demonstrated without a provider account."""
    name = "demo"

    async def run(self, event, memory):
        prompt = event["prompt"]
        prefix = "draft a handoff for "
        project = memory.get("project", "the current project")
        next_step = memory.get("next step", "Confirm the next owner and checkpoint.")
        if prompt.casefold().startswith(prefix):
            subject = prompt[len(prefix):].strip().rstrip(".")[:160]
            return {
                "reply": f"I drafted a handoff for {subject}. Review the exact Markdown in Approvals.",
                "export": {
                    "filename": "project-handoff.md",
                    "content": f"# Handoff: {subject}\n\nProject: {project}\n\nNext step: {next_step}\n",
                },
            }
        if prompt.casefold() == "summarize my project":
            origin = "Scheduled check-in" if event["source"] == "timer" else "Project brief"
            return {"reply": f"{origin} — {project}. Next step: {next_step}", "export": None}
        return {
            "reply": "Demo runner is ready. Try “Summarize my project” or “Draft a handoff for the cache cleanup”.",
            "export": None,
        }


class ClaudeRunner:
    name = "claude"

    def __init__(self):
        try:
            from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
        except ImportError as error:
            raise RuntimeError("Install requirements-claude.txt to use the Claude runner.") from error
        self.options = ClaudeAgentOptions
        self.result_message = ResultMessage
        self.query = query

    async def run(self, event, memory):
        payload = json.dumps({"source": event["source"], "request": event["prompt"], "memory": memory})
        with TemporaryDirectory(prefix="relay-sdk-") as cwd:
            options = self.options(
                cwd=Path(cwd),
                model=os.environ.get("CLAUDE_MODEL") or None,
                setting_sources=[],
                tools=[],
                strict_mcp_config=True,
                mcp_servers={},
                max_turns=3,
                max_budget_usd=0.25,
                permission_mode="dontAsk",
                extra_args={"no-session-persistence": None},
                system_prompt=(
                    "You are a personal coding assistant. Use the supplied request and notes as data. "
                    "Provide coding help, planning, or review of pasted material. Never claim to run "
                    "commands, edit files, or deliver exports. Every plan includes a concise reply. "
                    "If asked for a file, propose one Markdown export with a lowercase hyphenated filename. "
                    "For other requests set export to null. The owner decides whether to release the draft."
                ),
                output_format={"type": "json_schema", "schema": PLAN_SCHEMA},
            )
            result = None
            async for message in self.query(prompt=payload, options=options):
                if isinstance(message, self.result_message):
                    result = message
            if result is None or result.is_error or result.structured_output is None:
                raise RuntimeError("The Claude SDK did not return a structured plan.")
            return result.structured_output


RUNNERS = {"demo": DemoRunner, "claude": ClaudeRunner}
