"""Install the default local CLI drivers once per process."""

import os

from .adapters import AntigravityAdapter, ClaudeCodeAdapter, CodexAdapter, CustomAdapter, DshAdapter
from .driver import CodingTransport as CodingTransport
from .driver import register_dialect
from .driver import resolve_coding_transport as resolve_coding_transport

for builtin in (ClaudeCodeAdapter, CodexAdapter, AntigravityAdapter, DshAdapter, CustomAdapter):
    register_dialect(builtin)

# Keep the existing five-agent discovery contract unless explicitly configured.
if os.environ.get("MEMCANVAS_GEMINI_BIN"):
    from .dialects.gemini import GeminiAdapter

    register_dialect(GeminiAdapter)
