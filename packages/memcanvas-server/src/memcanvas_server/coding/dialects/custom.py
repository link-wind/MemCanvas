from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path

from memcanvas.domain.errors import InvalidReferenceError

from ..driver import AgentDriver, DriverCapabilities


class CustomAdapter(AgentDriver):
    capabilities = DriverCapabilities(read_only=False, writable_modes=("auto",))
    id = "custom"
    name = "Custom CLI"
    description = "Locally configured command receiving the task packet on stdin."
    permission_notes = "The configured command controls its own permissions."

    def executable(self) -> list[str]:
        if self.cli_override is not None:
            return super().executable()
        try:
            argv = shlex.split(os.environ.get("MEMCANVAS_CUSTOM_CODING_CMD", ""))
        except ValueError as exc:
            raise InvalidReferenceError("Invalid MEMCANVAS_CUSTOM_CODING_CMD.") from exc
        executable = shutil.which(argv[0]) if argv else None
        return [str(Path(executable).absolute()), *argv[1:]] if executable else []

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        return base, prompt

    def _version(self, command):
        return None

    def _parse_frame(self, frame):
        # Existing custom commands can emit a mix of Codex and chat frames.
        from .codex import _codex_frame

        return _codex_frame(frame)
