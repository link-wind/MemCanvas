"""Fair task materializer populating all 4 MemoryBackends with identical source knowledge."""

from __future__ import annotations

from memcanvas_eval.backends.memcanvas_backend import MemCanvasBackend
from memcanvas_eval.runtime.protocol import MemoryBackend
from memcanvas_eval.backends.filesystem_backend import FilesystemBackend
from memcanvas_eval.backends.flat_graph_backend import FlatGraphBackend

from benchmarks.scicanvas.schema import SciCompositionTask


def materialize_task(
    task: SciCompositionTask,
    backend: MemoryBackend,
    *,
    agent_id: str = "researcher",
) -> dict[str, str]:
    """Populate `backend` with identical source literature and return topic->capsule/path map."""
    if isinstance(backend, MemCanvasBackend):
        return _materialize_canvas(task, backend, agent_id)
    if isinstance(backend, FlatGraphBackend):
        return _materialize_flat_graph(task, backend, agent_id)
    if isinstance(backend, FilesystemBackend):
        return _materialize_filesystem(task, backend)
    raise TypeError(f"Unsupported backend type: {type(backend).__name__}")


def _materialize_canvas(
    task: SciCompositionTask,
    backend: MemCanvasBackend,
    agent_id: str,
) -> dict[str, str]:
    ws = backend.workspace
    capsule_by_topic: dict[str, str] = {}

    for topic in task.topics:
        cvs = ws.canvas.create_canvas(agent_id, topic.title, canvas_id=topic.topic_id)
        rev = cvs.working_rev

        for imported_tid in topic.imports_topics:
            parent_cap_id = capsule_by_topic[imported_tid]
            _, rev = ws.composition.import_capsule(
                agent_id,
                topic.topic_id,
                parent_cap_id,
                expected_rev=rev,
                node_id=f"imp_{imported_tid}",
            )

        for node_spec in topic.nodes:
            _, rev = ws.canvas.upsert_node(
                agent_id,
                topic.topic_id,
                expected_rev=rev,
                node_id=node_spec.node_id,
                kind=node_spec.kind,
                title=node_spec.title,
                content=node_spec.content,
                source_ref=node_spec.source_ref,
            )

        if backend.policy.enable_edges:
            for rel_spec in topic.relations:
                _, rev = ws.canvas.link_nodes(
                    agent_id,
                    topic.topic_id,
                    expected_rev=rev,
                    src_ref=f"{topic.topic_id}@HEAD:{rel_spec.src_id}",
                    dst_ref=f"{topic.topic_id}@HEAD:{rel_spec.dst_id}",
                    relation=rel_spec.relation,
                    rationale=rel_spec.rationale,
                )

        # Include imported capsule nodes in exported_node_ids so recursive expansion works.
        contract = topic.initial_pack_contract.model_copy(deep=True)
        for imported_tid in topic.imports_topics:
            imp_nid = f"imp_{imported_tid}"
            if imp_nid not in contract.exported_node_ids:
                contract.exported_node_ids.append(imp_nid)

        cap, _ = ws.composition.pack_canvas(
            agent_id,
            topic.topic_id,
            contract,
            expected_rev=rev,
            commit_msg=f"pack_{topic.topic_id}",
            enable_lint=backend.policy.enable_lint,
            enable_detail_index=backend.policy.enable_detail_index,
        )
        capsule_by_topic[topic.topic_id] = cap.id

    # Create target composition canvas and import requested top-level topic capsules.
    target = ws.canvas.create_canvas(agent_id, task.target_title, canvas_id=task.target_canvas_id)
    t_rev = target.working_rev
    for tid in task.target_imports:
        _, t_rev = ws.composition.import_capsule(
            agent_id,
            task.target_canvas_id,
            capsule_by_topic[tid],
            expected_rev=t_rev,
            node_id=f"imp_{tid}",
        )
    ws.canvas.upsert_node(
        agent_id,
        task.target_canvas_id,
        expected_rev=t_rev,
        node_id="task_goal",
        kind="question",
        title=task.title,
        content=task.composition_query,
    )
    return capsule_by_topic


def _materialize_flat_graph(
    task: SciCompositionTask,
    backend: FlatGraphBackend,
    agent_id: str,
) -> dict[str, str]:
    ws = backend.workspace
    gid = backend.ensure_global_canvas(agent_id)
    rev = ws.canvas.get_canvas(agent_id, gid).working_rev

    for topic in task.topics:
        for node_spec in topic.nodes:
            _, rev = ws.canvas.upsert_node(
                agent_id,
                gid,
                expected_rev=rev,
                node_id=f"{topic.topic_id}__{node_spec.node_id}",
                kind=node_spec.kind,
                title=f"[{topic.topic_id}] {node_spec.title}",
                content=node_spec.content,
                source_ref=node_spec.source_ref,
            )
        for rel_spec in topic.relations:
            _, rev = ws.canvas.link_nodes(
                agent_id,
                gid,
                expected_rev=rev,
                src_ref=f"{gid}@HEAD:{topic.topic_id}__{rel_spec.src_id}",
                dst_ref=f"{gid}@HEAD:{topic.topic_id}__{rel_spec.dst_id}",
                relation=rel_spec.relation,
                rationale=rel_spec.rationale,
            )

    ws.canvas.upsert_node(
        agent_id,
        gid,
        expected_rev=rev,
        node_id="task_goal",
        kind="question",
        title=task.title,
        content=task.composition_query,
    )
    return {t.topic_id: gid for t in task.topics}


def _paper_stem(source_ref: str, fallback_id: str) -> str:
    stem = source_ref.split("#", 1)[0].strip()
    return stem if stem else fallback_id


def _materialize_filesystem(
    task: SciCompositionTask,
    backend: FilesystemBackend,
) -> dict[str, str]:
    paths: dict[str, str] = {}
    for topic in task.topics:
        readme_path = f"topics/{topic.topic_id}/README.md"
        backend.write_markdown(readme_path, topic.initial_readme)
        paths[topic.topic_id] = readme_path

        id_to_stem = {ns.node_id: _paper_stem(ns.source_ref, ns.node_id) for ns in topic.nodes}
        rel_by_src: dict[str, list[str]] = {}
        for rel in topic.relations:
            dst_stem = id_to_stem.get(rel.dst_id, rel.dst_id)
            rel_by_src.setdefault(rel.src_id, []).append(
                f"- {rel.relation} -> {dst_stem}.md ({rel.rationale})"
            )

        for node_spec in topic.nodes:
            stem = id_to_stem[node_spec.node_id]
            rel_lines = rel_by_src.get(node_spec.node_id, [])
            rel_block = "\n\n## Relations\n" + "\n".join(rel_lines) if rel_lines else ""
            body = (
                f"# {node_spec.title}\n"
                f"- Kind: {node_spec.kind}\n"
                f"- Source: {node_spec.source_ref}\n\n"
                f"{node_spec.content}{rel_block}\n"
            )
            backend.write_markdown(f"topics/{topic.topic_id}/{stem}.md", body)
    return paths
