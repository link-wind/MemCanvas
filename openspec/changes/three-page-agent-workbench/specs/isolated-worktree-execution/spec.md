## Purpose

Separates coding execution location from permission mode to enable controlled parallel Git worktree runs with isolated diff attribution, guarded cleanup, and strictly preflighted fast-forward merges.

## ADDED Requirements

### Requirement: Orthogonal execution location and permission controls
The system SHALL model coding execution location (`direct` or `worktree`) independently from permission mode (`read-only`, `ask`, or `auto`). Direct-checkout write executions SHALL preserve single-writer repository locking so working-tree diff attribution remains unambiguous, while managed `worktree` executions SHALL run concurrently in isolated directories persisted as managed execution checkouts.

#### Scenario: Two concurrent worktree runs modify the same file without colliding
- **WHEN** two coding sessions start concurrently in `worktree` mode against the same bound repository and edit overlapping source files
- **THEN** each run executes in its own isolated checkout and branch, produces an independent diff, and leaves the bound main working tree untouched

#### Scenario: Concurrent direct-checkout coding writes remain serialized
- **WHEN** a coding run is active in `direct` write mode on the bound repository and a second `direct` write run is requested
- **THEN** the server rejects the second `direct` write run with an active-lock conflict error

### Requirement: Checkout-scoped diff and candidate-drift isolation
Coding execution diff capture, task-packet reference resolution, and post-run drift analysis SHALL execute against the run's assigned checkout rather than assuming the main working tree. Unmerged `worktree` executions SHALL surface candidate drift and affected-node hints without overwriting `code_ref` SHA-256 fingerprints on the main Canvas.

#### Scenario: Unmerged worktree run does not mutate main Canvas fingerprints
- **WHEN** a coding agent edits a `code_ref`-tracked file inside an isolated `worktree` checkout and finishes without merging
- **THEN** the run reports its worktree diff and candidate impacted nodes, while the main Canvas node's recorded `code_ref` fingerprint remains unchanged until changes land in the bound repository

### Requirement: Guarded worktree cleanup and fast-forward-only merge
The system SHALL restrict worktree merge and discard actions exclusively to server-registered managed checkouts belonging to the active workspace. Merge SHALL perform a non-destructive preflight (`git merge-tree` and target cleanliness/SHA re-verification) and SHALL succeed only when the worktree branch has committed changes that fast-forward cleanly onto a clean target branch; complex conflict resolution, rebase, and squash SHALL be rejected with an actionable diagnostic while preserving the worktree intact. Discard SHALL refuse to delete a worktree with uncommitted edits unless explicitly forced by the user.

#### Scenario: Clean committed fast-forward merge succeeds and unlocks post-merge drift check
- **WHEN** a managed worktree contains committed changes that fast-forward cleanly onto a clean target branch and the user invokes merge
- **THEN** the target branch advances cleanly, the checkout state transitions to merged, and the system reports refreshed drift status for the bound repository

#### Scenario: Dirty target branch or uncommitted worktree edits block merge non-destructively
- **WHEN** the user requests merge while the bound main working tree has uncommitted edits or the worktree contains uncommitted modifications
- **THEN** the server rejects the merge with a structured reason and preserves both the main working tree and the worktree checkout untouched

#### Scenario: Guarded discard protects unreviewed uncommitted work
- **WHEN** a user requests standard discard on a managed worktree containing uncommitted changes without explicit force confirmation
- **THEN** the server refuses deletion and reports the uncommitted file summary so no work is silently destroyed
