"""Wire projections for git responses."""

from typing import Literal, NotRequired, TypedDict

from .workspace import RepoDirtyFile


class RepoEntryNodesItem(TypedDict):
    node_id: str
    canvas_id: str
    title: str


class RepoEntry(TypedDict):
    path: str
    node_ids: list[str]
    nodes: list[RepoEntryNodesItem]
    drift_status: Literal["ok", "stale", "missing"]


class RepoFileNodesItem(TypedDict):
    node_id: str
    canvas_id: str
    title: str


class RepoFile(TypedDict):
    path: str
    node_ids: list[str]
    nodes: list[RepoFileNodesItem]
    drift_status: Literal["ok", "stale", "missing"]
    content: str
    uri: str


class GitStatusBranchCommitsItem(TypedDict):
    status: str
    path: str
    old_path: NotRequired[str]


class GitStatus(TypedDict):
    bound: bool
    is_git_repo: bool
    checkout_id: NotRequired[str | None]
    repo_identity: NotRequired[str | None]
    branch: str
    base_sha: NotRequired[str | None]
    head_sha: NotRequired[str | None]
    clean: bool
    ahead: int
    behind: int
    staged: list[RepoDirtyFile]
    unstaged: list[RepoDirtyFile]
    untracked: list[RepoDirtyFile]
    branch_commits: NotRequired[list[GitStatusBranchCommitsItem]]


class GitDiff(TypedDict):
    total_lines: NotRequired[int]
    diff: str
    truncated: bool
    is_git_repo: bool
    checkout_id: NotRequired[str | None]
    base_sha: NotRequired[str | None]
    head_sha: NotRequired[str | None]
    compare: NotRequired[Literal["working", "staged", "unstaged", "untracked", "branch"]]
    compare_from: NotRequired[str | None]
    compare_to: NotRequired[str | None]
    file_kind: NotRequired[
        Literal["text", "binary", "oversized", "deleted", "renamed", "untracked"]
    ]
    old_path: NotRequired[str | None]
    new_path: NotRequired[str | None]
    reason: NotRequired[str | None]
    content_fingerprint: NotRequired[str]
    committed_files: NotRequired[list[str]]
    uncommitted_files: NotRequired[list[str]]


class CheckoutPreflightReasonsItem(TypedDict):
    code: str
    message: str
    files: NotRequired[list[str]]


class CheckoutPreflight(TypedDict):
    checkout_id: str
    branch_name: str
    target_branch: str
    base_sha: str
    source_sha: str | None
    target_sha: str | None
    parent_checkout_id: NotRequired[str | None]
    origin_sha: NotRequired[str | None]
    candidate_verified: bool
    diverged: bool
    clean_merge_preview: bool
    can_fast_forward: bool
    reasons: list[CheckoutPreflightReasonsItem]
    next_steps: list[str]


class RepoFiles(TypedDict):
    bound: bool
    files: list[RepoEntry]


class GitBranches(TypedDict):
    bound: bool
    is_git_repo: bool
    branches: list[str]
    current: str | None
    detached: bool
    head_sha: str | None
    dirty: bool
    dirty_count: int
