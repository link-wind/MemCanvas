"""Host configuration is local to the user. Session events are scoped to each canvas."""

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from memcanvas.engine.artifacts import load_workspace_repo_root

from memcanvas_server.coding.host_mcp import default_path, patched, read_registry, save_registry
from memcanvas_server.coding.ride_along import enqueue_ride_along
from memcanvas_server.contracts.host_mcp import (
    HostMcpCreate,
    HostMcpMutation,
    HostMcpPatch,
    HostMcpRegistryView,
    HostMcpToggle,
    SessionMcpStatus,
)
from memcanvas_server.file_lock import lock_exclusive


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def masked(request):
            try:
                return await handler(request)
            except RequestValidationError:
                # FastAPI validation errors otherwise echo the entire input, including credentials.
                raise HTTPException(422, "Invalid MCP server configuration") from None

        return masked


def _read(path):
    try:
        return read_registry(path)
    except (ValueError, OSError):
        raise HTTPException(503, "Cannot read host MCP registry") from None


def router(state):
    api = APIRouter(prefix="/api", route_class=PrivateRoute)
    tracker = state.run_manager.host_mcp

    @api.get("/mcp-servers")
    def registry() -> HostMcpRegistryView:
        with state.repo_workspace() as (_, directory):
            return _read(default_path()).public_view(load_workspace_repo_root(directory))

    def notify(ws, name, action):
        groups = tracker.change(name, action)
        for cid, sessions in groups.items():
            with ws.store.transaction() as db:
                enqueue_ride_along(
                    db,
                    cid,
                    "mcp_changed",
                    f"宿主机 MCP「{name}」配置已变更，请以当前可用工具为准。",
                    target_session_ids=set(sessions),
                )
        for cid, sessions in groups.items() or [(None, [])]:
            state.hub.publish_raw(
                dict(
                    event_type="mcp.updated",
                    canvas_id=cid,
                    scope="workspace",
                    payload=dict(server=name, action=action, affected_session_ids=sessions),
                )
            )
        return [sid for ids in groups.values() for sid in ids]

    def mutate(name, body):
        path = default_path()
        with state.repo_workspace() as (ws, directory):
            try:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with path.with_name(path.name + ".lock").open("a+b") as lock:
                    lock_exclusive(lock)
                    data = _read(path)
                    previous = data.model_copy(deep=True)
                    old = next((s for s in data.servers if s.name == name), None)
                    action = "changed"
                    if isinstance(body, HostMcpToggle):
                        data.builtin_memcanvas_enabled = body.enabled
                        if not body.enabled:
                            action = "removed"
                    elif name == "memcanvas":
                        raise HTTPException(409, "Built-in server cannot be replaced or deleted")
                    elif isinstance(body, HostMcpCreate):
                        if old:
                            raise HTTPException(409, "Duplicate MCP server")
                        data.servers.append(body)
                    elif old is None:
                        raise HTTPException(404, "Unknown MCP server")
                    elif body is None:
                        data.servers.remove(old)
                        action = "removed"
                    else:
                        updated = patched(old, body)
                        data.servers[data.servers.index(old)] = updated
                        if not updated.enabled:
                            action = "removed"
                    affected = []
                    if data != previous:
                        save_registry(path, data)
                        affected = notify(ws, name, action)
            except ValueError:
                raise HTTPException(422, "Invalid MCP server configuration") from None
            except OSError:
                raise HTTPException(503, "Cannot save host MCP registry") from None
            return dict(
                **data.public_view(load_workspace_repo_root(directory)),
                affected_session_ids=affected,
            )

    @api.put("/mcp-servers/builtin/memcanvas")
    def toggle(body: HostMcpToggle) -> HostMcpMutation:
        return mutate("memcanvas", body)

    @api.post("/mcp-servers")
    def add(body: HostMcpCreate) -> HostMcpMutation:
        return mutate(body.name, body)

    @api.patch("/mcp-servers/{name}")
    def update(name: str, body: HostMcpPatch) -> HostMcpMutation:
        return mutate(name, body)

    @api.delete("/mcp-servers/{name}")
    def delete(name: str) -> HostMcpMutation:
        return mutate(name, None)

    @api.get("/agent/sessions/{session_id}/mcp-status")
    def status(session_id: str) -> SessionMcpStatus:
        return tracker.status(session_id)

    return api
