## Purpose

Defines typed inter-capsule contract interfaces and three-tier cross-capsule composition validation so that Capsules act as composable semantic modules whose version skew, constraint conflicts, and implicit semantic incompatibilities are detected before corrupting agent context.

## ADDED Requirements

### Requirement: Backward-compatible extended Capsule contract interface
The system SHALL extend Capsule contracts with optional `assumptions`, `constraints`, and `dependencies` declarations while maintaining full deserialization and validation compatibility with legacy Capsules that omit these fields.

#### Scenario: Packing a Capsule with explicit assumptions, constraints, and dependencies
- **WHEN** an author packs a Canvas and supplies `assumptions` (required preconditions), `constraints` (usage limits with optional structured `domain`, `key`, and `value` anchors), and `dependencies` (referenced upstream Capsule versions) alongside `purpose` and `key_claims`
- **THEN** the persisted Capsule SHALL store all declared interface fields and validate that every referenced `source_node_ids` entry exists in the frozen Canvas snapshot

#### Scenario: Loading a legacy Capsule without new contract fields
- **WHEN** the system reads a persisted Capsule whose stored contract JSON contains only `purpose`, `key_claims`, `caveats_and_assumptions`, `open_questions`, and `exported_node_ids`
- **THEN** the system SHALL deserialize the Capsule without error and default `assumptions`, `constraints`, and `dependencies` to empty collections

#### Scenario: Auto-populating dependencies from nested Capsule nodes on pack
- **WHEN** a Canvas containing one or more active imported Capsule nodes is packed without explicitly listing them in `dependencies`
- **THEN** the system SHALL automatically record those imported Capsules in the packed Capsule's dependency list so downstream consumers can audit transitive versions

### Requirement: L1 structural and diamond dependency version-skew detection
The system SHALL run deterministic, zero-LLM L1 structural validation across all Capsules co-mounted on a Canvas and detect transitive diamond version skew whenever two mounted Capsules depend on different versions of the same upstream Canvas.

#### Scenario: Detecting diamond dependency version skew on co-mounted Capsules
- **WHEN** a Canvas mounts Capsule A (which transitively depends on `db_design@v1`) and Capsule B (which transitively depends on `db_design@v2`)
- **THEN** L1 composition validation SHALL emit a `DIAMOND_VERSION_SKEW` finding identifying both mounted Capsules, the shared upstream Canvas `db_design`, and the conflicting versions `v1` and `v2`

#### Scenario: Clean transitive diamond on matching versions
- **WHEN** a Canvas mounts Capsule A and Capsule B that both transitively depend on `db_design@v2`
- **THEN** L1 composition validation SHALL NOT emit a `DIAMOND_VERSION_SKEW` finding

#### Scenario: Rejecting containment cycles remains strictly enforced
- **WHEN** a caller attempts to import a Capsule whose transitive dependency graph points back to the target Canvas
- **THEN** the system SHALL reject the import with a containment cycle error without modifying the target Canvas

### Requirement: L2 deterministic cross-capsule constraint and assumption validation
The system SHALL run deterministic, zero-LLM L2 validation across co-mounted Capsules to detect structured constraint conflicts, stale upstream Capsule versions, and unsatisfied required assumptions.

#### Scenario: Detecting conflicting structured constraint anchors across two Capsules
- **WHEN** Capsule A declares a constraint with `domain="storage"`, `key="write_concurrency"`, `value="single_writer"` and Capsule B mounted on the same Canvas declares an assumption or constraint with `domain="storage"`, `key="write_concurrency"`, `value="concurrent_writers"`
- **THEN** L2 composition validation SHALL emit a `CONSTRAINT_KEY_CONFLICT` finding referencing both Capsule IDs, the conflicting `domain`/`key` pair, and both source descriptions

#### Scenario: Flagging outdated or superseded imported Capsules
- **WHEN** a Canvas mounts a Capsule frozen at `v1` while its source Canvas has published a newer Capsule `v2` (or an active `supersedes` edge replaces a key exported claim)
- **THEN** L2 composition validation SHALL emit a `STALE_CAPSULE_IMPORT` finding naming the mounted Capsule node, current mounted version, and latest available version

#### Scenario: Non-blocking diagnostic surfacing on import and canvas inspection
- **WHEN** a caller imports a Capsule that introduces L1 diamond skew or L2 constraint warnings (without creating a containment cycle)
- **THEN** the import SHALL succeed atomically and return the resulting `composition_findings` alongside the updated revision, and canvas diagnostics SHALL surface those findings until resolved

### Requirement: Opt-in L3 narrow semantic composition review
The system SHALL provide an explicit, opt-in L3 semantic review operation that compares only the compact contract surfaces (`constraints`, `caveats_and_assumptions`, `assumptions`, and `key_claims`) of co-mounted Capsules to detect implicit semantic conflicts not linked by explicit graph edges.

#### Scenario: Detecting implicit natural-language conflict without explicit contradicts edges
- **WHEN** a caller triggers L3 semantic composition review on a Canvas containing Capsule A ("SQLite WAL permits one active writer transaction at a time") and Capsule B ("Job scheduler assumes 8 workers commit writes concurrently without serialization") with no explicit `contradicts` edge between them
- **THEN** the system SHALL invoke the configured LLM reviewer strictly on the co-mounted contract payloads and return a `SEMANTIC_CONTRACT_CONFLICT` finding citing both Capsules, the conflicting statements, and a remediation hint

#### Scenario: Default operations incur zero LLM cost
- **WHEN** a caller performs normal node mutations, Capsule imports, canvas diagnostics, or default context compilation without explicitly enabling L3 semantic review
- **THEN** the system SHALL execute only L1 and L2 deterministic checks and SHALL NOT make any external LLM API call
