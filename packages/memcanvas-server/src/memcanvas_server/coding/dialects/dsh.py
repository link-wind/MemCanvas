from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..driver import AgentDriver, CodingTransport, DriverCapabilities, PermissionMode


class DshAdapter(AgentDriver):
    capabilities = DriverCapabilities(read_only=False, writable_modes=("auto",))
    id = "dsh"
    name = "DeepSeek Harness"
    description = "Dsh headless profile with JSON or plain-text output."
    permission_notes = "Permissions are set by the Dsh profile."

    def supported_permissions(self, transport: CodingTransport) -> tuple[PermissionMode, ...]:
        if transport != "acp" and os.environ.get("MEMCANVAS_DSH_READONLY_PROFILE", "").strip():
            return ("read-only", "auto")
        return super().supported_permissions(transport)

    def executable(self) -> list[str]:
        command = super().executable()
        if command or os.environ.get("MEMCANVAS_DSH_BIN"):
            return command
        npx = shutil.which("npx") if os.environ.get("MEMCANVAS_DSH_USE_NPX") == "1" else None
        return [str(Path(npx).absolute()), "--yes", "@deepseek-ai/dsh"] if npx else []

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        profile_key = (
            "MEMCANVAS_DSH_READONLY_PROFILE" if mode == "read-only" else ("MEMCANVAS_DSH_PROFILE")
        )
        profile = (os.environ.get(profile_key) or "").strip() or "headless"
        return [*base, "--profile", profile, prompt], None
