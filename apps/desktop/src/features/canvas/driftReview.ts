import type { CodeImpact, DriftReport } from "../../api/types";

export function reviewedDriftHashes(report: DriftReport) {
  const expected_hashes: Record<string, string> = {};
  const expected_file_hashes: Record<string, string> = {};
  for (const item of [...report.stale_items, ...report.untracked_items]) {
    const key = `${item.node_id}:${item.attachment_id}`;
    if (item.current_sha256) expected_hashes[key] = item.current_sha256;
    if (item.current_file_sha256) expected_file_hashes[key] = item.current_file_sha256;
  }
  return {
    expected_hashes,
    ...(Object.keys(expected_file_hashes).length > 0 && { expected_file_hashes }),
  };
}

export function driftReviewWarning(zh: boolean, paths: string[]) {
  const files = [...new Set(paths)].join(", ");
  return zh
    ? `复核期间文件发生了变化。请重新查看漂移报告后再确认。${files}`
    : `Files changed after review. Review the drift report again before confirming. ${files}`;
}

export function formatCodeImpact(zh: boolean, impact: CodeImpact) {
  if (!zh) return impact.reason;
  return `${impact.dependent_path} ${impact.depth === 1 ? "直接" : "间接"}导入 ${impact.source_path}`;
}
