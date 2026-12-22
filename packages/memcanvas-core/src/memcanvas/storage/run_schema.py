"""Session, execution and coordination storage."""

RUN_SQL = """
CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL,
    executor TEXT NOT NULL DEFAULT 'builtin',
    model TEXT NOT NULL DEFAULT '',
    bound_node_ids_json TEXT NOT NULL DEFAULT '[]',
    archived INTEGER NOT NULL DEFAULT 0,
    external_session_json TEXT NOT NULL DEFAULT '{}',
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
    idempotency_key TEXT,
    checkout_id TEXT,
    artifacts_json TEXT NOT NULL DEFAULT '{}',
    proposal_id TEXT,
    proposal_status TEXT,
    owner_instance_id TEXT,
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

CREATE TABLE IF NOT EXISTS workbench_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_checkouts (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    run_id TEXT REFERENCES agent_runs(id) ON DELETE SET NULL,
    initial_run_id TEXT,
    parent_checkout_id TEXT,
    origin_sha TEXT,
    candidate_tested_sha TEXT,
    candidate_test_summary TEXT,
    candidate_verified INTEGER NOT NULL DEFAULT 0,
    repo_root TEXT NOT NULL,
    worktree_path TEXT NOT NULL UNIQUE,
    branch_name TEXT NOT NULL,
    base_sha TEXT NOT NULL,
    merged_sha TEXT,
    target_branch TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ready','merged','discarded','conflict')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkout_leases (
    id TEXT PRIMARY KEY,
    checkout_id TEXT NOT NULL REFERENCES execution_checkouts(id) ON DELETE CASCADE,
    task_id TEXT,
    item_id TEXT,
    attempt_id TEXT,
    run_id TEXT,
    owner_instance_id TEXT,
    role TEXT NOT NULL DEFAULT 'writer' CHECK(role IN ('writer','reader')),
    status TEXT NOT NULL CHECK(status IN ('active','released','revoked')),
    acquired_at TEXT NOT NULL,
    released_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_checkout_exclusive_writer
    ON checkout_leases(checkout_id) WHERE status = 'active' AND role = 'writer';
CREATE INDEX IF NOT EXISTS idx_checkout_leases_lookup
    ON checkout_leases(checkout_id, status);

CREATE TABLE IF NOT EXISTS git_operations (
    id TEXT PRIMARY KEY,
    checkout_id TEXT NOT NULL,
    canvas_id TEXT NOT NULL,
    op_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('pending','committed','reconciled','failed','needs_review')),
    target_branch TEXT,
    expected_source_sha TEXT,
    expected_target_sha TEXT,
    resulting_sha TEXT,
    selected_files_json TEXT NOT NULL DEFAULT '[]',
    drift_status TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_git_operations_checkout
    ON git_operations(checkout_id, created_at DESC);

CREATE TABLE IF NOT EXISTS memory_candidates (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    task_id TEXT,
    item_id TEXT,
    attempt_id TEXT,
    run_id TEXT,
    kind TEXT NOT NULL CHECK(kind IN ('decision','constraint','evidence','open_question')),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    old_value TEXT,
    applicable_modules_json TEXT NOT NULL DEFAULT '[]',
    source_run_id TEXT,
    source_commit_sha TEXT,
    requires_merged_sha TEXT,
    test_summary TEXT NOT NULL DEFAULT '',
    base_working_rev INTEGER NOT NULL DEFAULT 0,
    target_node_id TEXT,
    target_hash TEXT,
    status TEXT NOT NULL CHECK(status IN ('pending','accepted','rejected','deferred')),
    proposal_id TEXT,
    accepted_node_id TEXT,
    snapshot_version INTEGER,
    reviewed_by TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_candidates_canvas
    ON memory_candidates(canvas_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS orchestration_plans (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ready','running','paused','completed','cancelled')),
    max_concurrency INTEGER NOT NULL,
    frozen_rev INTEGER NOT NULL,
    checked_rev INTEGER NOT NULL,
    owner_instance_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_node_runs (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES orchestration_plans(id) ON DELETE CASCADE,
    node_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    depends_on_node_ids_json TEXT NOT NULL,
    frozen_json TEXT NOT NULL,
    executor TEXT NOT NULL,
    model TEXT NOT NULL,
    execution_location TEXT NOT NULL,
    permission_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    session_id TEXT,
    run_id TEXT UNIQUE,
    checkout_id TEXT,
    verification_status TEXT NOT NULL DEFAULT 'pending',
    proposal_id TEXT,
    stale INTEGER NOT NULL DEFAULT 0,
    attempt INTEGER NOT NULL DEFAULT 1,
    error TEXT NOT NULL DEFAULT '',
    UNIQUE(plan_id, node_id, attempt)
);

-- Additive, populated only when the collaboration view is opened.
CREATE TABLE IF NOT EXISTS workbench_identity (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    workspace_id TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS workbench_bots (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    home_session_id TEXT NOT NULL UNIQUE REFERENCES agent_sessions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    coordinator INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_canvas_coordinator
    ON workbench_bots(canvas_id) WHERE coordinator = 1;

CREATE TABLE IF NOT EXISTS workbench_tasks (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    bot_id TEXT NOT NULL REFERENCES workbench_bots(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('plan','session','task')),
    source_id TEXT NOT NULL,
    UNIQUE(kind, source_id)
);
CREATE INDEX IF NOT EXISTS idx_bot_tasks ON workbench_tasks(bot_id);

CREATE TABLE IF NOT EXISTS coordination_tasks (
    id TEXT PRIMARY KEY, task_number INTEGER NOT NULL UNIQUE,
    canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    bot_id TEXT NOT NULL REFERENCES workbench_bots(id) ON DELETE CASCADE,
    source_session_id TEXT NOT NULL, title TEXT NOT NULL, goal TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft','needs_revision','ready','running','paused',
        'completed','cancelled','interrupted')),
    active_plan_id TEXT, active_draft_revision INTEGER NOT NULL, references_json TEXT NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coord_canvas ON coordination_tasks(canvas_id,bot_id);

CREATE TABLE IF NOT EXISTS task_drafts (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES coordination_tasks(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft','superseded','confirmed','cancelled','rejected')),
    title TEXT NOT NULL, goal TEXT NOT NULL, max_concurrency INTEGER NOT NULL,
    base_sha TEXT, frozen_rev INTEGER NOT NULL, dirty_repo INTEGER NOT NULL,
    items_json TEXT NOT NULL, authorization_json TEXT NOT NULL, model_scope_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL, errors_json TEXT NOT NULL, plan_digest TEXT NOT NULL,
    raw_model_output TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(task_id,revision)
);

CREATE TABLE IF NOT EXISTS task_confirmations (
    confirmation_key TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES coordination_tasks(id) ON DELETE CASCADE,
    draft_revision INTEGER NOT NULL, plan_digest TEXT NOT NULL, request_hash TEXT NOT NULL,
    plan_id TEXT NOT NULL REFERENCES orchestration_plans(id) ON DELETE CASCADE,
    status TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(task_id,draft_revision)
);

CREATE TABLE IF NOT EXISTS plan_items (
    id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES orchestration_plans(id) ON DELETE CASCADE,
    item_key TEXT NOT NULL, position INTEGER NOT NULL, title TEXT NOT NULL, role TEXT NOT NULL,
    prompt TEXT NOT NULL, depends_on_item_ids_json TEXT NOT NULL, node_refs_json TEXT NOT NULL,
    executor TEXT NOT NULL, model TEXT NOT NULL, provider TEXT NOT NULL, max_steps INTEGER NOT NULL,
    execution_location TEXT NOT NULL, permission_mode TEXT NOT NULL,
    allowed_scope_json TEXT NOT NULL,
    inputs_json TEXT NOT NULL, acceptance_criteria_json TEXT NOT NULL,
    expected_handoff_json TEXT NOT NULL, base_sha TEXT, frozen_json TEXT NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0, carried_item_id TEXT, UNIQUE(plan_id,item_key)
);

CREATE TABLE IF NOT EXISTS plan_item_attempts (
    id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES orchestration_plans(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL REFERENCES plan_items(id) ON DELETE CASCADE,
    attempt INTEGER NOT NULL, dispatch_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK(status IN ('pending','claiming','running','awaiting_verification',
        'verified','failed','cancelled','interrupted','uncertain')),
    owner_instance_id TEXT, session_id TEXT UNIQUE, run_id TEXT UNIQUE, checkout_id TEXT,
    verification_status TEXT NOT NULL DEFAULT 'pending', verified_by TEXT, verified_at TEXT,
    handoff_json TEXT NOT NULL DEFAULT '{}', inputs_snapshot_json TEXT NOT NULL DEFAULT '{}',
    error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(item_id,attempt)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_attempt_active ON plan_item_attempts(item_id)
    WHERE status IN ('pending','claiming','running','awaiting_verification','uncertain');
CREATE INDEX IF NOT EXISTS idx_attempt_plan ON plan_item_attempts(plan_id,status);

CREATE TABLE IF NOT EXISTS coordination_events (
    cursor INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE, idempotency_key TEXT,
    canvas_id TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES coordination_tasks(id) ON DELETE CASCADE,
    plan_id TEXT, plan_revision INTEGER NOT NULL, item_id TEXT, attempt_id TEXT,
    message_type TEXT NOT NULL, sender_kind TEXT NOT NULL, sender_id TEXT NOT NULL,
    recipient_kind TEXT NOT NULL, recipient_id TEXT NOT NULL, delivery_status TEXT NOT NULL,
    content TEXT NOT NULL, payload_json TEXT NOT NULL, evidence_refs_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_coord_idempotent
    ON coordination_events(task_id,idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_coord_cursor ON coordination_events(task_id,cursor);

CREATE TABLE IF NOT EXISTS coordination_decisions (
    id TEXT PRIMARY KEY, interaction_id TEXT NOT NULL UNIQUE, canvas_id TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES coordination_tasks(id) ON DELETE CASCADE,
    plan_id TEXT NOT NULL, plan_revision INTEGER NOT NULL, item_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL, run_id TEXT NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','resolved','rejected','expired')),
    prompt TEXT NOT NULL, options_json TEXT NOT NULL, blocking_item_ids_json TEXT NOT NULL,
    source_sender TEXT NOT NULL, resolution_json TEXT, resolved_by TEXT, resolved_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decision_status ON coordination_decisions(status,task_id);

-- Independent of both per-run SSE sequences and the coordination-only cursor.
CREATE TABLE IF NOT EXISTS workbench_timeline (
    cursor INTEGER PRIMARY KEY AUTOINCREMENT, canvas_id TEXT NOT NULL,
    run_id TEXT UNIQUE REFERENCES agent_runs(id) ON DELETE CASCADE,
    event_id TEXT UNIQUE REFERENCES coordination_events(event_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_home_timeline ON workbench_timeline(canvas_id,cursor);
CREATE TRIGGER IF NOT EXISTS workbench_run AFTER INSERT ON agent_runs BEGIN
    INSERT INTO workbench_timeline(canvas_id,run_id) VALUES (NEW.canvas_id,NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS workbench_event AFTER INSERT ON coordination_events BEGIN
    INSERT INTO workbench_timeline(canvas_id,event_id) VALUES (NEW.canvas_id,NEW.event_id);
END;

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
