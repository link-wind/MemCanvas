export interface Token { content: string; color?: string }
export type Highlight = (source: string) => Token[][];

// A changed line invalidates its suffix, since e.g. a multiline comment can
// change how every subsequent line is parsed. Reuse both tokens and grammar.
export function incrementalLines<State>(
  tokenize: (line: string, previous?: State) => { tokens: Token[]; state?: State },
): Highlight {
  const cache: { line: string; tokens: Token[]; state?: State }[] = [];
  return source => {
    const lines = source.split("\n");
    let i = 0;
    while (i < lines.length && cache[i]?.line === lines[i]) i++;
    cache.length = i;
    for (; i < lines.length; i++) {
      const line = lines[i];
      cache.push({ line, ...tokenize(line, cache[i - 1]?.state) });
    }
    return cache.map(entry => entry.tokens);
  };
}

export async function loadHighlight(language: string) {
  if (!language || language === "mermaid") return;
  return (await import("./shikiHighlighter")).forLanguage(language);
}
