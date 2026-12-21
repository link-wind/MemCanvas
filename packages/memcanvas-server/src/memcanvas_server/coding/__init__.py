"""Install the default local CLI drivers once per process."""

from .adapters import (
    AntigravityAdapter,
    ClaudeCodeAdapter,
    CodexAdapter,
    CustomAdapter,
    DshAdapter,
    GeminiAdapter,
)
from .driver import CodingTransport as CodingTransport
from .driver import register_dialect
from .driver import resolve_coding_transport as resolve_coding_transport

for builtin in (
    ClaudeCodeAdapter,
    CodexAdapter,
    AntigravityAdapter,
    DshAdapter,
    CustomAdapter,
    GeminiAdapter,
):
    register_dialect(builtin)
