"""Offline Codex transport for tests using the production packet, runner and event pipeline."""

import asyncio
import sys

from memcanvas_server.coding.adapters import CodexAdapter, NormalizedStreamEvent
from memcanvas_server.coding.codex_app_server import CodexAppServer


class ScriptedDialect:
    def __init__(self, monkeypatch, app, reply="done", *, interact=None):
        self.calls = []
        self.launched = []
        self.decisions = []
        self.answers = []
        self.directories = []

        async def respond(prompt):
            self.calls.append(prompt)
            return await asyncio.to_thread(reply, prompt) if callable(reply) else reply

        async def plan(command, prompt):
            return await respond(prompt)

        async def events(peer, process, *, cwd, prompt, **options):
            active = peer.active
            run = app.state.memcanvas.workspace.runs.get_run(active.run_id)
            self.launched.append(run.id)
            self.directories.append(cwd)
            action = interact(run.prompt) if interact else None
            if action:
                kind, key, question = action
                if kind == "wait":
                    await active.cancel_event.wait()
                    return
                if kind == "approval":
                    pending, meta = active.pending_approvals, active.pending_approval_meta
                    payload = dict(approval_id=key, call_id="a", name="edit", args={})
                else:
                    pending, meta = active.pending_questions, active.pending_question_meta
                    payload = dict(question_id=key, call_id="q", questions=[{"question": question}])
                future = asyncio.get_running_loop().create_future()
                pending[key] = future
                meta[key] = payload
                yield NormalizedStreamEvent(kind="delta", text="first")
                peer.publish(f"tool.{kind}_required", **payload)
                try:
                    result = await future
                    if kind == "question":
                        self.answers.extend(result.answers)
                        self.decisions.append((run.id, result.skipped))
                    else:
                        self.decisions.append((run.id, result.approved))
                finally:
                    pending.pop(key, None)
                    meta.pop(key, None)
            text = await respond(run.prompt)
            yield NormalizedStreamEvent(kind="delta", text=text, final=True)

        # A pipe peer with no credentials or network. Closing stdin exercises real cleanup.
        monkeypatch.setattr(
            CodexAdapter,
            "executable",
            lambda _: [sys.executable, "-c", "import sys; sys.stdin.read()"],
        )
        monkeypatch.setattr(CodexAppServer, "events", events)
        monkeypatch.setattr("memcanvas_server.orchestration.cli_draft.run_prompt", plan)


def gate(prompt):
    return ("approval" if prompt in ("approve", "review") else "question", "same", "Continue?")
