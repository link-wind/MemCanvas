"""Held-out factual constraints transcribed from the primary papers.

Evidence anchors are resolved against the ingested PDF text, never handed to a backend.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    key: str
    arxiv_id: str
    anchor: str
    accepted: tuple[str, ...]


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    kind: str
    question: str
    criteria: tuple[Criterion, ...]


TASKS = (
    TaskSpec("organizing_memory", "comparison",
        "Compare MemGPT and A-Mem on the mechanism that organizes their memory. "
        "Name MemGPT's mechanism (memgpt) and A-Mem's note-taking method (amem).",
        (
            Criterion("memgpt", "2310.08560", "virtual context management",
                      ("virtual context management",)),
            Criterion("amem", "2502.12110", "Zettelkasten",
                      ("Zettelkasten", "Zettelkasten method")),
        )),
    TaskSpec("hierarchical_retrieval", "synthesis",
        "Compare building intermediate summaries in RAPTOR and GraphRAG. "
        "What does RAPTOR cluster (raptor_unit) and what does GraphRAG group "
        "before generating community summaries (graphrag_unit)?",
        (
            Criterion("raptor_unit", "2401.18059", "clustering, and summarizing chunks of text",
                      ("chunks of text", "text chunks", "chunks")),
            Criterion("graphrag_unit", "2404.16130", "groups of closely related entities",
                      ("entities", "closely related entities", "graph entities")),
        )),
    TaskSpec("context_evaluation", "limitation",
        "To assess a long-context model that passes a single-needle test, identify the "
        "position where Lost in the Middle reports degradation (position), the RULER task "
        "category that follows chains (tracing), and the average length threshold in "
        "the benchmark that extends evaluation beyond earlier 10K-token suites (threshold). "
        "Give the threshold in tokens.",
        (
            Criterion("position", "2307.03172", "middle of long contexts",
                      ("middle", "middle of the context", "middle of long contexts")),
            Criterion("tracing", "2404.06654", "multi-hop tracing", ("multi-hop tracing",)),
            Criterion("threshold", "2402.13718", "data length surpassing 100K tokens",
                      ("100000", "100,000", "100k", "100k tokens", "100,000 tokens")),
        )),
    TaskSpec("orchestration_and_failure", "synthesis",
        "A team wants evidence about memory placement and about failure diagnosis. "
        "Name the placement LEGOMem associates with decomposition and delegation "
        "(placement), its evaluation benchmark (benchmark), and the MAST category that "
        "covers agents failing to align with each other (failure_category).",
        (
            Criterion("placement", "2510.04851", "orchestrator memory is critical",
                      ("orchestrator", "orchestrator memory")),
            Criterion("benchmark", "2510.04851", "OfficeBench benchmark", ("OfficeBench",)),
            Criterion("failure_category", "2503.13657", "inter-agent misalignment",
                      ("inter-agent misalignment",)),
        )),
    TaskSpec("longitudinal_vs_browser", "limitation",
        "Choose evidence for two evaluation gaps. Which of LongMemEval's named abilities "
        "tests changing facts (ability)? What held-out setting still challenges "
        "fine-tuned WebLINX models (held_out_setting)?",
        (
            Criterion("ability", "2410.10813", "knowledge updates", ("knowledge updates",)),
            Criterion("held_out_setting", "2402.05930", "generalize to unseen websites",
                      ("unseen websites", "navigation on unseen websites")),
        )),
    TaskSpec("memory_abstractions", "comparison",
        "Contrast what PlugMem and A-Mem store as abstractions. Identify PlugMem's knowledge "
        "type that encodes what to do (knowledge_type) and A-Mem's natural-language "
        "note attribute other than keywords and tags (note_attribute).",
        (
            Criterion("knowledge_type", "2603.03296", "prescriptive knowledge",
                      ("prescriptive", "prescriptive knowledge")),
            Criterion("note_attribute", "2502.12110", "contextual descriptions, keywords, and tags",
                      ("context", "contextual descriptions", "contextual description")),
        )),
    TaskSpec("authoring_and_reuse", "comparison",
        "Compare the source of reusable knowledge units. Who creates and curates Knoll's "
        "custom modules (knoll_author), and what does LEGOMem decompose to produce its "
        "reusable units (lego_input)?",
        (
            Criterion("knoll_author", "2505.19335", "end-users can create, curate",
                      ("end users", "users")),
            Criterion("lego_input", "2510.04851", "decomposes past task trajectories",
                      ("past task trajectories", "task trajectories", "prior task trajectories")),
        )),
    TaskSpec("memory_benchmark_scope", "limitation",
        "A reviewer wants to avoid treating Mem0 and Zep's respective evaluation figures "
        "as directly comparable. Name the conversation benchmark used for Mem0's six-baseline "
        "comparison (mem0_dataset) and the benchmark in which Zep reported a result "
        "of 94.8% against MemGPT (zep_dataset).",
        (
            Criterion("mem0_dataset", "2504.19413", "evaluations on the LOCOMO benchmark",
                      ("LoCoMo",)),
            Criterion("zep_dataset", "2501.13956", "Deep Memory Retrieval (DMR) benchmark",
                      ("Deep Memory Retrieval", "DMR", "Deep Memory Retrieval (DMR)")),
        )),
    TaskSpec("feedback_timing", "comparison",
        "Compare reasoning across attempts and within attempts. Name Reflexion's storage for "
        "feedback between trials (buffer) and the two units interleaved by ReAct (interleaved).",
        (
            Criterion("buffer", "2303.11366", "episodic memory buffer",
                      ("episodic memory buffer", "episodic memory")),
            Criterion("interleaved", "2210.03629", "reasoning traces and task-specific actions",
                      ("reasoning traces and task-specific actions", "reasoning traces and actions",
                       "reasoning and actions")),
        )),
    TaskSpec("dense_retrieval_signals", "limitation",
        "A dense retriever must be selected when relevance labels are unavailable. "
        "Name DPR's supervised encoder architecture (architecture). What intermediate "
        "artifact in HyDE can contain false details before grounding (artifact)?",
        (
            Criterion("architecture", "2004.04906", "dualencoder framework",
                      ("dual encoder", "dual-encoder framework", "dual encoder architecture")),
            Criterion("artifact", "2212.10496", "hypothetical document",
                      ("hypothetical document", "generated hypothetical document")),
        )),
    TaskSpec("adaptive_retrieval", "comparison",
        "Compare the control signals in Self-RAG and CRAG. Give the special tokens Self-RAG "
        "uses for retrieval and self-critique (tokens), and the CRAG component that assigns "
        "confidence to retrieved documents (component).",
        (
            Criterion("tokens", "2310.11511", "called reflection tokens", ("reflection tokens",)),
            Criterion("component", "2401.15884", "retrieval evaluator is designed",
                      ("retrieval evaluator", "lightweight retrieval evaluator")),
        )),
    TaskSpec("rag_conditioning_and_budget", "limitation",
        "Distinguish original RAG's more flexible formulation and Atlas's data budget. "
        "At what granularity can original RAG switch retrieved passages (granularity)? "
        "How many training examples accompanied Atlas's reported Natural Questions result "
        "above 42% (examples)?",
        (
            Criterion("granularity", "2005.11401", "use different passages per token",
                      ("per token", "token", "token level", "RAG-Token")),
            Criterion("examples", "2208.03299", "using only 64 examples",
                      ("64", "64 examples", "64 training examples")),
        )),
    TaskSpec("bounded_attention_and_extension", "comparison",
        "Identify how the two designs extend the usable input. What does Infini-attention "
        "add to the vanilla attention mechanism (addition)? What does Position Interpolation "
        "linearly down-scale (object)?",
        (
            Criterion("addition", "2404.07143", "a compressive memory",
                      ("compressive memory", "a compressive memory")),
            Criterion("object", "2306.15595", "position indices to match",
                      ("position indices", "input position indices")),
        )),
    TaskSpec("window_size_is_not_utilization", "limitation",
        "A team is comparing an expanded window with retrieval augmentation. In Retrieval "
        "Meets Long Context, what context size does the simple retrieval-augmented condition "
        "use when compared to a fine-tuned 16K window (rag_size)? Which non-QA task in "
        "Lost in the Middle isolates use of supplied information (diagnostic)?",
        (
            Criterion("rag_size", "2310.03025", "4K context window using simple retrieval",
                      ("4K", "4K tokens", "4096", "4,096 tokens")),
            Criterion("diagnostic", "2307.03172", "key-value retrieval", ("key-value retrieval",)),
        )),
    TaskSpec("coordination_protocol", "comparison",
        "Compare the interaction offered by the multiagent debate paper with AutoGen. "
        "What is the debate protocol's intended shared output (debate_outcome), and "
        "which default mechanism allows AutoGen agents to continue a conversation "
        "upon receiving a message (autogen_mechanism)?",
        (
            Criterion("debate_outcome", "2305.14325", "common final answer",
                      ("common final answer", "consensus answer", "shared final answer")),
            Criterion("autogen_mechanism", "2308.08155", "agent auto-reply mechanism",
                      ("agent auto-reply mechanism", "auto-reply mechanism", "auto-reply")),
        )),
    TaskSpec("software_task_transfer", "synthesis",
        "When evaluating transfer from ChatDev to SWE-bench, distinguish ChatDev's "
        "coordination device for what to communicate (coordination) and the programming "
        "language of the source repositories in the original SWE-bench (language).",
        (
            Criterion("coordination", "2307.07924", "via chat chain", ("chat chain",)),
            Criterion("language", "2310.06770", "Python repositories", ("Python",)),
        )),
    TaskSpec("evidence_annotations", "comparison",
        "Contrast explicit support supervision and reference-free evaluation. What "
        "annotation does HotpotQA supply to explain predictions (annotation), and which "
        "framework evaluates RAG pipelines without reference answers (framework)?",
        (
            Criterion("annotation", "1809.09600", "sentence-level supporting facts",
                      ("sentence-level supporting facts", "supporting facts at sentence level")),
            Criterion("framework", "2309.15217", "reference-free evaluation",
                      ("Ragas",)),
        )),
    TaskSpec("agent_workflow_scope", "limitation",
        "Name the problem domain addressed by LEGOMem (lego_domain) and the kind of "
        "production JarvisHub targets (jarvis_domain). The domains establish where the "
        "papers provide evidence, rather than a ranking of their systems.",
        (
            Criterion("lego_domain", "2510.04851", "workflow automation",
                      ("workflow automation", "multi-agent workflow automation")),
            Criterion("jarvis_domain", "2607.23588", "long-horizon multimodal production",
                      ("multimodal production", "long-horizon multimodal production",
                       "multimodal creative production")),
        )),
)
