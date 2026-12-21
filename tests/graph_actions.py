"""Exercise deterministic graph operations and capture domain errors for assertions."""

from types import SimpleNamespace as ToolResult

from memcanvas.domain.errors import MemCanvasError
from memcanvas.domain.models import CapsuleContract
from memcanvas.engine.compaction import compact_subcanvas
from memcanvas.engine.graph_edits import create_canvas, mutate_graph
from memcanvas.engine.graph_queries import get_canvas_overview, trace_impact
from memcanvas.engine.lint import run_epistemic_lint


class GraphActions:
    def __init__(self, ws):
        self.ws = ws

    def execute_tool(self, actor, name, args):
        ws = self.ws
        try:
            if name == "lint_canvas":
                data = run_epistemic_lint(ws, actor, args["canvas_id"])
            elif name == "compact_subcanvas":
                data = compact_subcanvas(ws, actor, **args)
            elif name == "delete_canvas":
                data = ws.canvas.delete_canvas(actor, args["canvas_id"])
            elif name == "pack_canvas":
                cid = args["canvas_id"]
                cap, _ = ws.composition.pack_canvas(
                    actor,
                    cid,
                    CapsuleContract(**args["contract"]),
                    expected_rev=ws.store.get_canvas(cid).working_rev,
                )
                data = {"capsule_id": cap.id}
            elif name == "import_capsule":
                cid = args["target_canvas_id"]
                node, _ = ws.composition.import_capsule(
                    actor,
                    cid,
                    args["capsule_id"],
                    expected_rev=ws.store.get_canvas(cid).working_rev,
                )
                data = {"node_id": node.id}
            else:
                operations = (create_canvas, mutate_graph, get_canvas_overview, trace_impact)
                data = {op.__name__: op for op in operations}[name](ws, actor, args)
            return ToolResult(ok=True, data=data)
        except MemCanvasError as exc:
            return ToolResult(ok=False, error=exc.to_dict())
