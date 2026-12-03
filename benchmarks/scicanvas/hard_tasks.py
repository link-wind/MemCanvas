"""Synthetic SciCanvas composition problems with source-scoped near misses."""

from __future__ import annotations

import random
from dataclasses import dataclass

from memcanvas.domain.models import DocChunk, EdgeRelation
from memcanvas.engine.composition import estimate_tokens

from benchmarks.scicanvas.autonomous import AuthoringTopic, AutonomousTask
from benchmarks.scicanvas.schema import ConflictCriterion, TaskGroundTruth


@dataclass(frozen=True)
class Module:
    title: str
    earlier: tuple[str, str]
    boundary: tuple[str, str]
    relation: EdgeRelation = "qualifies"
    imports: tuple[int, ...] | None = None


@dataclass(frozen=True)
class Case:
    name: str
    subject: str
    question: str
    modules: tuple[Module, ...]
    selections: dict[str, str]
    conflicts: dict[str, tuple[str, ...]]
    negative_choices: tuple[str, ...] = ()
    required_earlier: tuple[int, ...] = ()


_CASES = (
    Case(
        "tidal_threshold",
        "eastern breakwater acoustic alarms",
        "Select an eastern breakwater alarm controller during the spring gradient. The approved "
        "metric may require a correction. Return the controller, its conservative corrected "
        "p95 in milliseconds, and the governing service bulletin.",
        (
            Module("Hydrophone survey", (
                "Acoustic profile by buoy channel",
                "The western neap survey measured constant temperature. Spring gradient drift "
                "was outside the sampling frame.",
            ), (
                "Temperature gradient at the eastern breakwater",
                "The eastern site is classified G3 in spring. G3 requires adding 7 ms of "
                "hydrophone alignment uncertainty to reported firmware timing.",
            )),
            Module("Latency metrology", (
                "Alarm latency by steady-state load",
                "Vendor sheets report post-filter processing p95. The proposal treated this "
                "number as directly comparable to end-to-end response.",
            ), (
                "Spring alarm end-to-end metric",
                "For G3 use post-filter processing p95, add 5 ms for the validated filter "
                "and then add the alignment uncertainty. The increments are fixed margins.",
            )),
            Module("Controller trials", (
                "Boreal alarm controller comparison",
                "Controllers tested in G3 were Oriel-A and Oriel-B. Their post-filter "
                "processing p95 values were 21 ms and 25 ms respectively.",
            ), (
                "Controller certification for unattended service",
                "For unattended deployment, Oriel-A cannot certify cold-start operation. "
                "Oriel-B retains certification without changing its reported p95.",
            )),
            Module("Port acceptance", (
                "Service bulletin Coast-R4",
                "Coast-R4 allowed a 45 ms processing p95 based on attended operation. "
                "It did not specify end-to-end validation.",
            ), (
                "Service bulletin Coast-R5",
                "Coast-R5 replaces Coast-R4 for the eastern unattended alarm. The bound "
                "is 38 ms on conservative end-to-end p95.",
            ), "supersedes"),
        ),
        {"controller": "Oriel-B", "corrected_p95_ms": "37", "bulletin": "Coast-R5"},
        {"cold_start": ("Oriel-A", "cold-start|cold start|unattended"),
         "metric": ("filter", "alignment")},
        ("Oriel-A", "Coast-R4"),
        required_earlier=(2,),
    ),
    Case(
        "freight_reversal",
        "refrigerated freight on route Lattice",
        "Choose whether to adopt Nacre on route Lattice. Name the eligible population stratum "
        "and the signed risk change in percentage points for that stratum (new minus control).",
        (
            Module("Cohort definitions", (
                "Refrigerated freight annual cohort",
                "The pooled Lattice report treats all trucks as comparable when classifying "
                "dwell events.",
            ), (
                "Cohort eligibility through winter",
                "Lattice is a winter deployment. Only the electrically heated truck stratum "
                "matches its dispatch conditions. Ambient trucks do not transfer.",
            )),
            Module("Intervention outcomes", (
                "Nacre dispatch evaluation at depot scale",
                "Pooling heated and ambient vehicles yielded 6% dwell risk on Nacre versus "
                "9% on control, with assignment proportions varying by stratum.",
            ), (
                "Dwell events by heated status",
                "For electrically heated trucks with equal observation windows, Nacre "
                "had dwell risk of 13% and control 11%. For ambient trucks it was 3% vs 8%.",
            )),
            Module("Trial adoption criteria", (
                "Industry guidance for expedited dispatch",
                "The summer advisory allows pilot uptake based on favorable pooled dwell risk.",
            ), (
                "Winter decision rule for Lattice",
                "The new Lattice rule supersedes the summer advisory. Adopt an intervention "
                "only when its eligible stratum has strictly lower dwell risk than control.",
            ), "supersedes"),
        ),
        {"adopt_nacre": "no", "population": "electrically heated", "change_pp": "+2"},
        {"reversal": ("pooled|pooling|aggregate", "heated", "higher|13|increase")},
        ("ambient",),
    ),
    Case(
        "route_compatibility",
        "Feldspar aerial survey in reserve K",
        "Select the flight processing chain that can be deployed in reserve K. Report the "
        "camera family, firmware, map codec, and retention policy.",
        (
            Module("Sensor calibration", (
                "All-season map calibration",
                "Gannet-2 and Gannet-3 both passed visible-light tests with a cap on blur.",
            ), (
                "Reserve K dawn calibration",
                "For polarized dawn scenes in reserve K, Gannet-2 fails the color calibration. "
                "Gannet-3 alone passed and has firmware Tern-1 and Tern-2 available.",
            )),
            Module("Firmware certification", (
                "Tern firmware default configuration",
                "Tern-1 records polarized scenes as a raw trace. It offers a compact mapping demo.",
            ), (
                "Polarization timestamps on Gannet-3",
                "The raw trace from Tern-1 loses alternating timestamps. Tern-2 provides "
                "the synchronized Stave stream required by polarized dawn calibration.",
            ), "contradicts"),
            Module("Mapping codecs", (
                "Rill and Ford codec compatibility",
                "Rill-Lite accepts Stave at 8:1 when each scene is exported separately.",
            ), (
                "Reserve K mosaic reproduction",
                "The validation requires a contiguous Stave mosaic. Rill-Lite resets the "
                "origin between tiles. Ford-4 preserves the origin at 6:1.",
            )),
            Module("Data handling", (
                "Map retention handbook for visiting teams",
                "The default Gannet landscape policy is Remote-30 for synchronized drafts.",
            ), (
                "Protected mosaic retention",
                "The protected mosaic schedule replaces the visitor handbook in reserve K. "
                "Ford-4 assets must use Local-7. The 6:1 resolution is accepted.",
            ), "supersedes"),
        ),
        {"camera": "Gannet-3", "firmware": "Tern-2", "codec": "Ford-4", "policy": "Local-7"},
        {"timing": ("Tern-1", "timestamp"), "mosaic": ("Rill-Lite", "origin|tile")},
        ("Gannet-2", "Tern-1", "Rill-Lite", "Remote-30"),
    ),
    Case(
        "censored_materials",
        "Marl composite fatigue lot certification",
        "Give the conservative number of specimens across both Marl batches that are known to "
        "survive to 40 cycles, whether lot R6 passes certification, and the applicable counting "
        "rule. Do not extrapolate from censored runs.",
        (
            Module("Bench log allocation", (
                "Recorded Marl runs at the bench",
                "Forty specimens were started, half in each batch. The dashboard marked "
                "every run without a failure flag as surviving.",
            ), (
                "Sensor loss in Marl fatigue bench logs",
                "At cycle 40 unflagged observations include stopped sensors. Batch A has 5 "
                "early stops and batch B has 4. Those stopped records have unknown outcomes.",
            )),
            Module("Fatigue failures", (
                "Full-horizon fatigue failure counts",
                "At 60 cycles 8 A specimens and 6 B specimens had failed outside stopped runs.",
            ), (
                "40-cycle table by batch",
                "By cycle 40 there were 6 recorded failures in A and 3 in B. These failures "
                "are disjoint from the early stops. All other records reached cycle 40.",
            )),
            Module("Marl lot certification protocol", (
                "Docket R5 survival reporting",
                "The old Docket R5 used Assumed-Survival and counted unknown runs as successes.",
            ), (
                "Docket R6 minimum-certainty policy",
                "Docket R6 replaces R5 and uses Confirmed-Only: count complete runs without "
                "failure by cycle 40. The lot passes at 24 confirmed survivors out of 40.",
            ), "supersedes"),
        ),
        {"survivors": "22", "certifies": "no", "counting_rule": "Confirmed-Only"},
        {"censoring": ("stop|censor", "unknown|unconfirmed|cannot count")},
        ("Assumed-Survival",),
        required_earlier=(0,),
    ),
    Case(
        "observatory_versions",
        "quartz observatory exposure archive at cutoff",
        "At the close of March 18, select the Quartz release, applicable clock correction "
        "in milliseconds, and quality mask. The cutoff uses publication and effective dates.",
        (
            Module("Archive release timings", (
                "Quartz v1 public archive",
                "Quartz-1 published March 01 and was effective immediately for normal exposures.",
            ), (
                "Quartz replacement dates",
                "Quartz-2 published March 14 and became effective March 16. Quartz-3 "
                "published March 17 but activates March 21. Versions replace older releases "
                "only at activation.",
            ), "supersedes"),
            Module("Time-base mappings", (
                "Quartz clock correction in the initial release",
                "Quartz-1 used an 8 ms correction at all exposures.",
            ), (
                "Quartz-2 incremental time correction",
                "Quartz-2 applies a 5 ms correction to night exposure clocks and 8 ms to "
                "dawn calibration clocks. Quartz-3 intends a single 2 ms correction.",
            )),
            Module("Exposure archive inspections", (
                "Quartz exposure label conventions",
                "The generic Quartz feed classifies rotating telescope operation as dawn.",
            ), (
                "Closed-shutter windows in archived Quartz feeds",
                "The March 18 observation batch rotates the dome with the shutter closed "
                "before switching to science capture. Its archive class is night.",
            ), "contradicts"),
            Module("Reproducibility mask registry", (
                "Standard visualization mask",
                "Mask DaySilver covers dawn exposures from any Quartz archive release.",
            ), (
                "Frozen reporting masks",
                "For night, the approved Quartz-2 mask for March 16–20 is NightCedar. "
                "NightSpruce starts with Quartz-3 and changes the valid exposure grid.",
            )),
        ),
        {"release": "Quartz-2", "correction_ms": "5", "mask": "NightCedar"},
        {"activation": ("Quartz-3", "March 21|not effective|activat"),
         "exposure": ("night", "dawn|shutter")},
        ("Quartz-3", "Quartz-1", "DaySilver", "NightSpruce"),
    ),
    Case(
        "drainage_join",
        "drainage audit across Alder and Silt legs",
        "Pick a joint drainage model for both legs in the field phase. Report the model, "
        "sum of upper residual bounds across legs, and the validation schedule.",
        (
            Module("Disturbance regime", (
                "Drainage survey while drying",
                "Drainage thresholds from the pooled dry-season survey were used by the "
                "Alder and Silt branches in initial proposals.",
            ), (
                "Field infiltration classification",
                "The field phase is flooded, so both branches must use flooded upper "
                "residuals. Dry-season residuals only apply to the laboratory phase.",
            )),
            Module("Alder branch fits", (
                "Alder dry-season residual table",
                "Alder dry upper residual bounds for Silver and Bronze were 2 and 3 units.",
            ), (
                "Alder flooded residual bounds",
                "In flooded runs Alder bounds are 4 for Silver and 7 for Bronze.",
            ), imports=(0,)),
            Module("Silt branch fits", (
                "Silt dry-season residual table",
                "Silt dry upper residual bounds were 3 for Silver and 2 for Bronze.",
            ), (
                "Silt flooded residual bounds",
                "In flooded runs Silt bounds are 9 for Silver and 5 for Bronze.",
            ), imports=(0,)),
            Module("Joint validation", (
                "Independent drainage validation rules",
                "Earlier recommendations chose one solver per branch and merged models "
                "using the Refit-1 validation schedule.",
            ), (
                "Uniform field binding validation",
                "The field audit requires one shared solver and sums flooded upper bounds. "
                "The total cannot exceed 12 units. The validated shared schedule is Joint-4.",
            ), imports=(1, 2)),
        ),
        {"model": "Bronze", "upper_total": "12", "schedule": "Joint-4"},
        {"joint_bound": ("Silver", "13|exceed|9"),
         "scope": ("dry", "flood|laboratory")},
        ("Silver", "Refit-1"),
    ),
    Case(
        "battery_equivalence",
        "laboratory relay battery lifetime equivalence",
        "State whether the Eider cell is equivalent, the governing margin in minutes, and "
        "the upper interval endpoint in minutes. Use the aged pack population.",
        (
            Module("Population reference", (
                "New pack calibration set",
                "New packs at 25 C permit a symmetric equivalence margin of 30 minutes.",
            ), (
                "Aged relay equivalence specification",
                "An aged-pack deployment uses a symmetric margin of 12 minutes. This "
                "stratum is qualified separately and cannot use the new-pack margin.",
            )),
            Module("Eider interval estimates", (
                "Mean P1 lifetime by cell",
                "The Eider minus control difference for aged packs was 0.08 hours.",
            ), (
                "Interval for paired aged pack runs",
                "For aged packs the 90% interval is [-0.14, 0.23] hours. New packs "
                "produced [-0.10, 0.16] hours. Use the interval matching the stratum.",
            )),
            Module("Equivalence decision policy", (
                "Legacy screen by point estimate",
                "The engineering screen required the absolute mean difference to be within "
                "the margin. It was used before paired data were available.",
            ), (
                "Interval inclusion for release",
                "The engineering screen is superseded. Require both endpoints strictly within "
                "the margin, using 60 minutes per hour and comparing with no rounding.",
            ), "supersedes"),
        ),
        {"equivalent": "no", "margin_minutes": "12", "upper_endpoint_minutes": "13.8"},
        {"estimate": ("point|mean", "interval"), "age": ("aged", "new|30")},
    ),
    Case(
        "sound_label_mapping",
        "harbor sound classifier dictionary migration",
        "Give the current target label, precision as a percent to one decimal, the denominator "
        "count, and the audit split identifier for a call detector after migration.",
        (
            Module("Call label ontology", (
                "Legacy harbor dictionary",
                "The label Dusk represented biological calls in the older dictionary.",
            ), (
                "Migrated label semantics",
                "In dictionary Rime-3, Dusk is an equipment whistle and Aster is the sole "
                "biological call label. Archived Dusk metrics describe a different label map.",
            ), "supersedes"),
            Module("Confusion counts in Rime-3", (
                "Predictions in merged audit folds",
                "Across all folds there were 30 true positive and 6 false positive "
                "Aster predictions.",
            ), (
                "Rime-3 stratum counts",
                "Among remote-buoy recordings there were 18 true positive, 6 false positive "
                "and 2 false negative Aster predictions. Bench recordings account for the "
                "remaining detections in the merged report.",
            )),
            Module("Audited sampling", (
                "Early Rime documentation",
                "Split Wharf-1 includes bench and remote-buoy series. It was used for calibration.",
            ), (
                "External buoy holdout",
                "Split Wharf-2 is the remote-buoy holdout and replaces Wharf-1 for the "
                "release audit. The audit selects recorded events in that holdout only.",
            ), "supersedes"),
            Module("Metric formula for alarms", (
                "Aster recall comparison",
                "The old headline measured recovery of annotated calls, i.e. recall.",
            ), (
                "False alarms metric for acceptance",
                "The release uses per-alert precision, true positives divided by all predicted "
                "positive events. Do not include missed annotated calls in the denominator.",
            )),
        ),
        {"label": "Aster", "precision_pct": "75.0", "denominator": "24", "split": "Wharf-2"},
        {"label_map": ("Dusk", "whistle|equipment|legacy"),
         "folds": ("Wharf-1|merged|pooled", "remote|holdout|bench")},
        ("Dusk", "Wharf-1"),
    ),
    Case(
        "agronomy_cost",
        "terrace irrigation choice in Verdigris",
        "Choose the deployable Verdigris scheduling plan. Report its target-population water "
        "saving in percent to one decimal and its worst monthly service cost in credits.",
        (
            Module("Terrace area census", (
                "Verdigris trial field allocation",
                "The trial design allocated equal area to peat and clay.",
            ), (
                "Current Verdigris deployment census",
                "Deployment uses area weights 75% clay and 25% peat. The policy defines "
                "water saving as the weighted mean of percentage savings by area.",
            )),
            Module("Scheduling field trial", (
                "Water-saving headline in the equal-area trial",
                "Rush was reported at 12% and Reed at 11% in the pilot.",
            ), (
                "Soil-specific savings table",
                "Rush saves 8% in clay and 16% in peat. Reed saves 12% in clay and "
                "10% in peat. Both plans have nonnegative effects.",
            )),
            Module("Cost envelope", (
                "Monthly cost projections under standard monitoring",
                "The base incurred cost is 7 credits for Rush and 9 credits for Reed.",
            ), (
                "Monitoring surcharge",
                "Worst-case costs include mandatory soil monitoring. Add 5 credits for Rush "
                "and 1 for Reed. These surcharges are independent of area share.",
            )),
            Module("Deployment authorization", (
                "Verdigris pilot thresholds",
                "Trial continuation required at least 10% water saving and a base cost "
                "under 11 credits.",
            ), (
                "Deployment threshold memorandum",
                "Use weighted savings of at least 11% and total worst-case costs of no "
                "more than 10 credits. These replace the trial thresholds for procurement.",
            ), "supersedes"),
        ),
        {"plan": "Reed", "saving_pct": "11.5", "monthly_cost": "10"},
        {"weight": ("equal|trial", "75|area|deployment"),
         "surcharge": ("Rush", "12 credits|surcharge|monitoring")},
        ("Rush",),
        required_earlier=(2,),
    ),
    Case(
        "microscopy_dedup",
        "alloy micrograph particle counting",
        "Compute the final number of distinct valid islands in the complete scan, identify "
        "the approved stitching profile, and determine whether the 46-island minimum is met.",
        (
            Module("Island imaging grid", (
                "Counts by independent tile",
                "Mosaic left and right tiles recorded 28 and 29 marked islands. At acquisition "
                "time overlap identity and edge validity were unreviewed.",
            ), (
                "Mosaic overlap identity assessment",
                "Exactly 8 marks on the left and 8 on the right are pairwise views of the "
                "same 8 physical islands. Subtract 8 once to deduplicate the tiles.",
            )),
            Module("Validity mask", (
                "Unreviewed border classification",
                "An initial reviewer assumed every overlap mark was valid and assigned "
                "low contrast artifacts only to singly visible islands.",
            ), (
                "Island adjudication under revised contrast mask",
                "Four distinct objects after deduplication fail the contrast threshold, "
                "including one overlapping object. Remove four once after the deduplication.",
            ), "contradicts"),
            Module("Registration methods and cutover", (
                "Legacy stitching profile",
                "Mica-R1 masks tiles before stitching, which alters the match count when a "
                "defective object occurs in overlap.",
            ), (
                "Stitching update for complete scans",
                "Mica-R2 supersedes Mica-R1 and uses deduplication before the validity "
                "mask. Apply the 46 valid island minimum after both stages.",
            ), "supersedes"),
        ),
        {"distinct_valid": "45", "profile": "Mica-R2", "meets_minimum": "no"},
        {"order": ("Mica-R1|legacy", "before|overlap", "mask|dedup")},
        ("Mica-R1",),
        required_earlier=(0,),
    ),
    Case(
        "compressor_interval",
        "Frost vane compressor cold testing",
        "Decide if Frost can operate in cold certificated service. Report the inclusive "
        "minimum and maximum allowable speed in rpm across every applicable constraint.",
        (
            Module("Lubrication in cold tests", (
                "Lubricant window during warm start",
                "The warm startup lubricant range is 2700 to 4300 rpm.",
            ), (
                "Sustained lubricant window for cold service",
                "The cold certified inclusive lubricant window is 3100 through 3800 rpm.",
            )),
            Module("Mechanical resonance", (
                "Mean-case vane oscillations",
                "Averaging factory trials gave a safe range from 2950 to 3750 rpm.",
            ), (
                "Upper-confidence resonance window",
                "The applicable cold upper-confidence resonance limits are 3250 and "
                "3550 rpm inclusive. Outside that window harmonics exceed the threshold.",
            )),
            Module("Electrical interlock", (
                "Legacy cold service electrical constraints",
                "The older controller allowed 3200 through 3900 rpm in cold service.",
            ), (
                "Cold service fuse revision",
                "The fuse revision replaces the legacy range with an inclusive 3450–3650 "
                "rpm range. A common inclusive range across all cold constraints is required.",
            ), "supersedes"),
        ),
        {"operable": "yes", "minimum_rpm": "3450", "maximum_rpm": "3550"},
        {"warming": ("warm", "cold"), "resonance": ("resonance|harmonic", "3550|upper-confidence")},
    ),
    Case(
        "calibration_counterfactual",
        "Granite transit sensor intervention estimates",
        "Report the corrected success-rate change in percentage points (intervened minus "
        "control), the approved estimator, and whether it passes a 4-point threshold.",
        (
            Module("Trial groups", (
                "Granite response cohort average across modes",
                "The gross success rate change from the intervention was +8 percentage points.",
            ), (
                "Granite response cohort by recording mode",
                "For live-service mode the intervention difference was +7 points. In "
                "offline mode it was +12. The deployment population is live-service only.",
            )),
            Module("Negative control analysis", (
                "Reference outcome from a frozen placebo",
                "The initial frozen-placebo test reported a stable logger under standard settings.",
            ), (
                "Parallel drift on a frozen live-service channel",
                "A placebo channel immune to the treatment showed a +5 point arm difference "
                "in live-service mode. This is attributed to common logging drift. Offline "
                "placebo drift was +1 point.",
            )),
            Module("Bias correction estimator", (
                "Initial Trial-Direct estimator",
                "Trial-Direct uses the post-intervention difference without accounting for drift.",
            ), (
                "Paired-Delta estimator in biased logging settings",
                "Use Paired-Delta when the negative-control analysis reveals logger drift. "
                "Subtract the signed placebo difference from the matched-mode treatment diff.",
            )),
            Module("Release decision", (
                "Outcome release criterion from exploratory analysis",
                "The exploratory recommendation considered a positive gross change sufficient.",
            ), (
                "Granite release decision under calibration",
                "The current release requires an increase of at least 4 percentage points "
                "on the corrected live-service estimate. A gross increase is not sufficient.",
            ), "supersedes"),
        ),
        {"corrected_change_pp": "+2", "estimator": "Paired-Delta", "passes": "no"},
        {"bias": ("placebo|negative control", "subtract|drift"),
         "mode": ("offline|gross", "live-service|live service")},
        ("Trial-Direct",),
    ),
)

