"""Model choices are scoped to an agent and survive workspace restarts."""

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait

PREFS = "/api/workspace/coding-preferences"


def choice(row):
    return row["executor"], row["model"], row["reasoning_effort"]


def test_memory_patch_merge_and_reopen(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        client.put(PREFS, json={
            "preferred_coding_agent": "gemini", "auto_sync_drift_after_code_run": False,
            "last_used_models": {" codex ": " gpt ", "claude": "opus", " ": "ignore"},
            "last_used_efforts": {"codex": " high "},
        }).raise_for_status()
        client.app.state.memcanvas.record_last_used_model("claude", model="  ", effort=" low ")
        client.put(PREFS, json={"last_used_models": {"codex": ""}}).raise_for_status()
        assert client.put(PREFS, json={"last_used_agent": "bad"}).status_code == 422

    with TestClient(create_app(tmp_path)) as client:
        assert client.get(PREFS).json() == {
            "preferred_coding_agent": "gemini", "auto_sync_drift_after_code_run": False,
            "cli_overrides": {}, "last_used_agent": "claude",
            "last_used_models": {"codex": "gpt", "claude": "opus"},
            "last_used_efforts": {"codex": "high", "claude": "low"},
        }


def test_session_patch_and_bot_defaults(desk):
    client, base = desk
    state = client.app.state.memcanvas
    state.record_last_used_model("codex", model="gpt", effort="high")
    state.record_last_used_model("claude", model="opus", effort="max")

    def create(**options):
        response = client.post(base + "/sessions", json=options)
        response.raise_for_status()
        return response.json()

    session = create()
    assert choice(session) == ("claude", "opus", "max")
    assert choice(create(executor="codex", model="", reasoning_effort=None)) == ("codex", "", None)
    path = "/api/agent/sessions/" + session["id"]
    assert choice(client.patch(path, json={"executor": "codex"}).json()) == ("codex", "gpt", "high")
    assert choice(create()) == ("codex", "gpt", "high")
    client.patch(path, json={"model": "astra"}).raise_for_status()
    client.patch(path, json={"reasoning_effort": "medium"}).raise_for_status()
    client.patch(path, json={"model": "", "reasoning_effort": None}).raise_for_status()
    assert choice(create()) == ("codex", "astra", "medium")
    assert choice(create(executor="claude")) == ("claude", "opus", "max")

    home = base + "/bot-home"
    body = {"workspace_dir": str(state.workspace_dir)}
    view = client.post(home, json=body).json()
    assert choice(view["sessions"][0]) == ("codex", "astra", "medium")
    bot = client.post(home, json={
        **body, "workspace_id": view["workspace_id"], "action": "create", "name": "Reviewer",
        "default_agent": "claude", "default_model": "sonnet", "default_effort": "low",
    }).json()
    assert choice(bot["sessions"][0]) == ("claude", "sonnet", "low")
    assert choice(create(bot_id=bot["bot_id"])) == ("claude", "sonnet", "low")
    assert choice(create(bot_id=bot["bot_id"], executor="codex")) == ("codex", "astra", "medium")
    assert choice(create(bot_id=bot["bot_id"], model="custom", reasoning_effort=None)) == (
        "claude", "custom", None
    )


def test_run_records_concrete_options_and_inherits_on_next_launch(desk):
    client, base = desk
    wait(client, launch(desk, "basic", reasoning_effort="high"))
    prefs = client.get(PREFS).json()
    assert prefs["last_used_agent"] == "codex"
    assert prefs["last_used_models"] == {"codex": "basic"}
    assert prefs["last_used_efforts"] == {"codex": "high"}
    result = client.post(base + "/coding/runs", json={"prompt": "Check", "permission_mode": "ask"})
    result.raise_for_status()
    wait(client, "/api/agent/runs/" + result.json()["run_id"])
    session = client.get("/api/agent/sessions/" + result.json()["session_id"]).json()
    assert choice(session) == ("codex", "basic", "high")
