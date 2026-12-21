"""Read-only context selection and deterministic validation shared by manual and model drafts."""
from graphlib import CycleError, TopologicalSorter
from pathlib import PurePosixPath
from typing import Literal

from memcanvas.domain.errors import InvalidReferenceError, MemCanvasError
from memcanvas.domain.models import NodeRef
from memcanvas.engine.repo_sync import inspect_repo_files
from pydantic import AliasChoices, BaseModel, Field, field_validator

from memcanvas_server.coding.adapters import CodingAgentId, get_coding_adapter
from memcanvas_server.coding.driver import get_dialect, list_dialects

from .ambient import project_memory
from .cli_draft import Planner, planner_scope
from .handoff import baseline, digest, redact
from .node_hash import content_hash


class Strict(BaseModel,extra="forbid",strict=True,str_strip_whitespace=True):
    pass

class Reference(Strict):
    kind:Literal["node","file","bot"]=Field(validation_alias=AliasChoices("kind","type"))
    path:str|None=None
    node_id:str|None=None
    bot_id:str|None=None
    canvas_id:str|None=None
    version:int|str|None=None
    ref:str|None=None

class Item(Strict):
    item_key:str=Field(pattern=r"^[\w.-]{1,64}$",validation_alias=AliasChoices("item_key","key"))
    prompt:str=Field(min_length=1,max_length=16000)
    title:str=""
    role:str=""
    depends_on:list[str]=Field(default_factory=list,validation_alias=AliasChoices(
        "depends_on","depends_on_item_keys","depends_on_item_ids"))
    node_refs:list[str|dict]=[]
    executor:CodingAgentId=Field("codex", validation_alias=AliasChoices("executor","coding_agent"))
    reasoning_effort:str|None=None
    transport:Literal["auto","app-server","stream-json"]="auto"
    provider:str=""
    model:str=""
    max_steps:int=Field(32,ge=1,le=256)
    execution_location:str="direct"
    permission_mode:str="read-only"
    allowed_scope:list[str]|dict=[]
    hard_path_isolation:bool=Field(False,validation_alias=AliasChoices(
        "hard_path_isolation","requires_hard_isolation","require_hard_path_isolation"))
    inputs:list[str]|dict=[]
    acceptance_criteria:list[str]=[]
    expected_handoff:list[str]|dict=[]

class CreateTask(Strict):
    goal:str=Field(min_length=1,max_length=16000)
    title:str=""
    bot_id:str|None=None
    source_session_id:str|None=None
    references:list[Reference]=Field(default_factory=list,max_length=32)
    items:list[Item]=Field(default_factory=list,max_length=64)
    max_concurrency:int=Field(2,ge=1,le=16)

class EditDraft(Strict):
    action:Literal["save","edit","revise","reject","cancel"]="save"
    title:str|None=None
    goal:str|None=Field(None,min_length=1,max_length=16000)
    items:list[Item]|None=Field(None,max_length=64)
    max_concurrency:int|None=Field(None,ge=1,le=16)
    expected_revision:int|None=None
    references:list[Reference]|None=Field(None,max_length=32)

class ProposedItem(Item):
    """Allow a single prose description from a model, never coerce control fields."""

    # The planner cannot choose the route. The host overwrites this before validation.
    executor: str = "codex"

    @field_validator("expected_handoff", "acceptance_criteria", "inputs", mode="before")
    @classmethod
    def single_description(cls, value):
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return value


class Proposal(Strict):
    items:list[ProposedItem]=Field(min_length=1,max_length=64)
    max_concurrency:int=Field(2,ge=1,le=16)
    title:str=""

class Model(Strict):
    reasoning_effort:str|None=None
    model:str=""
    coding_agent:Planner
    context_digest:str|None=None

def task_transport(name):
    preferred = get_dialect(name).capabilities.transports[0]
    return "auto" if preferred == "stream-json" else preferred


def capabilities(state):
    common=dict(mid_run_input=False,hard_path_isolation=False,scope="advisory")
    result={}
    overrides=state.coding_preferences().cli_overrides
    for name in list_dialects():
        adapter=get_coding_adapter(name,overrides)
        try:
            executable=adapter.executable()
        except (MemCanvasError,OSError):
            executable=[]
        perms=list(adapter.supported_permissions("stream-json"))
        result[name]=dict(**common,available=bool(executable),worktree=True,
            read_only="read-only" in perms,
            write=any(p!="read-only" for p in perms),
            supported_permissions=perms,
            model_override=adapter.supports_model_override,command_digest=digest(executable),
            notes=adapter.permission_notes)
        if adapter.capabilities.transports[0] != "stream-json":
            result[name].update(default_transport=adapter.capabilities.transports[0],
                                transports=list(adapter.capabilities.transports))
    return result

