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
    contract_word_limit: int | None = None


@dataclass(frozen=True)
class TopicCorpus:
    topics: tuple[AuthoringTopic, ...]
    target_imports: tuple[str, ...]

    @property
    def chunks(self) -> tuple[DocChunk, ...]:
        return tuple(chunk for topic in self.topics for chunk in topic.chunks)


@dataclass(frozen=True)
class AutonomousTask(TopicCorpus):
    task_id: str
    query: str
    task_prompt: str
    ground_truth: TaskGroundTruth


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


def build_four_hop_probe(*, high_compression: bool = False) -> AutonomousTask:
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
        if high_compression:
            studies = _COMPRESSION_STUDIES[index - 1]
            reviewed_source = ("r1", "e1", "g1", "t1")[index - 1]
            for study_index, study in enumerate(studies):
                key = f"review_{study_index}"
                shuffled.append((key, study[0], _study_passage(index, study_index, study)))
                if study_index in (0, 2, 4, 6):
                    # Use the independently scoped review as a qualifier of its paired study.
                    target = reviewed_source if study_index == 0 else f"review_{study_index - 1}"
                    relations += (("qualifies", key, target),)
        rng.shuffle(shuffled)
        chunk_by_key = {}
        for seq, (key, paper_title, body) in enumerate(shuffled, 1):
            paper_id = f"P-T{index}-{seq:03d}"
            citation_ids[key] = paper_id
            if high_compression:
                passage = f"{paper_title}\n{body}"
                chunk_by_key[key] = (
                    DocChunk(
                        doc_id=paper_id, chunk_id="p1_c1", text=passage,
                        token_count=estimate_tokens(passage),
                    ),
                )
            else:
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
                contract_word_limit=145 if high_compression else None,
            )
        )
    query = (
        "Design the deployment replay for the eastern FieldGate site with burst arrivals. "
        "Choose a valid split, encoder, profile, and latency reporting protocol, and identify "
        "the relevant incompatibilities with the earlier measurements."
    )
    return AutonomousTask(
        task_id="high_compression_replay_probe" if high_compression else "four_hop_replay_probe",
        topics=tuple(topics),
        target_imports=(topics[-1].topic_id,),
        query=query,
        task_prompt=(
            f"{query}\nRespond with one JSON object with these exact keys. "
            '"split" is the benchmark version name. "encoder" is the encoder model or family '
            'name. "profile" is that encoder’s execution preset name, a separate field. '
            '"report_protocol" is the release reporting protocol name. Use canonical names only. '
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
            forbidden_negative_transfers=["Shore-v1", "Quarry4", "QMix", "Lake6", "ReleaseCard1"],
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


# Synthetic passage fixtures. Each paired study shares a setting but changes one test condition.
_COMPRESSION_STUDIES = (
    (
        ("Sequence overlap at station handoff", "Shore-v1 eastern handoff",
         "duplicate labels", "9%", "reset boundaries",
         "omit handoff windows from an independent split estimate"),
        ("Replay under uninterrupted supply", "twelve-hour steady-site replay",
         "intact labels", "97%", "single-family logging",
         "the west holdout can estimate steady-arrival recall"),
        ("Replay after a station restart", "twelve-hour steady-site replay",
         "intact labels", "71%", "restarts inside the window",
         "the steady-site result applies only to uninterrupted logs"),
        ("Block balancing over tides", "eastern survey without bursts",
         "balanced blocks", "92%", "fixed-rate arrivals",
         "stratifying by tide improves the precision of spread estimates"),
        ("Block balancing during bursts", "eastern survey without bursts",
         "balanced blocks", "58%", "flood-peak oversampling",
         "tide strata cannot be used to infer event independence"),
        ("Class agreement on raw wet-sensor files", "eastern archive label refresh",
         "agreement", "94%", "fully labeled sequences",
         "the pooled estimate applies to manually reviewed sequences"),
        ("Class agreement after missing labels", "eastern archive label refresh",
         "agreement", "63%", "partly annotated sequences",
         "report agreement separately for missing-label strata"),
        ("Wind adjustment in arrival models", "Shore-v2 clear-weather control",
         "stable residuals", "91%", "synchronized probes",
         "retain synchronization as a preprocessing requirement"),
        ("Backup calibration across the inlet", "Shore-West batch replay",
         "recoverable events", "86%", "western holdout",
         "weekly aggregate recall is useful as a calibration statistic"),
    ),
    (
        ("Quarry4 intermittent thermal stress", "Quarry4 QMix extended horizon",
         "intact transfers", "78%", "ambient above 36 C",
         "quote the headline runtime only under the documented cooling setup"),
        ("Ridge8 calibration after overnight idle", "Ridge8 RLinear on N-bank",
         "converged runs", "95%", "warm calibration",
         "use the documented warm-up when estimating numerical drift"),
        ("Ridge8 calibration after power cycling", "Ridge8 RLinear on N-bank",
         "converged runs", "68%", "cold starts",
         "the accuracy estimate from warm calibration excludes the first batch"),
        ("Quarry4 error summaries on fixed chunks", "Quarry4 standard profile",
         "bit exact values", "91%", "fixed-length chunks",
         "the observed rounding bias applies to equal-length inputs"),
        ("Quarry4 error summaries on ragged chunks", "Quarry4 standard profile",
         "bit exact values", "77%", "variable-length chunks",
         "quote a separate rounding error for mixed chunk lengths"),
        ("Lake6 buffer telemetry with uniform arrivals", "Lake6 LLinear queue instrumentation",
         "observed drops", "5%", "uniform arrival load",
         "the drop estimator can be calibrated on regular traffic"),
        ("Lake6 buffer telemetry under a burst", "Lake6 LLinear queue instrumentation",
         "observed drops", "26%", "burst sampling",
         "the uniform calibration undercounts drops at the tail of a burst"),
        ("Residuals with masked features", "Ridge8 RLinear feature audit",
         "stable coefficients", "83%", "masked auxiliary bytes",
         "exclude the masked auxiliary channel from coefficient reports"),
        ("Transfer counters for protocol debugging", "N-bank profiler diagnostics",
         "aligned counters", "85%", "trace collection only",
         "reserve trace collection for calibration away from deployment"),
    ),
    (
        ("Rev A external bridge cold boots", "FieldGate Rev A external bridge",
         "successful binds", "73%", "boot before bridge discovery",
         "bridge support requires a discovery handshake before IO"),
        ("Local event queue at default clocks", "FieldGate Rev B N-bank event queue",
         "correct order", "96%", "factory clock settings",
         "estimate reordering with the production clock configuration"),
        ("Local event queue under lab clock scaling", "FieldGate Rev B N-bank event queue",
         "correct order", "76%", "manual clock scaling",
         "factory order metrics do not cover the lab clock override"),
        ("Memory counters on isolated runs", "FieldGate resource audit",
         "readable counters", "95%", "one tenant",
         "use peak counters for a single-process memory check"),
        ("Memory counters on clustered runs", "FieldGate resource audit",
         "readable counters", "64%", "overlapping tenants",
         "single-process counters do not measure combined residency"),
        ("Bridge timeouts in dry weather", "western remote calibration site",
         "completed handshakes", "94%", "dry-weather link",
         "dry-link completion rates can be used in the western control"),
        ("Bridge timeouts after flooding", "western remote calibration site",
         "completed handshakes", "55%", "waterlogged junction",
         "dry-link rates cannot establish remote-link reliability in floods"),
        ("I/O scheduling during deployment checks", "local N-bank transfer log",
         "scheduled transfers", "87%", "fixed IRQ affinity",
         "record IRQ affinity when comparing controller diagnostics"),
        ("Recovery study with an empty backlog", "eastern Rev B maintenance restart",
         "valid checkpoints", "89%", "empty backlog",
         "maintenance recovery timing requires an empty backlog"),
    ),
    (
        ("Audit clocks after a ColdBoot transition", "ReleaseCard1 eastern H-bank report",
         "matched events", "74%", "cold-boot calibration",
         "compare H-bank timestamps only after clock alignment"),
        ("Confidence intervals on matched event clocks", "ReleaseCard2 per-event timing",
         "interval coverage", "94%", "complete local event clocks",
         "use matched events for latency confidence intervals"),
        ("Confidence intervals with missing clocks", "ReleaseCard2 per-event timing",
         "interval coverage", "62%", "missing local time metadata",
         "report missing-clock counts separately from latency intervals"),
        ("Remote timing under single-link load", "ReleaseCard3 western remote timing",
         "stable offsets", "93%", "isolated remote link",
         "the offset spread applies to the isolated western run"),
        ("Remote timing under shared-link load", "ReleaseCard3 western remote timing",
         "stable offsets", "56%", "shared remote link",
         "use a new calibration before transferring the isolated offset bound"),
        ("Export verification with complete event records", "local latency export validation",
         "reproducible rows", "98%", "complete records",
         "verify provenance over the full export"),
        ("Export verification with partial event records", "local latency export validation",
         "reproducible rows", "72%", "partial records",
         "exclude partial rows from matched-event latency estimates"),
        ("Quantile stability in the laboratory", "manual latency reporting check",
         "stable quantiles", "88%", "manually reviewed series",
         "distinguish a timing audit from an end-to-end latency claim"),
        ("Version compatibility of archived tables", "deployment report data archive",
         "interpretable rows", "90%", "metadata available",
         "keep the release version attached to any archived table"),
    ),
)


def _study_passage(topic: int, index: int, study: tuple[str, ...]) -> str:
    _, setting, metric, result, condition, conclusion = study
    sample = 62 + topic * 21 + index * 17
    repeat = 4 + (topic + index) % 7
    lead = (
        f"An independent audit of {setting} registered {sample} runs before opening the "
        f"result tables. The measured endpoint, {metric}, reached {result} under {condition}. "
        f"The protocol repeated each configuration {repeat} times and reported one value per "
        "recording rather than treating individual events as independent observations. "
    )
    designs = (
        "The follow-up recreated the original nominal setup and varied the field condition "
        "with every other parameter locked. The authors reviewed the suspect records against "
        "the initial audit log, net of duplicate reports. Differences clustered near transitions "
        "rather than spreading evenly over the replay. A sensitivity check excluded the first "
        "five records from each run and left the direction of the difference intact. ",
        "Registration assigned a site identifier before preprocessing so that several records "
        "from one run could not appear in both calibration and evaluation. The tables give the "
        "absolute value over all included runs. Two records lacked the expected metadata and "
        "were excluded from the sensitivity analysis. The pooled rates therefore describe the "
        "registered instrument pool and do not estimate the tail of a replacement instrument. ",
        "The initial comparison used paired configurations and the same event labels. The "
        "replication retained that pairing but changed the data collection condition, which "
        "exposed an interaction hidden by the aggregate result. The interval is descriptive "
        "because the sites were chosen for convenience. An operator could reproduce the estimate "
        "using the recorded configuration and a fresh set of site-aligned observations. ",
    )
    return (
        lead + designs[index % len(designs)]
        + f"The methods appendix recommends the following downstream restriction: {conclusion}. "
        "Keep the endpoint definition and tested conditions with the estimate when transferring "
        "it between reports. The audit does not recompute outcomes in the untested strata and "
        "retains individual run records so that later work can evaluate those strata separately."
    )
