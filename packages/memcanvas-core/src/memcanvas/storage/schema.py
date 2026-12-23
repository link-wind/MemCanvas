"""SQLite schema DDL for MemCanvas local workspaces (WAL + FTS5)."""

from .automation_schema import AUTOMATION_SQL
from .project_repo import TABLES
from .run_schema import RUN_SQL

PROJECT_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT,
    kind TEXT NOT NULL CHECK(kind IN ('git', 'folder', 'virtual')),
    default_canvas_id TEXT REFERENCES canvases(id) ON DELETE SET NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS canvases (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    working_rev INTEGER NOT NULL DEFAULT 0,
    latest_version INTEGER NOT NULL DEFAULT 0,
    owner_scope TEXT NOT NULL DEFAULT 'default',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS working_nodes (
    canvas_id TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    source_ref TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    progress TEXT,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (canvas_id, id),
    FOREIGN KEY (canvas_id) REFERENCES canvases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS working_edges (
    canvas_id TEXT NOT NULL,
    id TEXT NOT NULL,
    src_ref TEXT NOT NULL,
    dst_ref TEXT NOT NULL,
    relation TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    rationale TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (canvas_id, id),
    FOREIGN KEY (canvas_id) REFERENCES canvases(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_working_edges_canvas_rel
    ON working_edges(canvas_id, relation);

CREATE TABLE IF NOT EXISTS snapshots (
    canvas_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    parent_version INTEGER,
    commit_msg TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (canvas_id, version),
    FOREIGN KEY (canvas_id) REFERENCES canvases(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS snapshot_nodes (
    canvas_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    source_ref TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    progress TEXT,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (canvas_id, version, id),
    FOREIGN KEY (canvas_id, version) REFERENCES snapshots(canvas_id, version) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS snapshot_edges (
    canvas_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    id TEXT NOT NULL,
    src_ref TEXT NOT NULL,
    dst_ref TEXT NOT NULL,
    relation TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    rationale TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (canvas_id, version, id),
    FOREIGN KEY (canvas_id, version) REFERENCES snapshots(canvas_id, version) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS capsules (
    id TEXT PRIMARY KEY,
    source_canvas_id TEXT NOT NULL,
    source_version INTEGER NOT NULL,
    contract_json TEXT NOT NULL,
    lint_warnings_json TEXT NOT NULL DEFAULT '[]',
    system_caveat_refs_json TEXT NOT NULL DEFAULT '[]',
    detail_index_json TEXT NOT NULL DEFAULT '{}',
    node_stats_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (source_canvas_id, source_version)
        REFERENCES snapshots(canvas_id, version) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_capsules_source
    ON capsules(source_canvas_id, source_version);

CREATE TABLE IF NOT EXISTS capsule_imports (
    target_canvas_id TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    capsule_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (target_canvas_id, target_node_id),
    FOREIGN KEY (target_canvas_id) REFERENCES canvases(id) ON DELETE CASCADE,
    FOREIGN KEY (capsule_id) REFERENCES capsules(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_capsule_imports_capsule
    ON capsule_imports(capsule_id);

CREATE TABLE IF NOT EXISTS scope_grants (
    agent_id TEXT NOT NULL,
    canvas_id TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, canvas_id),
    FOREIGN KEY (canvas_id) REFERENCES canvases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS canvas_view_state (
    canvas_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    x REAL NOT NULL DEFAULT 0.0,
    y REAL NOT NULL DEFAULT 0.0,
    width REAL,
    height REAL,
    collapsed INTEGER NOT NULL DEFAULT 0,
    pinned_by_user INTEGER NOT NULL DEFAULT 0,
    pinned_to_context INTEGER NOT NULL DEFAULT 0,
    color TEXT,
    PRIMARY KEY (canvas_id, node_id),
    FOREIGN KEY (canvas_id) REFERENCES canvases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    event_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    canvas_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    token_in INTEGER NOT NULL DEFAULT 0,
    token_out INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_canvas_seq
    ON events(canvas_id, seq);

CREATE VIRTUAL TABLE IF NOT EXISTS fts_nodes USING fts5(
    canvas_id UNINDEXED,
    node_id UNINDEXED,
    title,
    content,
    source_ref,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors_json TEXT NOT NULL DEFAULT '[]',
    source_type TEXT NOT NULL DEFAULT 'markdown',
    source_uri TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL DEFAULT '',
    page_count INTEGER NOT NULL DEFAULT 1,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS doc_chunks (
    doc_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    page_no INTEGER NOT NULL DEFAULT 1,
    section TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0,
    seq_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (doc_id, chunk_id),
    FOREIGN KEY (doc_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS fts_chunks USING fts5(
    doc_id UNINDEXED,
    chunk_id UNINDEXED,
    section,
    text,
    tokenize='unicode61'
);

""" + RUN_SQL + AUTOMATION_SQL

# Run these individually within the legacy project migration transaction.
BOT_SUGGESTIONS_SQL = (
    """
CREATE TABLE IF NOT EXISTS bot_suggestions (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    bot_id TEXT NOT NULL REFERENCES workbench_bots(id) ON DELETE CASCADE,
    dedupe_key TEXT NOT NULL,
    title TEXT NOT NULL,
    why TEXT NOT NULL,
    ask TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK(source_kind IN (
        'code_drift','stale_worktree','idle_item','memory_salvage','patrol')),
    target_ref TEXT,
    status TEXT NOT NULL CHECK(status IN ('open','started','dismissed','expired')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
""",
    """
CREATE INDEX IF NOT EXISTS idx_bot_suggestions_lookup
    ON bot_suggestions(canvas_id, bot_id, status, updated_at DESC);
""",
)

FORGOTTEN_MEMORY_SQL = (
    """
CREATE TABLE IF NOT EXISTS forgotten_memories (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    node_id TEXT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    normalized_text TEXT NOT NULL,
    source_run_id TEXT,
    forgotten_at TEXT NOT NULL
);
""",
    """
CREATE INDEX IF NOT EXISTS idx_forgotten_memories_canvas
    ON forgotten_memories(canvas_id, forgotten_at DESC);
""",
)

AGENT_COLUMN_MIGRATIONS = {
    "plan_items": {"reasoning_effort": "TEXT"},
    "workbench_bots": {
        "default_agent": "TEXT", "default_model": "TEXT", "default_effort": "TEXT",
        "template_key": "TEXT",
        "soul_markdown": "TEXT NOT NULL DEFAULT ''",
        "safety_boundaries_json": "TEXT NOT NULL DEFAULT '[]'",
        "default_skills_json": "TEXT NOT NULL DEFAULT '[]'",
        "look_around_focus": "TEXT NOT NULL DEFAULT ''",
        "last_patrol_at": "TEXT",
        "look_around_enabled": "INTEGER NOT NULL DEFAULT 0",
    },
    "orchestration_plans": {
        "task_id": "TEXT", "draft_revision": "INTEGER", "confirmation_key": "TEXT",
        "plan_digest": "TEXT", "confirmed_by": "TEXT", "confirmed_at": "TEXT",
        "base_sha": "TEXT", "plan_kind": "TEXT NOT NULL DEFAULT 'legacy'",
    },
    "execution_checkouts": {
        "merged_sha": "TEXT", "initial_run_id": "TEXT",
        "parent_checkout_id": "TEXT", "origin_sha": "TEXT",
        "candidate_tested_sha": "TEXT",
        "candidate_test_summary": "TEXT",
        "candidate_verified": "INTEGER NOT NULL DEFAULT 0",
    },

    "agent_sessions": {
        "provider_instance_id": "TEXT",
        "executor": "TEXT NOT NULL DEFAULT 'builtin'",
        "model": "TEXT NOT NULL DEFAULT ''", "reasoning_effort": "TEXT",
        "bound_node_ids_json": "TEXT NOT NULL DEFAULT '[]'",
        "archived": "INTEGER NOT NULL DEFAULT 0",
        "context_cleared_after_rowid": "INTEGER",
        "external_session_json": "TEXT NOT NULL DEFAULT '{}'",
    },
    "agent_runs": {
        "follow_up_of_attempt_id": "TEXT",
        "memory_hits_json": "TEXT NOT NULL DEFAULT '[]'",
        "idempotency_key": "TEXT",
        "checkout_id": "TEXT",
        "artifacts_json": "TEXT NOT NULL DEFAULT '{}'",
        "proposal_id": "TEXT",
        "proposal_status": "TEXT",
        "owner_instance_id": "TEXT",
        "session_id": "TEXT",
    },
}

for table in TABLES:
    AGENT_COLUMN_MIGRATIONS.setdefault(table, {})["project_id"] = "TEXT"

MEMORY_GOVERNANCE_SQL = (
    """CREATE TABLE IF NOT EXISTS memory_tidy_runs (
        id TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        snapshot_rev INTEGER NOT NULL,
        applied_rev INTEGER,
        status TEXT NOT NULL CHECK(status IN ('preview','applied','undone')),
        ops_json TEXT NOT NULL,
        skipped_json TEXT NOT NULL DEFAULT '[]',
        undo_snapshot_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS memory_salvage_state (
        candidate_hash TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        status TEXT NOT NULL CHECK(status IN ('offered','restored','dismissed','expired')),
        seen_count INTEGER NOT NULL DEFAULT 1,
        superseded_note TEXT,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS session_ride_along (
        id TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('memory_updated','code_drift','handoff','mcp_changed')),
        summary TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        delivered_run_id TEXT
    )""",
    """CREATE INDEX IF NOT EXISTS idx_ride_along_pending
        ON session_ride_along(session_id, created_at) WHERE delivered_run_id IS NULL""",
)