def node_data(ws,cid,value):
    if isinstance(value,dict):
        if set(value)-{"node_id","canvas_id","version","hash","ref","kind"}:
            raise InvalidReferenceError("Invalid node reference")
        value=value.get("ref") or NodeRef(canvas_id=value.get("canvas_id") or cid,
            node_id=value.get("node_id"),version=value.get("version")).to_uri()
    ref=NodeRef.parse(value) if "@" in value else NodeRef(canvas_id=cid,node_id=value)
    if ref.canvas_id!=cid and not ref.is_immutable:
        raise InvalidReferenceError("Cross-canvas references require a snapshot version")
    ws.scope.require("human",ref.canvas_id,"read")
    node=ws.store.resolve_node_ref(ref.to_uri())
    if node.status!="active" or not ws.store.accepted_source(node):
        raise InvalidReferenceError("Inactive node")
    return dict(ref=ref.to_uri(),hash=content_hash(node),title=redact(node.title),
                summary=redact(node.content)[:1024])

def authorization(state,task):
    ws=state.workspace
    cid=task["canvas_id"]
    ws.scope.require("human",cid,"read")
    def bot(key):
        row=ws.coordination.one("SELECT id,name,role FROM workbench_bots WHERE id=? "
                               "AND canvas_id=? AND archived=0",key,cid)
        if not row:
            raise InvalidReferenceError("Unavailable bot")
        return row
    result=dict(canvas_id=cid,bot=bot(task["bot_id"]),nodes=[],files=[],bots=[],
                references=task["references"],excluded=["session_logs","unselected_files",
                "unselected_nodes","unauthorized_canvases"])
    for ref in task["references"]:
        kind=ref["kind"]
        if kind!="node" and (ref.get("canvas_id") or cid)!=cid:
            raise InvalidReferenceError("Cross-canvas sources require a versioned node")
        if kind=="node":
            try:
                entry=node_data(ws,cid,{k:v for k,v in ref.items() if v is not None})
            except ValueError as exc:
                raise InvalidReferenceError("Invalid node reference") from exc
            result["nodes"].append(entry)
        elif kind=="bot":
            result["bots"].append(bot(ref.get("bot_id")))
        else:
            path=ref.get("path")
            if not path or any(p.startswith(".env") or p.endswith((".pem",".key"))
                               for p in path.split("/")):
                raise InvalidReferenceError("Unavailable file")
            text=inspect_repo_files(ws,state.project_dir,cid,path)["content"]
            if ref.get("version") and ref["version"]!=digest(text):
                raise InvalidReferenceError("File version changed")
            result["files"].append(dict(path=path,version=digest(text),summary=redact(text)[:1024]))
    return result

def preview(state,task,model):
    auth=authorization(state,task)
    base=baseline(state.project_dir)
    scope=planner_scope(state, model.coding_agent, model.model)
    result=dict(task_id=task["id"],draft_revision=task["active_draft_revision"],
        draft_status=state.workspace.coordination.draft(task)["status"],
        authorization_scope=auth,model_processing_scope=scope,
        capabilities=capabilities(state),base_sha=base["base_sha"],dirty_repo=bool(base["dirty"]),
        working_rev=state.workspace.store.get_canvas(task["canvas_id"]).working_rev,
        context_summary=dict(goal=task["goal"],nodes=auth["nodes"],files=auth["files"],
                             bots=auth["bots"],coordinator=auth["bot"]))
    cid = task["canvas_id"]
    bound = [NodeRef.parse(row["ref"]) for row in auth["nodes"]]
    hits, rules = project_memory(state.workspace, state.project_dir, cid, task["goal"],
                                [r.node_id for r in bound if r.canvas_id == cid and not r.is_immutable])
    if hits:
        auth["project_memory"] = rules
        auth["memory_hits"] = hits
        auth["excluded"].remove("unselected_nodes")
        auth["excluded"].append("unmatched_nodes")
        result["context_summary"]["memory_hits"] = hits
        result["context_summary"]["project_memory"] = rules
    return dict(result,context_digest=digest(result))

def scope_paths(item):
    scope=item["allowed_scope"]
    if isinstance(scope,dict):
        scope=scope.get("paths",scope.get("write_paths",[]))
    if not isinstance(scope,list) or not all(isinstance(s,str) for s in scope):
        return [".."]
    return [PurePosixPath(p.split("*")[0]).as_posix() for p in scope] or ["."]

