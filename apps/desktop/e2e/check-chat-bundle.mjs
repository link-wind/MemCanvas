// Run after npm run build. Parse actual ESM edges, including re-exports.
// Vite also embeds file names in preload tables, which are not static imports.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { gzipSync } from "node:zlib";
import ts from "typescript";

// Optional second report for the pre-split v0.4 dist. Always enforce the gate on the current build.
function audit(dist, baseline = false) {
  const assets = new URL("assets/", dist);
  const files = readdirSync(assets).filter((f) => f.endsWith(".js"));
  const html = readFileSync(new URL("index.html", dist), "utf8");
  const initial = [...html.matchAll(/(?:src|href)="\/assets\/([^"]+\.js)"/g)].map((m) => m[1]);
  const entries = files.filter((f) => /^(index|BotHome)-/.test(f));
  const lazy = ["RepoPage", "vendor-flow", "vendor-elk"];
  if (!baseline) lazy.push("TaskPlanWorkbench");
  const gzipBytes = new Map();
  for (const name of ["BotHome", ...lazy]) {
    assert.equal(files.filter((f) => f.startsWith(name + "-")).length, 1, name);
  }
  assert(
    initial.some((f) => f.startsWith("index-")),
    "missing HTML entry",
  );
  const edges = new Map();
  for (const file of files) {
    const bytes = readFileSync(new URL(file, assets));
    const source = ts.createSourceFile(file, bytes.toString(), ts.ScriptTarget.Latest);
    assert.equal(source.parseDiagnostics.length, 0, file);
    const deps = [];
    function visit(node) {
      const dynamic = ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword;
      const target = dynamic
        ? node.arguments[0]
        : ts.isImportDeclaration(node) || ts.isExportDeclaration(node)
          ? node.moduleSpecifier
          : null;
      if (target && ts.isStringLiteral(target) && target.text.endsWith(".js")) {
        const path = new URL(target.text, new URL(file, assets));
        assert.equal(new URL(".", path).href, assets.href, target.text);
        const name = path.pathname.split("/").pop();
        assert(files.includes(name), name);
        deps.push({ name, dynamic });
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
    edges.set(file, deps);
    gzipBytes.set(file, gzipSync(bytes).length);
    if (entries.includes(file) || lazy.some((name) => file.startsWith(name + "-")))
      console.log(file, bytes.length, gzipBytes.get(file));
  }
  function closure(roots, includeDynamic = false) {
    const seen = new Set(roots);
    for (const file of seen) {
      for (const { name, dynamic } of edges.get(file)) {
        if (!dynamic || includeDynamic) seen.add(name);
      }
    }
    return [...seen];
  }
  const reachable = closure(initial, true);
  for (const chunk of lazy) {
    assert(
      reachable.some((f) => f.startsWith(chunk + "-")),
      chunk + " is unreachable",
    );
  }
  for (const roots of [initial, ...entries.map((file) => [file])]) {
    const deps = closure(roots);
    const size = deps.reduce((total, file) => total + gzipBytes.get(file), 0);
    console.log(roots.join(", "), "=>", size, "gzip bytes", deps.join(", "));
    assert.deepEqual(
      deps.filter((f) => lazy.some((name) => f.startsWith(name + "-"))),
      [],
    );
  }
}
audit(new URL("../dist/", import.meta.url));
if (process.argv[2]) audit(pathToFileURL(process.argv[2] + "/"), true);
