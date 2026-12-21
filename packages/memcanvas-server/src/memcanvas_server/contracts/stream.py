"""Add non-HTTP stream projections to the same schema served by FastAPI."""

from fastapi import FastAPI
from pydantic import TypeAdapter

from memcanvas_server.runtime.event_bus import RuntimeEvent

from .artifacts import (
    AgentRunResult,
    AgentStreamEvent,
    DiffLineReference,
    PendingApprovalItem,
    PendingQuestionItem,
)


def register_stream_contracts(app: FastAPI) -> None:
    generate = app.openapi

    def openapi():
        if app.openapi_schema is None:
            schema = generate()
            models = (
                RuntimeEvent,
                AgentStreamEvent,
                AgentRunResult,
                PendingApprovalItem,
                PendingQuestionItem,
                DiffLineReference,
            )
            _, components = TypeAdapter.json_schemas(
                [(model.__name__, "validation", TypeAdapter(model)) for model in models],
                ref_template="#/components/schemas/{model}",
            )
            schema["components"]["schemas"].update(components["$defs"])
            schema["x-websocket"] = {"/ws/events": {"$ref": "#/components/schemas/RuntimeEvent"}}
        return app.openapi_schema

    app.openapi = openapi
