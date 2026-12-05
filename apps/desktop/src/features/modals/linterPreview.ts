import type { CapsuleContract, EdgeModel, LintWarning, NodeModel } from "../../api/types";

export interface LinterPreviewResult {
  warnings: LintWarning[];
  systemCaveatRefs: string[];
  rescueNodeIds: string[];
}

/**
 * Pure deterministic mirror of backend `CompositionEngine._lint_contract`
 * (packages/memcanvas-core/src/memcanvas/engine/composition.py) so the UI can
 * audit contract completeness in real time before packing a capsule.
 */
export function computeContractLinterPreview(
  canvasId: string,
  nodes: NodeModel[],
  edges: EdgeModel[],
  contract: CapsuleContract
): LinterPreviewResult {
  const warnings: LintWarning[] = [];
  const systemCaveatRefs = new Set<string>();
  const rescueNodeIds = new Set<string>();

  const activeNodeIds = new Set(nodes.filter((n) => n.status !== "archived").map((n) => n.id));
  const citedInClaims = new Set<string>();
  for (const claim of contract.key_claims) {
    for (const id of claim.evidence_node_ids) citedInClaims.add(id);
  }
  const citedInCaveats = new Set<string>();
  for (const cav of contract.caveats_and_assumptions) {
    for (const id of cav.source_node_ids) citedInCaveats.add(id);
  }
  const coveredNodes = new Set<string>([
    ...contract.exported_node_ids,
    ...citedInClaims,
    ...citedInCaveats,
  ]);

  for (const edge of edges) {
    if (edge.status !== "active") continue;
    const srcParts = edge.src_ref.split(":");
    const dstParts = edge.dst_ref.split(":");
    const srcCanvas = srcParts[0]?.split("@")[0];
    const dstCanvas = dstParts[0]?.split("@")[0];
    const srcId = srcParts[1];
    const dstId = dstParts[1];
    if (
      srcCanvas !== canvasId ||
      dstCanvas !== canvasId ||
      !activeNodeIds.has(srcId) ||
      !activeNodeIds.has(dstId)
    ) {
      continue;
    }

    if (edge.relation === "contradicts") {
      if (!citedInCaveats.has(srcId) && !citedInCaveats.has(dstId)) {
        systemCaveatRefs.add(edge.src_ref);
        systemCaveatRefs.add(edge.dst_ref);
        rescueNodeIds.add(srcId);
        warnings.push({
          code: "UNREPORTED_CONTRADICTION",
          severity: "warning",
          message: `Active contradiction (${srcId} -> ${dstId}) is not disclosed in caveats_and_assumptions`,
          node_ids: [srcId, dstId],
        });
      }
    } else if (edge.relation === "qualifies") {
      if (!citedInCaveats.has(srcId)) {
        systemCaveatRefs.add(edge.src_ref);
        rescueNodeIds.add(srcId);
        warnings.push({
          code: "UNREPORTED_QUALIFIER",
          severity: "warning",
          message: `Qualifying caveat node '${srcId}' (limits '${dstId}') is not disclosed in caveats_and_assumptions`,
          node_ids: [srcId, dstId],
        });
      }
    } else if (edge.relation === "supersedes") {
      const disclosedInProse = new Set([...citedInClaims, ...citedInCaveats]);
      if (coveredNodes.has(dstId) && !disclosedInProse.has(srcId)) {
        systemCaveatRefs.add(edge.src_ref);
        rescueNodeIds.add(srcId);
        warnings.push({
          code: "SUPERSEDED_NODE_EXPORTED",
          severity: "warning",
          message: `Node '${dstId}' was superseded by '${srcId}' without explicit replacement disclosure`,
          node_ids: [dstId, srcId],
        });
      }
    }
  }

  return {
    warnings,
    systemCaveatRefs: Array.from(systemCaveatRefs).sort(),
    rescueNodeIds: Array.from(rescueNodeIds),
  };
}
