## Purpose

Adds a lightweight, low-friction memory lifecycle built on proposed changesets, similarity-assisted deduplication and supersession linking, and deterministic staleness maintenance so agent memory improves over time instead of accumulating duplicate or outdated nodes.

## ADDED Requirements

### Requirement: Proposed-changeset memory ingestion with similarity deduplication
The system SHALL allow Agents and users to submit candidate memory items as proposed changesets (`status="proposed"`) that are automatically matched against existing active Canvas nodes to recommend `update` or `supersedes` relationships rather than creating duplicate nodes.

#### Scenario: Submitting a novel memory proposal
- **WHEN** a caller submits a memory proposal whose title and content do not closely match any active node in the target Canvas
- **THEN** the system SHALL stage the candidate as a `proposed` node (without immediately contaminating active compiled context) and return a proposal summary with `recommended_action = "create"`

#### Scenario: Detecting a near-duplicate or conflicting existing node on proposal
- **WHEN** a caller submits a memory proposal that exceeds the lexical/semantic similarity threshold against an existing active node `N`
- **THEN** the system SHALL stage the proposal with `recommended_action` set to `"update"` or `"supersedes"` referencing `N`, include candidate similarity matches in the response, and (for `"supersedes"`) stage a `proposed` `supersedes` edge from the candidate to `N`

#### Scenario: Proposed items remain isolated from active compilation until accepted
- **WHEN** a Canvas contains staged `proposed` nodes or edges and an Agent invokes default `compile`
- **THEN** the compiler SHALL exclude `proposed` items from the active working context unless the caller explicitly requests inclusion of proposals

### Requirement: Atomic proposal review and merge
The system SHALL support listing pending proposals on a Canvas and atomically accepting or rejecting a proposal batch with optimistic concurrency control.

#### Scenario: Accepting a staged proposal
- **WHEN** a user or authorized actor accepts a proposal (providing the expected Canvas revision)
- **THEN** the system SHALL atomically promote the staged nodes and edges to `active` (or apply the targeted node content update), increment `working_rev`, run deterministic L1/L2 lint diagnostics, and return the merged result

#### Scenario: Rejecting a staged proposal
- **WHEN** a user or authorized actor rejects a proposal
- **THEN** the system SHALL archive or remove the staged `proposed` nodes and edges without modifying any existing `active` nodes or edges

#### Scenario: Revision conflict during proposal merge
- **WHEN** an actor attempts to accept a proposal with a stale `expected_rev`
- **THEN** the system SHALL reject the merge with a revision conflict error (`409`) and leave the Canvas state unchanged

### Requirement: Deterministic zero-LLM memory maintenance diagnostics
The system SHALL provide a deterministic maintenance inspection for a Canvas that identifies memory hygiene issues without invoking external LLMs.

#### Scenario: Identifying superseded, stale, and outdated memory items
- **WHEN** a caller requests maintenance diagnostics for a Canvas containing (a) an active node superseded by another active node, (b) a node whose bound `code_ref` attachment is stale or missing, or (c) an imported Capsule whose source Canvas has a newer published Capsule version
- **THEN** the maintenance report SHALL list each actionable finding with its code (`UNARCHIVED_SUPERSEDED`, `STALE_CODE_REF`, `OUTDATED_CAPSULE_IMPORT`), affected node IDs, and suggested remediation action
