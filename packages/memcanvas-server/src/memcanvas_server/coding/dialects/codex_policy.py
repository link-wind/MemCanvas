"""Negotiate optional Codex protocol fields only on explicit parameter rejection."""

from ..attachments import codex_turn_input
from ..host_mcp_wire import CodexRpcError, codex_thread

AUTO = {
    "granular": {
        "mcp_elicitations": True,
        "request_permissions": False,
        "rules": False,
        "sandbox_approval": False,
        "skill_approval": False,
    }
}


def _unsupported(error, *fields):
    text = str(error).lower()
    return any(field in text for field in fields) and any(
        cue in text for cue in ("unknown", "invalid", "unsupported", "unexpected", "unrecognized")
    )


async def start_thread(rpc, method, params, host_mcp):
    async def negotiate(number, method, request):
        try:
            return await rpc(number, method, request)
        except CodexRpcError as exc:
            if request["approvalPolicy"] != AUTO or not _unsupported(
                exc, "granular", "approvalpolicy", "approval_policy"
            ):
                raise
            params["approvalPolicy"] = "never"
            return await rpc(number + 10, method, {**request, "approvalPolicy": "never"})

    return await codex_thread(negotiate, method, params, host_mcp)


async def start_turn(peer, prompt, attachments, read_only):
    settings = {
        "model": peer.model,
        "reasoning_effort": peer.reasoning_effort,
        "developer_instructions": None,
    }
    params = {
        "threadId": peer.thread_id,
        "input": codex_turn_input(prompt, list(attachments)),
        **({"effort": peer.reasoning_effort} if peer.reasoning_effort else {}),
    }
    mode = {"mode": "plan" if read_only else "default", "settings": settings}
    try:
        return await peer._rpc(3, "turn/start", {**params, "collaborationMode": mode})
    except CodexRpcError as exc:
        if not _unsupported(exc, "collaborationmode", "collaboration_mode"):
            raise
        return await peer._rpc(13, "turn/start", params)