def overlaps(a,b):
    for x in map(PurePosixPath,scope_paths(a)):
        for y in map(PurePosixPath,scope_paths(b)):
            if x.is_relative_to(y) or y.is_relative_to(x):
                return True
    return False

def validate_draft(state,task,items,limit,base,scope):
    ws=state.workspace
    cid=task["canvas_id"]
    rev=ws.store.get_canvas(cid).working_rev
    auth=authorization(state,task)
    auth.update(baseline=base,item_nodes={},executors={},models={})
    caps=capabilities(state)
    errors=[]
    warnings=["dirty_repo"] if base["dirty"] else []
    graph={i["item_key"]:i["depends_on"] for i in items}
    if len(graph)!=len(items):
        errors.append(dict(code="duplicate_item_key"))
    if not items:
        errors.append(dict(code="empty_plan"))
    writers=[]
    for item in items:
        key=item["item_key"]
        def error(code,k=key,**kwargs):
            errors.append(dict(code=code,item_key=k,**kwargs))
        for dep in graph[key]:
            if dep not in graph:
                error("unknown_dependency",dependency=dep)
        name=item["executor"]
        cap=caps.get(name,{})
        driver = get_dialect(name) if name in caps else None
        if item.get("transport","auto") != "auto" and (
            not driver or item["transport"] not in driver.capabilities.transports
        ):
            error("capability_mismatch", transport=item["transport"])
        auth["executors"][name]=cap
        if not cap.get("available"):
            error("executor_unavailable",executor=name)
        if not base["base_sha"] and not (
            driver and driver.capabilities.folder_read_only
            and item["permission_mode"] == "read-only"
            and item["execution_location"] == "direct"
        ):
            error("git_required")
        elif item["model"] and not cap.get("model_override"):
            error("model_override_unsupported")
        allowed=item["allowed_scope"]
        if item["hard_path_isolation"] or isinstance(allowed,dict) and (
            allowed.get("hard") or allowed.get("hard_path_isolation") or
            allowed.get("mode") in ("hard","enforced") or allowed.get("enforced")):
            error("hard_path_isolation_unsupported")
        if any(p.startswith("/") or ".." in p.split("/") for p in scope_paths(item)):
            error("unauthorized_scope")
        loc=item["execution_location"]
        perm=item["permission_mode"]
        supported_perms=cap.get("supported_permissions",["read-only"])
        if loc not in ("direct","worktree"):
            error("capability_mismatch",location=loc)
        if loc=="worktree":
            if not cap.get("worktree"):
                error("capability_mismatch",location=loc)
            if not base["base_sha"]:
                error("git_required")
        if perm!="read-only":
            writers.append(item)
            if not cap.get("write") or perm not in supported_perms:
                error("capability_mismatch",permission_mode=perm)
        else:
            if not cap.get("read_only"):
                error("capability_mismatch",permission_mode=perm)
        for ref in item["node_refs"]:
            try:
                node=node_data(ws,cid,ref)
                if isinstance(ref,dict) and ref.get("hash",node["hash"])!=node["hash"]:
                    raise ValueError
                if NodeRef.parse(node["ref"]).canvas_id!=cid and node not in auth["nodes"]:
                    raise ValueError
                auth["item_nodes"].setdefault(key,[]).append(node)
            except (ValueError,MemCanvasError):
                error("stale_node_ref",ref=ref)
    try:
        ancestors={}
        for key in TopologicalSorter(graph).static_order():
            parents=graph.get(key,[])
            ancestors[key]=set(parents).union(*(ancestors[p] for p in parents))
        for index,a in enumerate(writers):
            for b in writers[:index]:
                x,y=a["item_key"],b["item_key"]
                if x not in ancestors[y] and y not in ancestors[x]:
                    if overlaps(a,b):
                        errors.append(dict(code="overlapping_write_scope",items=[x,y]))
                    if a["execution_location"]=="direct" and b["execution_location"]=="direct":
                        errors.append(dict(code="parallel_direct_write_conflict",items=[x,y]))
    except CycleError as exc:
        errors.append(dict(code="dependency_cycle",cycle=exc.args[1]))
    ready=[] if errors else [k for k,v in graph.items() if not v][:limit]
    data=dict(title=task["title"],goal=task["goal"],items=items,max_concurrency=limit,
        authorization=auth,model_scope=scope,frozen_rev=rev,base_sha=base["base_sha"],
        dirty_repo=bool(base["dirty"]))
    return dict(**data,plan_digest=digest(data),errors=errors,warnings=warnings,
        ready_batch_item_keys=ready,queued_item_keys=[k for k in graph if k not in ready])
