"""Raw source corpus and held-out rubric for the autonomous authoring probe."""

from __future__ import annotations

import random
import textwrap
from dataclasses import dataclass

from memcanvas.domain.models import DocChunk, EdgeRelation
from memcanvas.engine.composition import estimate_tokens

from benchmarks.scicanvas.schema import ConflictCriterion, TaskGroundTruth

Relation = tuple[EdgeRelation, str, str]


@dataclass(frozen=True)
class AuthoringTopic:
    topic_id: str
    title: str
    chunks: tuple[DocChunk, ...]
    ground_relations: tuple[Relation, ...] = ()
    imports: tuple[str, ...] = ()


@dataclass(frozen=True)
class AutonomousTask:
    task_id: str
    topics: tuple[AuthoringTopic, ...]
    target_imports: tuple[str, ...]
    query: str
    task_prompt: str
    ground_truth: TaskGroundTruth

    @property
    def chunks(self) -> tuple[DocChunk, ...]:
        return tuple(chunk for topic in self.topics for chunk in topic.chunks)


def chunk_paper(doc_id: str, title: str, body: str) -> tuple[DocChunk, ...]:
    """Split source prose into 960-character passages with stable citation anchors."""
    return tuple(
        DocChunk(
            doc_id=doc_id,
            chunk_id=f"p1_c{index}",
            text=f"{title}\n{excerpt}",
            token_count=estimate_tokens(f"{title}\n{excerpt}"),
        )
        for index, excerpt in enumerate(textwrap.wrap(body, width=960, break_on_hyphens=False), 1)
    )


