## Purpose

Productizes persistent agent sessions into concurrent, reconnect-safe execution threads with decoupled run launch, sequence-resumable streaming, and a unified approval and question inbox.

## ADDED Requirements

### Requirement: Explicit persistent session lifecycle
The system SHALL expose explicit create, list, inspect, update, and archive operations over persistent canvas-scoped agent sessions without creating a duplicate thread identity model. Each session SHALL support optional default agent configuration, bound node references, and archival state, and SHALL reject explicit requests that reference a missing session or a session belonging to a different canvas rather than silently falling back to another session.

#### Scenario: Concurrent sessions run independently on one workspace
- **WHEN** a user creates two sessions on the same canvas and starts one run in each session
- **THEN** both sessions execute concurrently, maintain separate message histories and active-run bindings, and neither session overwrites the other's stream output or run state

#### Scenario: Cross-canvas or missing session reference is rejected
- **WHEN** a caller launches a run with an explicit `session_id` that does not exist or belongs to another canvas
- **THEN** the server rejects the request with a client error and does not fall back to a recent session or legacy un-sessioned history

#### Scenario: Single active run per session by default
- **WHEN** a caller attempts to start a second run on a session that already has an active running execution
- **THEN** the server rejects the concurrent launch with a conflict error until the active run finishes or is cancelled

### Requirement: Idempotent run launch decoupled from resumable event streaming
The system SHALL decouple launching an agent or coding run from subscribing to its live event stream. Run launch endpoints SHALL accept an optional `idempotency_key` so retries return the existing run instead of spawning duplicates. Stream subscription endpoints SHALL accept a monotonic run-scoped `after_seq` cursor and replay missed live events in order without re-executing the run.

#### Scenario: Reconnecting to an active run replays missed events without duplicating work
- **WHEN** a client disconnects mid-run and reconnects to the run event stream with the last processed `after_seq`
- **THEN** the server streams only events with sequence numbers strictly greater than `after_seq` and does not restart the agent run

#### Scenario: Duplicate launch with identical idempotency key is deduplicated
- **WHEN** a client retries a run launch request with the same `idempotency_key` for the same session
- **THEN** the server returns the original run identifier and status without spawning a second agent process

### Requirement: Unified approval and user-question inbox with reload recovery
The system SHALL provide a workspace-level inbox endpoint that returns every pending human-in-the-loop tool approval and every pending structured user question across all active runs, keyed unambiguously by run identifier and interaction identifier. Resolving an approval or answering a question for one run SHALL NOT mutate or clear pending interactions belonging to other runs.

#### Scenario: Two concurrent runs wait on approval and user question simultaneously
- **WHEN** Run A pauses for a mutating tool approval and Run B pauses for an interactive user question at the same time
- **THEN** the inbox returns both pending items with their respective run and session identifiers, and resolving Run A's approval leaves Run B's question intact and actionable

#### Scenario: Page reload recovers pending interactions
- **WHEN** the desktop client reloads while a run is waiting on a user question or tool approval
- **THEN** the client fetches authoritative run detail and inbox state and restores the interactive approval or question card without losing the paused run

### Requirement: Restart recovery and short-transaction concurrency hygiene
The system SHALL mark previously active runs as interrupted upon engine restart and surface their persisted history and artifacts without automatically replaying side-effecting tool calls. Memory consolidation and embedding computations SHALL execute outside write-locked database transactions so concurrent sessions do not stall workspace persistence.

#### Scenario: Sidecar restart surfaces interrupted runs without replaying side effects
- **WHEN** the local server restarts while an agent run is in progress
- **THEN** the run is recorded as interrupted with its persisted prior steps intact, and no tool call is automatically re-executed on startup

#### Scenario: Deleting a canvas with active runs is guarded
- **WHEN** a caller requests deletion of a canvas that currently has active running sessions
- **THEN** the system rejects the deletion or requires explicit cancellation and cleanup before removing canvas records
