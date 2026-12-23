const listItem = /^ {0,3}(?:[-+*]|\d{1,9}[.)])(?:\s|$)/;
const heading = /^ {0,3}#{1,6}(?:\s|$)/;
const fenceStart = /^([ \t]*(?:(?:[-+*]|\d{1,9}[.)])\s+)?)(`{3,}(?![^`]*`)|~{3,})/;

// Split only between independent blocks. A loose list can continue across blank
// lines, and an unterminated fence owns the entire remaining stream.
export function splitMarkdownStreamBlocks(markdown: string): string[] {
  const blocks: string[] = [];
  let lines: string[] = [];
  let fence: string | undefined;
  let list = false;
  let blank = false;
  let closed = false;
  function flush() {
    while (lines.length && !lines.at(-1)?.trim()) lines.pop();
    if (lines.length) blocks.push(lines.join("\n"));
    lines = [];
    list = blank = closed = false;
  }
  for (const line of markdown.split(/\r?\n/)) {
    if (fence) {
      lines.push(line);
      const marker = line.trim();
      if (marker.length >= fence.length && marker[0] === fence[0] && /^(`+|~+)$/.test(marker)) {
        fence = undefined;
        closed = !list;
      }
      continue;
    }
    if (!line.trim()) {
      if (lines.length) lines.push(line);
      blank = true;
      continue;
    }
    // Reference definitions and footnotes may resolve in another paragraph.
    if (/^\s*\[[^\]]+\]:/.test(line)) return [markdown];
    const item = listItem.test(line);
    const opening = fenceStart.exec(line);
    const continuation = list && (item || /^[ \t]/.test(line));
    if (!continuation && (closed || (blank && !/^ {4}|^\t/.test(line)) || heading.test(line)
      || (opening && !item && opening[1].length <= 3))) flush();
    list ||= item;
    blank = false;
    lines.push(line);
    if (opening && (list || opening[1].length <= 3)) fence = opening[2];
    closed = !list && heading.test(line);
  }
  // Trailing newlines in open fences are code, not paragraph separators.
  if (fence) blocks.push(lines.join("\n"));
  else flush();
  return blocks;
}
