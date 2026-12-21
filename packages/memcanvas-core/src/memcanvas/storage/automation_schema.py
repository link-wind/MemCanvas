AUTOMATION_SQL = """
CREATE TABLE IF NOT EXISTS automation_rules (
    id                TEXT PRIMARY KEY,
    canvas_id         TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    name              TEXT NOT NULL,
    version           INTEGER NOT NULL DEFAULT 1,
    event_type        TEXT NOT NULL CHECK(event_type IN ('attempt.failed', 'item.verified')),
    scope_json        TEXT NOT NULL DEFAULT '{}',
    action_type       TEXT NOT NULL CHECK(action_type IN ('reminder', 'draft_memory_candidate')),
    enabled           INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_automation_rules_canvas
    ON automation_rules(canvas_id, enabled, event_type);

CREATE TABLE IF NOT EXISTS automation_results (
    id                TEXT PRIMARY KEY,
    rule_id           TEXT NOT NULL REFERENCES automation_rules(id) ON DELETE CASCADE,
    rule_version      INTEGER NOT NULL,
    canvas_id         TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
    source_event_id   TEXT NOT NULL,
    event_type        TEXT NOT NULL,
    action_type       TEXT NOT NULL CHECK(action_type IN ('reminder', 'draft_memory_candidate')),
    status            TEXT NOT NULL CHECK(status IN ('created', 'skipped')),
    summary           TEXT NOT NULL DEFAULT '',
    artifact_ref_json TEXT NOT NULL DEFAULT '{}',
    created_at        TEXT NOT NULL,
    UNIQUE(rule_id, rule_version, source_event_id)
);

CREATE INDEX IF NOT EXISTS idx_automation_results_rule
    ON automation_results(rule_id, created_at DESC);
"""
