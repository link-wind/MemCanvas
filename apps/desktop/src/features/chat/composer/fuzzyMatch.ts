// Prefer a match in the basename, then a compact run and word boundaries.
export function fuzzyMatch(path: string, query: string) {
  const base = path.lastIndexOf("/") + 1;
  const haystack = path.toLowerCase();
  const needle = query.toLowerCase();
  for (const start of [base, 0]) {
    let next = start;
    const indices: number[] = [];
    for (const char of needle) {
      const at = haystack.indexOf(char, next);
      if (at < 0) break;
      indices.push(at);
      next = at + char.length;
    }
    if (indices.length === Array.from(needle).length) {
      const score = (start === base ? 0 : 1000) + next - start +
        indices.reduce((sum, i) => sum + (i === base || /[A-Z]/.test(path[i]) ? 0 : 2), 0);
      return { path, base, indices, score };
    }
  }
}

export function fuzzyFiles(paths: string[], query: string) {
  return paths.flatMap(path => fuzzyMatch(path, query) ?? [])
    .sort((a, b) => a.score - b.score || a.path.localeCompare(b.path)).slice(0, 60);
}
