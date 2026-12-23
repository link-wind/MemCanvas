"""Normalize project and legacy canvas addressing without changing the caller's arguments."""
from contextlib import contextmanager

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.storage.project_repo import ownership, project, project_scope


def describe_projects(tools):
    for tool in tools:
        schema = tool["inputSchema"]
        schema["properties"]["project_id"] = {"type": "string"}
        required = schema.get("required", [])
        if "canvas_id" in required:
            required.remove("canvas_id")
            if not required:
                del schema["required"]


@contextmanager
def resolve_project(ws, name, arguments):
    args = dict(arguments)
    pid = args.pop("project_id", None)
    db = ws.store._conn
    cid = args.get("canvas_id") or args.get("via_canvas_id")
    creating = name == "memcanvas_mutate" and args.get("create_canvas_title")
    if pid is not None:
        if not isinstance(pid, str) or not pid:
            raise InvalidReferenceError("Invalid project_id")
        record = project(db, pid)
        if not creating:
            cid = cid or record["default_canvas_id"]
            if not cid and name not in ("memcanvas_memory", "memcanvas_init_repo"):
                raise InvalidReferenceError("Project has no default canvas")
            if cid:
                args["via_canvas_id" if name == "memcanvas_expand" else "canvas_id"] = cid
        for key in ("canvas_id", "via_canvas_id"):
            if args.get(key) and ownership(db, args[key]) != pid:
                if creating and not ownership(db, args[key]):
                    continue
                raise InvalidReferenceError("Canvas does not belong to project")
    elif cid:
        pid = ownership(db, cid)
    with project_scope(pid):
        yield args


def visible_node(ws, node):
    return node.status == "active" and any(
        item.id == node.id for item in ws.store.context_nodes(node.canvas_id)
    ) and ws.store.accepted_source(node)
