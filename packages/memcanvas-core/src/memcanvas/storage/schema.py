"""SQLite schema DDL for MemCanvas local workspaces (WAL + FTS5)."""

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

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    backend_name TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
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

CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    compacted_summary TEXT NOT NULL DEFAULT '',
    compacted_until_run_id TEXT,
    turn_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_sessions_canvas_updated
    ON agent_sessions(canvas_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL,
    session_id TEXT,
    actor_id TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    final_answer TEXT NOT NULL DEFAULT '',
    steps_taken INTEGER NOT NULL DEFAULT 0,
    terminated_reason TEXT NOT NULL DEFAULT '',
    cost_json TEXT NOT NULL DEFAULT '{}',
    traces_json TEXT NOT NULL DEFAULT '[]',
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_canvas_created
    ON agent_runs(canvas_id, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_spans (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    parent_span_id TEXT,
    step INTEGER NOT NULL DEFAULT 0,
    span_type TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok',
    started_at TEXT NOT NULL,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    token_in INTEGER NOT NULL DEFAULT 0,
    token_out INTEGER NOT NULL DEFAULT 0,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    FOREIGN KEY (run_id) REFERENCES agent_runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_agent_spans_run_step
    ON agent_spans(run_id, step, started_at);
"""
