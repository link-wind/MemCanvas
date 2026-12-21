from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError

from ..driver import AgentDriver, DriverCapabilities, PermissionMode
from ..events import NormalizedStreamEvent, _object, _session, _text


class AntigravityAdapter(AgentDriver):
    capabilities = DriverCapabilities(
        native_resume=True, writable_modes=("ask", "auto"), transports=("stream-json", "acp")
    )
    id = "agy"
    name = "Antigravity CLI"
    description = "Antigravity headless mode with streaming JSON input and output."
    supports_model_override = True
    supports_dangerous_auto = True
    acp_permissions = ("ask", "auto")
    permission_notes = "ACP uses the CLI's configured model and sandbox."

    def build_acp_command(
        self,
        workdir: Path,
        *,
        permission_mode: PermissionMode = "ask",
        allow_dangerous_auto: bool = False,
    ) -> list[str]:
        self.validate_options("acp", permission_mode, None)
        executable = self.executable()
        if not executable:
            raise InvalidReferenceError(f"{self.name} CLI is unavailable.")
        argv = [*executable, "acp", "--stdio"]
        if permission_mode != "auto":
            argv.append("--sandbox")
        elif allow_dangerous_auto:
            argv.append("--dangerously-skip-permissions")
        return argv

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        # Text print mode takes its prompt on argv. JSON input supports long packets over stdin.
        permission = {"read-only": "plan", "ask": "accept-edits", "auto": "auto"}[mode]
        argv = [
            *base,
            "--print=",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--mode",
            permission,
        ]
        if mode != "auto":
            argv.append("--sandbox")
        if dangerous:
            argv.append("--dangerously-skip-permissions")
        if model:
            argv.extend(["--model", model])
        if resume:
            argv.extend(["--conversation", resume])
        payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False)
        return argv, payload + "\n"

    def _parse_frame(self, frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
        if frame.get("event") != "step_update":
            return super()._parse_frame(frame)
        step = _object(frame.get("step_update"))
        events = _session(step.get("conversation_id"))
        if step.get("text_delta") and step.get("step_type") != "user_input":
            kind = "reasoning" if step.get("step_type") in {"thought", "reasoning"} else "delta"
            events.append(NormalizedStreamEvent(kind=kind, text=_text(step["text_delta"])))
        if step.get("step_type") == "tool":
            info = _object(step.get("tool_info"))
            events.append(
                NormalizedStreamEvent(
                    kind="tool_completed" if step.get("state") == "DONE" else "tool_called",
                    tool_name=_text(step.get("tool_name") or info.get("name")),
                    call_id=str(step.get("step_index", "")),
                    args=_object(info.get("parameters")),
                    output=_text(info.get("error") or info.get("output")),
                    ok=not info.get("error"),
                )
            )
        return events