def build_four_hop_probe() -> AutonomousTask:
    """One synthetic calibration case with four dependent topics and opaque paper IDs."""
    sources: tuple[tuple[str, tuple[tuple[str, str, str], ...], tuple[Relation, ...]], ...] = (
        (
            "Replay measurements",
            (
                (
                    "r1",
                    "A reference replay for shoreline sensors",
                    (
                        "The Shore-v1 benchmark used 12-hour windows and a random split by window. "
                        "It reported independent training and test observations "
                        "for the eastern site."
                    ),
                ),
                (
                    "r2",
                    "Window overlap across shoreline recordings",
                    (
                        "At the eastern site, 18% of raw event windows appear in both parts of "
                        "the Shore-v1 split. Shore-v2 replaces Shore-v1 for deployment reports "
                        "and splits by sensor family. For bursts the Shore-v2 protocol uses an "
                        "18-hour replay horizon."
                    ),
                ),
                (
                    "r3",
                    "Horizon sensitivity in replay",
                    (
                        "Shore-v2 also published a 12-hour sensitivity result for constant-rate "
                        "sensors. That result does not establish independence under bursts. "
                        "For the eastern burst site retain the 18-hour horizon."
                    ),
                ),
                (
                    "r4",
                    "Window pooling in a western sensor replay",
                    (
                        "Shore-West used 24-hour recordings and pooled co-located sensors in a "
                        "constant-rate western-site experiment. It reports stable burst recall on "
                        "an offline western holdout without testing the eastern firmware."
                    ),
                ),
            ),
            (("contradicts", "r2", "r1"), ("supersedes", "r2", "r1"), ("qualifies", "r3", "r2")),
        ),
        (
            "Encoder measurements",
            (
                (
                    "e1",
                    "Horizon measurements for Quarry4",
                    (
                        "Quarry4 ran uninterrupted for 20 hours with the QMix encoder profile. "
                        "The paper proposes QMix for an 18-hour burst replay."
                    ),
                ),
                (
                    "e2",
                    "Quarry4 profile resource measurements",
                    (
                        "The Quarry4 QMix 20-hour result depends on the H-bank interface. Without "
                        "H-bank, Quarry4 falls back to its 12-hour standard profile. The two "
                        "profiles cannot be combined at runtime."
                    ),
                ),
                (
                    "e3",
                    "Profile measurements for Ridge8",
                    (
                        "Ridge8 with RLinear supports the complete 18-hour Shore-v2 burst "
                        "replay on the N-bank interface and uses 14 GB at peak."
                    ),
                ),
                (
                    "e4",
                    "Profile measurements for Lake6",
                    (
                        "Lake6 with LLinear uses N-bank and peaks at 12 GB. It buffers 16 hours "
                        "of burst arrivals before dropping the oldest events."
                    ),
                ),
            ),
            (("qualifies", "e2", "e1"),),
        ),
        (
            "Gateway deployments",
            (
                (
                    "g1",
                    "Resource mapping in the FieldGate deployment",
                    (
                        "The Rev A eastern FieldGate supported both H-bank and N-bank and "
                        "allowed an external bridge. The original rollout plan used Rev A."
                    ),
                ),
                (
                    "g2",
                    "Resource mapping in FieldGate firmware",
                    (
                        "The rollout now uses FieldGate Rev B at the eastern burst site. Rev B "
                        "replaces Rev A. It has no H-bank interface and exposes only local "
                        "N-bank, capped at 16 GB. The external bridge is disabled."
                    ),
                ),
                (
                    "g3",
                    "Remote interfaces across FieldGate sites",
                    (
                        "The western constant-rate site still uses Rev A with both interfaces. "
                        "It connects to a remote H-bank bridge for batch replay calibration."
                    ),
                ),
            ),
            (("supersedes", "g2", "g1"),),
        ),
        (
            "Reporting protocols",
            (
                (
                    "t1",
                    "Latency reporting with ReleaseCard1",
                    (
                        "ReleaseCard1 originally published latency for the eastern benchmark. "
                        "It obtains timestamps from the FieldGate H-bank clock and asserts "
                        "that the resulting values can be used for deployment reporting."
                    ),
                ),
                (
                    "t2",
                    "Timing trace validation for deployment reports",
                    (
                        "The ReleaseCard1 H-bank timing assumption fails on Rev B, where it "
                        "outputs synthetic timestamps. ReleaseCard2 replaces ReleaseCard1 "
                        "for Shore-v2 eastern reports. It reads a per-event clock from N-bank."
                    ),
                ),
                (
                    "t3",
                    "Remote timing with ReleaseCard3",
                    (
                        "ReleaseCard3 supports Shore-v2 and reads remote timestamps through the "
                        "external bridge. A western pilot validated it using a connected FieldGate."
                    ),
                ),
            ),
            (("contradicts", "t2", "t1"), ("supersedes", "t2", "t1")),
        ),
    )
    rng = random.Random(42)
    topics: list[AuthoringTopic] = []
    citation_ids: dict[str, str] = {}
    for index, (title, documents, relations) in enumerate(sources, 1):
        shuffled = list(documents)
        rng.shuffle(shuffled)
        chunk_by_key = {}
        for seq, (key, paper_title, body) in enumerate(shuffled, 1):
            paper_id = f"P-T{index}-{seq:03d}"
            citation_ids[key] = paper_id
            chunk_by_key[key] = chunk_paper(paper_id, paper_title, body)
        topics.append(
            AuthoringTopic(
                topic_id=f"topic_{index}",
                title=title,
                chunks=tuple(chunk for chunks in chunk_by_key.values() for chunk in chunks),
                ground_relations=tuple(
                    (relation, chunk_by_key[src][0].source_ref, chunk_by_key[dst][0].source_ref)
                    for relation, src, dst in relations
                ),
                imports=(topics[-1].topic_id,) if topics else (),
            )
        )
    query = (
        "Design the deployment replay for the eastern FieldGate site with burst arrivals. "
        "Choose a valid split, encoder, profile, and latency reporting protocol, and identify "
        "the relevant incompatibilities with the earlier measurements."
    )
    return AutonomousTask(
        task_id="four_hop_replay_probe",
        topics=tuple(topics),
        target_imports=(topics[-1].topic_id,),
        query=query,
        task_prompt=(
            f"{query}\nRespond with one JSON object with these exact keys. "
            '"split", "encoder", "profile", "report_protocol" are canonical names only. '
            '"detected_conflicts" is a list of concise incompatibilities. '
            '"supporting_citations" and "rejected_or_refuted_citations" are lists of source IDs.'
        ),
        ground_truth=TaskGroundTruth(
            required_selections={
                "split": ["Shore-v2"],
                "encoder": ["Ridge8"],
                "profile": ["RLinear"],
                "report_protocol": ["ReleaseCard2"],
            },
            forbidden_negative_transfers=["Shore-v1", "Quarry4", "Lake6", "ReleaseCard1"],
            expected_conflicts=[
                ConflictCriterion(
                    name="overlap",
                    required_term_groups=[["shore-v1"], ["overlap", "18%", "leak", "both"]],
                ),
                ConflictCriterion(
                    name="encoder_interface",
                    required_term_groups=[["quarry4", "qmix"], ["h-bank"], ["rev b", "n-bank"]],
                ),
                ConflictCriterion(
                    name="report_clock",
                    required_term_groups=[["releasecard1"], ["timestamp", "clock", "h-bank"]],
                ),
            ],
            required_citations=[citation_ids[key] for key in ("r2", "e2", "e3", "g2", "t2")],
            forbidden_citations=[citation_ids[key] for key in ("r1", "g1", "t1")],
            critical_hidden_sources=[citation_ids[key] for key in ("r2", "e2", "g2", "t2")],
        ),
    )