_ANALYSIS_DESIGNS = (
    "fixed-condition calibration",
    "cross-site replication",
    "event-level sensitivity",
    "blind labeling audit",
    "aggregate stability comparison",
    "operator concordance test",
    "retrospective timing correction",
    "held-out instrument comparison",
    "split-size sensitivity",
    "paired control study",
)
_NONMATCHING_SETTINGS = (
    "a dry laboratory reference using a manually fixed input clock",
    "a neighboring archive run with the pre-revision rules",
    "a sandboxed pilot that uses an emulated rather than physical observation path",
    "validation of a different instrument family before a firmware cutover",
    "a pooled descriptive study without separate measurements for the deployment stratum",
    "a reference bench with an extra storage channel and re-labelled outcomes",
    "an unregistered sensitivity run in the complementary operating stratum",
    "a previous season sampled with weekly aggregations instead of matched observations",
    "an instrument-matching exercise using deliberately incomplete inputs",
    "a pilot using synthetic faults and a replacement control group",
)


def _background(subject: str, module: Module, index: int) -> tuple[str, str]:
    design = _ANALYSIS_DESIGNS[index % len(_ANALYSIS_DESIGNS)]
    setting = _NONMATCHING_SETTINGS[index // len(_ANALYSIS_DESIGNS)]
    outcomes = (
        f"A comparator section reproduces the reference result verbatim. {module.earlier[1]} "
        "It was carried forward in the notes for comparison, with no new observation in the "
        "deployed setting.",
        f"The {73 + index} instruments reported into {3 + index % 5} site clusters. The "
        "pooled score changed after exclusions, and the report gives neither matched-stratum "
        "counts nor row-level results for the active protocol.",
        "The sample selection was conditioned on complete apparatus logs. Changing this "
        "selection changed the ranking, so the authors recommend recalibration before "
        "applying the results to field tasks with different observation paths.",
        f"The historical comparison cites {module.earlier[0]}. It checks sensitivity to a "
        "reference configuration and cannot establish compliance with subsequent revisions.",
    )
    return (
        f"{subject.capitalize()}: {module.title.lower()} {design}",
        f"The {design} on {subject} evaluated {module.title.lower()} using {setting}. "
        f"The appendix lists {61 + index * 3} records at {89 + index % 13}% endpoint coverage. "
        + outcomes[index % len(outcomes)],
    )


def _build(case: Case, *, seed: int, papers: int) -> AutonomousTask:
    rng = random.Random(f"{case.name}:{seed}")
    paper_ids = rng.sample(range(0x100000000), papers)
    serials = rng.sample(range(1000, 10000), papers)
    ids = iter(f"P-{key:08X}-{serial}" for key, serial in zip(paper_ids, serials, strict=True))
    topics = []
    required, hidden = [], []
    distractors, remainder = divmod(papers - 2 * len(case.modules), len(case.modules))

    for i, module in enumerate(case.modules):
        earlier, boundary = next(ids), next(ids)
        records = [(earlier, *module.earlier), (boundary, *module.boundary)]
        num_distractors = distractors + int(i < remainder)
        for j in rng.sample(range(100), num_distractors):
            records.append((next(ids), *_background(case.subject, module, j)))
        rng.shuffle(records)
        chunks = tuple(
            DocChunk(doc_id=paper_id, chunk_id="p1_c1", text=f"{title}\n{body}",
                     token_count=estimate_tokens(f"{title}\n{body}"))
            for paper_id, title, body in records
        )
        # Each boundary study is necessary; in several topics its result qualifies an earlier table.
        required.append(boundary)
        if i in case.required_earlier:
            required.append(earlier)
        hidden.append(boundary)
        parents = module.imports if module.imports is not None else ((i - 1,) if i else ())
        topics.append(AuthoringTopic(
            topic_id=f"topic_{i + 1}",
            title=module.title,
            chunks=chunks,
            ground_relations=((module.relation, f"{boundary}#p1_c1", f"{earlier}#p1_c1"),),
            imports=tuple(f"topic_{parent + 1}" for parent in parents),
        ))

    keys = ", ".join(f'"{key}"' for key in case.selections)
    return AutonomousTask(
        task_id=case.name,
        topics=tuple(topics),
        target_imports=(topics[-1].topic_id,),
        query=case.question,
        task_prompt=(
            f"{case.question}\n"
            f"Return a JSON object with these choice fields as strings: {keys}. "
            "Use exact names or numbers as requested (no units in numeric fields). "
            'Also include "detected_conflicts" (one concise statement per incompatible or '
            'superseded finding), "supporting_citations" (paper IDs for each determining premise), '
            'and "rejected_or_refuted_citations" (paper IDs you explicitly reject).'
        ),
        ground_truth=TaskGroundTruth(
            required_selections={key: [value] for key, value in case.selections.items()},
            forbidden_negative_transfers=list(case.negative_choices),
            expected_conflicts=[
                ConflictCriterion(
                    name=name,
                    required_term_groups=[group.split("|") for group in terms],
                )
                for name, terms in case.conflicts.items()
            ],
            required_citations=required,
            critical_hidden_sources=hidden,
            strict_selections=True,
            minimum_citation_recall=1,
            valid_citations=[chunk.doc_id for topic in topics for chunk in topic.chunks],
        ),
    )


def build_hard_tasks(*, seed: int = 42, papers_per_task: int = 72) -> tuple[AutonomousTask, ...]:
    """Generate all 12 cases. Seeds shuffle opaque paper IDs and near-miss studies."""
    if not 60 <= papers_per_task <= 150:
        raise ValueError("SciCanvas-Hard requires between 60 and 150 papers per task.")
    return tuple(_build(case, seed=seed, papers=papers_per_task) for case in _CASES)
