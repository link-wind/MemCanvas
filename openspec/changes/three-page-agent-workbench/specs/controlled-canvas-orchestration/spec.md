## Purpose

Provides user-approved, human-gated batch execution over explicitly selected Canvas nodes with reversed dependency ordering, decoupled run-artifact-to-proposal memory writeback, and interactive impact-driven re-dispatch.

## ADDED Requirements

### Requirement: Frozen user-confirmed execution plans over explicit node selection
The system SHALL separate executable orchestration plans from the raw semantic Canvas graph. Users (optionally assisted by a Coordinator agent drafting an unexecuted proposal) SHALL explicitly select target Canvas nodes and review a frozen execution plan before execution begins. Suggested ordering SHALL reverse `depends_on` edges so upstream prerequisites execute before dependents, while `implements` and non-dependency semantic edges SHALL serve only as context and acceptance references.

#### Scenario: Reverse dependency ordering schedules prerequisites before consumers
- **WHEN** a user selects Canvas nodes where `Frontend --depends_on--> API` and `API --depends_on--> Database` to build an execution plan
- **THEN** the generated plan orders `Database` first, `API` second, and `Frontend` third, and freezes that node and dependency set upon confirmation

#### Scenario: Mid-plan Canvas edits flag staleness without mutating frozen plan topology
- **WHEN** the user edits the Canvas while a frozen execution plan is active
- **THEN** the plan marks affected items as stale for user review and does not silently add or remove nodes from the running plan

### Requirement: Human verification gates for dependent downstream nodes
In a batch execution plan, independent nodes with satisfied prerequisites SHALL be eligible for concurrent execution up to configured concurrency limits, while any node with an upstream dependency SHALL remain gated until the user explicitly verifies and accepts the upstream node's outcome (including merging upstream code when downstream coding runs depend on it). Reaching a step limit or process exit SHALL NOT automatically satisfy a verification gate.

#### Scenario: Independent branches run in parallel while downstream nodes wait for human acceptance
- **WHEN** a plan contains two independent prerequisite nodes A and B and a downstream node C depending on A
- **THEN** A and B may run concurrently, failure or rejection of A blocks only C while B completes normally, and C starts only after the user explicitly marks A verified

### Requirement: Decoupled run artifacts and opt-in MemoryProposal writeback
Parallel agent runs SHALL persist their findings, summaries, and suggested architecture updates as run-level artifacts rather than immediately mutating Canvas `working_nodes` or advancing `working_rev`. Formal `MemoryProposal` changesets SHALL be created only when the user triggers memory writeback, and Git merge state SHALL be tracked separately from SQLite proposal acceptance so partial progress ("code merged, memory pending") remains explicit and recoverable.

#### Scenario: Concurrent workers finish without triggering Canvas revision conflicts
- **WHEN** three parallel agent runs finish simultaneously on the same Canvas
- **THEN** all three runs persist their structured artifacts cleanly without colliding on Canvas `working_rev`, and the user can selectively promote each run's summary into a `MemoryProposal` and review it with layered checks (diff/tests for code, baseline hash/review for nodes, L1/L2 validation for Capsules)

### Requirement: Interactive impact-driven re-dispatch without automatic storms
When an upstream node or bound code file changes, the system SHALL use graph and AST impact analysis (`trace_impact`) to present a selectable list of affected downstream nodes for user confirmation rather than automatically launching recursive agent runs.

#### Scenario: Impact analysis proposes selectable re-dispatch targets
- **WHEN** a user modifies an upstream decision or module node and invokes impact review
- **THEN** the workbench displays the affected downstream nodes with impact reasons and allows the user to check specific nodes to dispatch into a new execution plan or session
