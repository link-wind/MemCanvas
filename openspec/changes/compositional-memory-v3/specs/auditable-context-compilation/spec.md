## Purpose

Upgrades Context Compilation into an auditable workspace-level memory entry point with stratified token protection floors, revision-keyed memoization, structured compilation attribution reports, and an interactive Workbench Context Inspector.

## ADDED Requirements

### Requirement: Workspace-level task routing and compilation
The system SHALL support compiling budgeted working memory directly from a task query without requiring the caller to pre-select a single `canvas_id`, while preserving backward-compatible single-canvas compilation.

#### Scenario: Routing a query across multiple Canvases in a workspace
- **WHEN** a caller invokes workspace routing compilation with a `query` and `token_budget` (and no `canvas_id`) in a workspace containing multiple Canvases accessible to the actor
- **THEN** the system SHALL rank accessible Canvases and Capsules by lexical/semantic relevance and caveat priority, select the highest-value target Canvas(es) within budget, and return a compiled context identifying which Canvas(es) were routed and why

#### Scenario: Respecting actor read scopes during workspace routing
- **WHEN** an actor with restricted Canvas read permissions invokes workspace routing compilation
- **THEN** the system SHALL consider only Canvases and Capsules the actor is authorized to read and SHALL NOT leak titles, counts, or content from unauthorized Canvases

#### Scenario: Single-canvas compilation remains backward-compatible
- **WHEN** a caller provides an explicit `canvas_id` to the compile endpoint or MCP tool
- **THEN** the system SHALL compile strictly from that Canvas and return all existing response fields (`canvas_id`, `token_budget`, `estimated_tokens`, `text`, `included_refs`, `omitted_refs`, `expansion_hints`, `warnings`)

### Requirement: Stratified token-budget allocation with caveat protection floors
The system SHALL allocate the compilation token budget across priority strata so that critical caveats, active contradictions, pinned items, and core architectural decisions are protected from being crowded out by verbose evidence or artifact nodes.

#### Scenario: Protecting caveats and decisions when large artifacts compete for budget
- **WHEN** a Canvas contains a high-relevance verbose `artifact` or `evidence` node alongside a `decision` node and an active `contradicts` or `qualifies` caveat, and the `token_budget` cannot fit all nodes
- **THEN** the compiler SHALL reserve protected budget floors for pinned nodes, active conflict/caveat nodes, and decisions before greedily filling remaining budget with lower-priority evidence or artifacts

#### Scenario: Strictly enforcing total token budget
- **WHEN** the compiler assembles any compiled frame under `token_budget`
- **THEN** the returned `estimated_tokens` SHALL NOT exceed `token_budget` (except when a single irreducible header exceeds a near-zero budget), and any skipped nodes SHALL appear in `omitted_refs`

### Requirement: Structured auditable compilation report
Every context compilation SHALL return a structured `report` explaining budget utilization, node-level inclusion/omission reasons, cross-capsule composition findings, and cache status.

#### Scenario: Inspecting per-node inclusion and omission rationale
- **WHEN** a compilation completes with both included and omitted nodes
- **THEN** the returned `report` SHALL include per-bucket token allocations (`pinned`, `caveats_and_conflicts`, `decisions_and_modules`, `capsules`, `evidence_and_artifacts`, `relations_and_hints`), per-node entries containing `node_ref`, `decision` (`included` or `omitted`), `bucket`, `tokens`, and a structured reason/score breakdown, plus any active L1/L2 composition conflicts

#### Scenario: Reporting cross-capsule composition conflicts inside compiled output
- **WHEN** a compiled Canvas has active L1 `DIAMOND_VERSION_SKEW` or L2 `CONSTRAINT_KEY_CONFLICT` findings among mounted Capsules
- **THEN** the compiled context text and `report.composition_findings` SHALL explicitly surface those conflicts so the consuming Agent is warned before acting

### Requirement: Revision-keyed incremental compilation memoization
The system SHALL memoize compiled frames keyed by Canvas revision, transitive imported Capsule versions, query, budget, and compiler configuration so repeated identical compilations avoid redundant graph scoring and rendering.

#### Scenario: Cache hit on unchanged Canvas revision
- **WHEN** a caller compiles the same Canvas with identical query, budget, focus/pin sets, and options while neither `working_rev`, view pins, nor mounted Capsule IDs have changed
- **THEN** the system SHALL return the cached compilation result with `report.cache_hit = true`

#### Scenario: Automatic invalidation after any Canvas or Capsule mutation
- **WHEN** a node, edge, view pin, or imported Capsule on the Canvas is modified (incrementing `working_rev` or altering pinned state) and the caller compiles with the same query and budget
- **THEN** the system SHALL recompute the compiled frame from the latest state and return `report.cache_hit = false`

### Requirement: Desktop Workbench Context Inspector
The desktop and web Workbench SHALL expose an interactive Context Inspector backed by the compilation endpoint so users can audit exactly what context an Agent receives for any task query and token budget.

#### Scenario: Running a live compilation preview from the Workbench
- **WHEN** a user opens the Context Inspector for the active Canvas, enters a query and token budget (or uses defaults), and triggers compilation
- **THEN** the UI SHALL display a segmented token-bucket bar showing used vs remaining budget, the list of included/omitted nodes with their attribution reasons, any expansion hints or cross-capsule conflicts, and a copyable view of the compiled prompt text

#### Scenario: Visual canvas overlay for compiled nodes
- **WHEN** the Context Inspector has an active compilation result for the current Canvas
- **THEN** the Canvas SHALL visually distinguish included nodes, budget-omitted nodes, and Capsules with active expansion hints, and clearing/closing the inspector SHALL restore normal Canvas node styling
