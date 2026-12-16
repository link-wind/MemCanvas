## Purpose

Unifies domain orchestration across the FastAPI HTTP daemon and stdio MCP server through a shared application service facade, enforces atomic in-transaction event persistence (outbox), and supports resilient WebSocket event resumption.

## ADDED Requirements

### Requirement: Shared application service across REST and MCP surfaces
The system SHALL execute equivalent Canvas, Capsule, compilation, drift-sync, and proposal operations through a single shared application service layer consumed by both the FastAPI server and the MCP server so that validation rules, concurrency errors, and returned diagnostics are identical regardless of entry surface.

#### Scenario: Consistent mutation semantics and diagnostics between MCP and REST
- **WHEN** an equivalent node/edge mutation or Capsule import is executed via the FastAPI REST API versus via the MCP server against the same workspace
- **THEN** both surfaces SHALL enforce identical scope permissions, `expected_rev` optimistic concurrency checks, composition validation findings, and event types

#### Scenario: Keeping the MCP tool surface lean
- **WHEN** the new workspace routing compilation and proposed-memory lifecycle capabilities are exposed to MCP clients
- **THEN** `memcanvas_compile` SHALL support optional `canvas_id` for workspace routing, and total exposed MCP tools SHALL remain focused and compact (at most 10 orthogonal tools with zero overlap with host file/shell tools)

### Requirement: Atomic in-transaction event outbox persistence
The system SHALL persist every semantic mutation's `EventRecord` inside the same SQLite transaction as the underlying state change so that cross-process subscribers never observe partial state or lose events on process crash.

#### Scenario: Successful mutation persists state and event atomically
- **WHEN** a semantic mutation (node upsert, edge link, snapshot commit, Capsule pack, Capsule import, or proposal merge) commits
- **THEN** both the mutated Canvas/Capsule rows and the corresponding monotonic `events.seq` record SHALL become visible simultaneously to other processes reading the SQLite WAL database

#### Scenario: Rolled-back mutation emits zero events
- **WHEN** a mutation fails validation or encounters a revision conflict and rolls back its SQLite transaction
- **THEN** no `EventRecord` SHALL be persisted to the `events` table and no WebSocket broadcast SHALL be sent for the failed operation

### Requirement: WebSocket cursor-based event resumption
The FastAPI WebSocket event stream SHALL accept an optional `since_seq` query parameter on connection and replay missed committed events in monotonic order before streaming live updates.

#### Scenario: Reconnecting client replays missed cross-process events
- **WHEN** a desktop/web client disconnects at `seq = 42`, an external MCP process commits events `43` and `44`, and the client reconnects to the WebSocket with `since_seq=42`
- **THEN** the server SHALL immediately replay events `43` and `44` in order before delivering subsequent live events, avoiding duplicate delivery of `seq <= 42`
