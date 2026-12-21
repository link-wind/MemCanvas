"""Compatibility exports and discovery for registered coding drivers."""

import shutil as shutil
import sys as sys

from .dialects.antigravity import AntigravityAdapter as AntigravityAdapter
from .dialects.claude import ClaudeCodeAdapter as ClaudeCodeAdapter
from .dialects.codex import CodexAdapter as CodexAdapter
from .dialects.custom import CustomAdapter as CustomAdapter
from .dialects.dsh import DshAdapter as DshAdapter
from .dialects.gemini import GeminiAdapter as GeminiAdapter
from .driver import (
    AgentDriver,
    list_dialects,
)
from .driver import CodingAgentId as CodingAgentId
from .driver import CodingAgentInfo as CodingAgentInfo
from .driver import CodingTransport as CodingTransport
from .driver import PermissionMode as PermissionMode
from .driver import get_dialect as get_coding_adapter
from .driver import resolve_coding_transport as resolve_coding_transport
from .driver import validate_cli_override as validate_cli_override
from .events import NormalizedStreamEvent as NormalizedStreamEvent
from .events import _object as _object
from .events import _text as _text

CodingAgentAdapter = AgentDriver


def list_coding_agents(
    cli_overrides: dict[str, str] | None = None,
) -> list[CodingAgentInfo]:
    return [get_coding_adapter(agent_id, cli_overrides).info() for agent_id in list_dialects()]
