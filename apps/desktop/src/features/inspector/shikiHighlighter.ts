import { createCssVariablesTheme, createHighlighterCore, type GrammarState } from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";
import { incrementalLines } from "./codeHighlight";

const languages = {
  typescript: () => import("shiki/langs/typescript.mjs"),
  tsx: () => import("shiki/langs/tsx.mjs"),
  javascript: () => import("shiki/langs/javascript.mjs"),
  jsx: () => import("shiki/langs/jsx.mjs"),
  python: () => import("shiki/langs/python.mjs"),
  json: () => import("shiki/langs/json.mjs"),
  shellscript: () => import("shiki/langs/shellscript.mjs"),
  css: () => import("shiki/langs/css.mjs"),
  html: () => import("shiki/langs/html.mjs"),
  sql: () => import("shiki/langs/sql.mjs"),
  rust: () => import("shiki/langs/rust.mjs"),
  yaml: () => import("shiki/langs/yaml.mjs"),
  toml: () => import("shiki/langs/toml.mjs"),
  markdown: () => import("shiki/langs/markdown.mjs"),
  diff: () => import("shiki/langs/diff.mjs"),
  go: () => import("shiki/langs/go.mjs"),
};
const aliases = new Map(Object.entries({
  ts: "typescript", js: "javascript", py: "python", sh: "shellscript", bash: "shellscript",
  shell: "shellscript", md: "markdown", yml: "yaml", rs: "rust",
}));
const core = createHighlighterCore({
  themes: [createCssVariablesTheme()], langs: [], engine: createJavaScriptRegexEngine(),
});
const loading = new Map<string, Promise<void>>();

export async function forLanguage(language: string) {
  const lang = aliases.get(language) ?? language;
  if (!Object.hasOwn(languages, lang)) return;
  const highlighter = await core;
  if (!loading.has(lang)) {
    loading.set(lang, highlighter.loadLanguage(languages[lang as keyof typeof languages]()));
  }
  await loading.get(lang);
  return incrementalLines<GrammarState>((line, grammarState) => {
    const result = highlighter.codeToTokens(line, { lang, theme: "css-variables", grammarState });
    return { tokens: result.tokens[0] ?? [], state: result.grammarState };
  });
}
