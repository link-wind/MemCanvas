"""Gemini CLI headless plan mode. Enable with MEMCANVAS_GEMINI_BIN."""

from ..driver import AgentDriver, DriverCapabilities
from ..events import NormalizedStreamEvent, _error, _object, _text


class GeminiAdapter(AgentDriver):
    id = "gemini"
    name = "Gemini CLI"
    description = "Read-only headless analysis with Gemini CLI."
    supports_model_override = True
    capabilities = DriverCapabilities(native_resume=True)

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        argv = [*base, "--output-format", "stream-json", "--approval-mode", "plan"]
        if model:
            argv.extend(["--model", model])
        if resume:
            argv.extend(["--resume", resume])
        return argv, prompt

    def _parse_frame(self, frame):
        match frame.get("type"):
            case "message" if frame.get("role") != "assistant":
                return []
            case "tool_use" | "tool_result" as event:
                return [
                    NormalizedStreamEvent(
                        kind="tool_called" if event == "tool_use" else "tool_completed",
                        call_id=_text(frame.get("tool_id")),
                        tool_name=_text(frame.get("tool_name")),
                        args=_object(frame.get("parameters")),
                        output=_text(frame.get("output")),
                        ok=frame.get("status") != "error",
                    )
                ]
            case "result" if frame.get("status") == "error":
                return [_error(frame.get("error") or "Gemini CLI failed", final=True)]
        return super()._parse_frame(frame)
