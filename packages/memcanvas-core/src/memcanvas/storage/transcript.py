"""Shared chronological transcript projection for handoff and item-level MCP reads."""
import json
from dataclasses import dataclass

from memcanvas.domain.errors import InvalidReferenceError


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    text: str
    output: str = ""

    def render(self, *, compact=False):
        output = self.output
        if compact and output:
            output = output.encode()[-2048:].decode(errors="ignore")
        return self.text + ("\n" + output if output else "")


def project(run, outputs=None):
    prefix = f"run:{run.id}:"
    summary = run.cost.get("coding_summary") or {}
    user = "\n".join([run.prompt, *summary.get("accepted_inputs", [])])
    if user:
        yield Item(prefix + "user", "user_message", user)
    if reasoning := summary.get("reasoning_text"):
        yield Item(prefix + "reasoning", "reasoning", reasoning)
    index = 0
    for trace in run.traces:
        for tool in trace.get("tool_calls") or []:
            name = tool.get("name") or "tool"
            args = tool.get("args") or {}
            output = (outputs or {}).get(tool.get("call_id"))
            if output is None:
                output = (tool.get("summary") or {}).get("output") or tool.get("output")
            tool_label = f"{name} {args.get('tool', '')}".lower()
            operation = any(k in tool_label for k in (
                "command", "exec", "bash", "shell", "file", "edit", "read", "write", "patch"
            ))
            kind = "command_output" if operation or "command" in args else "tool_call"
            status = "failed" if tool.get("ok") is False else "ok"
            yield Item(
                f"{prefix}tool:{index}", kind,
                f"{name} ({status}) {json.dumps(args, ensure_ascii=False, sort_keys=True)}",
                str(output or tool.get("error") or ""),
            )
            index += 1
    if paths := summary.get("changed_files"):
        yield Item(prefix + "file_change", "file_change", "\n".join(paths))
    if run.final_answer:
        yield Item(prefix + "assistant", "assistant_reply", run.final_answer)


def read_item(ws, session, item_id):
    tag, _, suffix = item_id.partition(":")
    rid = suffix.partition(":")[0]
    with ws.store.transaction() as db:
        valid = db.execute(
            """SELECT 1 FROM agent_runs WHERE id=? AND session_id=? AND canvas_id=?
               AND status!='rewound' AND rowid>?""",
            (rid, session.id, session.canvas_id, session.context_cleared_after_rowid or 0),
        ).fetchone()
        if tag == "run" and valid:
            run = ws.runs.get_run(rid)
            if item_id == f"run:{rid}:omitted_item_ids" and run.config.get("handoff"):
                ids = run.config["handoff"]["omitted_item_ids"]
                return Item(item_id, "omitted_item_ids", "\n".join(ids))
            outputs = {
                span.attributes.get("call_id"): span.attributes.get("output")
                for span in ws.runs.list_spans(rid) if span.span_type == "tool"
            } if ":tool:" in item_id else {}
            for item in project(run, outputs):
                if item.id == item_id:
                    return item
    raise InvalidReferenceError("History item unavailable in this session.")
