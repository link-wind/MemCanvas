"""Claude control requests only. Never retry with less restrictive settings."""

from ...events import _object
from ..models import _string, parse_models
from .process import Listing, ProbeError, isolated

_ARGS = [
    "-p",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
    "--strict-mcp-config",
    "--mcp-config",
    '{"mcpServers":{}}',
    "--no-session-persistence",
    "--setting-sources",
    "user",
]


def _signed_out(init, settings, env):
    account = _object(init.get("account"))
    config = _object(settings.get("effective"))
    endpoint = _object(config.get("env")).get("ANTHROPIC_BASE_URL") or env.get("ANTHROPIC_BASE_URL")
    return init.get("loggedIn") is False or (
        account.get("tokenSource") == "none"
        and account.get("apiProvider") in (None, "firstParty")
        and account.get("apiKeySource") in (None, "none")
        and not (account.get("email") or account.get("subscriptionType"))
        and endpoint in (None, "", "https://api.anthropic.com", "https://api.anthropic.com/")
    )


async def discover_claude(driver, command):
    async with isolated(driver, [*command, *_ARGS]) as peer:
        requests = ("list_models", "get_settings", "initialize")
        for method in requests:
            await peer.send(type="control_request", request_id=method, request={"subtype": method})
        peer.stdin.close()
        replies = {}
        async for frame in peer.frames():
            if frame.get("type") != "control_response":
                continue
            response = _object(frame.get("response"))
            key = response.get("request_id")
            if key not in requests:
                continue
            if response.get("subtype") == "success":
                replies[key] = _object(response.get("response"))
            else:
                replies[key] = {}
            if len(replies) == len(requests):
                break
        settings = replies.get("get_settings", {})
        if _signed_out(replies.get("initialize", {}), settings, peer.env):
            raise ProbeError("signed_out")
        if not replies.get("list_models"):
            raise ProbeError("unsupported")
        applied = _object(settings.get("applied") or settings.get("effective") or settings)
        return Listing(
            parse_models(replies["list_models"], "claude"),
            _string(applied.get("model")),
            _string(applied.get("effort"), applied.get("effortLevel")),
        )
