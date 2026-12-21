// Use the desktop compiler to distinguish comments from strings, templates and JSX.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const ts = createRequire(new URL("../../apps/desktop/package.json", import.meta.url))("typescript");

function measure(file) {
  const text = readFileSync(file, "utf8");
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest);
  const comments = [];
  const code = new Set();
  function visit(node) {
    if (node.kind > ts.SyntaxKind.LastToken) {
      for (const child of node.getChildren(source)) visit(child);
      return;
    }
    const start = node.getStart(source);
    const trivia = text.slice(node.pos, start);
    if (trivia.trim()) comments.push(trivia);
    let row = source.getLineAndCharacterOfPosition(start).line;
    for (const part of text.slice(start, node.end).split(/\r\n?|\n/)) {
      if (part.trim()) code.add(row);
      row++;
    }
  }
  visit(source);
  return [code.size, comments];
}

const files = JSON.parse(readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(Object.fromEntries(files.map((file) => [file, measure(file)]))));
