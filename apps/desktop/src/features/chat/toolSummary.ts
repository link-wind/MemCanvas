import type { AgentTraceToolCall } from "../../api/types";

export function describeTool(call: AgentTraceToolCall, root?: string | null) {
  const raw = call.args ?? {};
  const nested = raw.arguments;
  const args = nested && typeof nested === "object" ? { ...raw, ...nested as Record<string, unknown> } : raw;
  const name = String(raw.tool || call.name);
  const id = name.toLowerCase().replace(/^codex\./, "").replaceAll("_", "");
  const paths = (Array.isArray(args.paths) ? args.paths : [args.file_path ?? args.path ?? args.Path ?? args.FilePath ?? args.AbsolutePath ?? args.filename])
    .filter((p): p is string => typeof p === "string" && !!p)
    .map(p => root && p.startsWith(root + "/") ? p.slice(root.length + 1) : p.replace(/^\.\//, ""));
  const command = String(args.command ?? args.CommandLine ?? args.command_line ?? args.commandLine ?? args.cmd ?? args.query ?? args.pattern ?? "");
  const isCommandArg = Boolean(args.command ?? args.CommandLine ?? args.command_line ?? args.commandLine ?? args.cmd);
  const kind = /^(read|readfile|fileread|viewfile|viewimage|imageview)$/.test(id) || (paths.length > 0 && /^File\s+/i.test(name)) ? "read"
    : /^(edit|write|filechange|filewrite|writefile|editfile|multiedit|applypatch)$/.test(id) ? "edit"
    : /^(bash|command|shell|execute|runcommand|commandexecution|execcommand)$/.test(id) || isCommandArg ? "command"
    : /^(grep|glob|search|grepsearch|findbyname|ripgrep)$/.test(id) ? "search"
    : id === "websearch" || id === "searchweb" || /\bon Web$/i.test(name) ? "web" : "other";
  const output = call.summary?.output ?? call.error ?? call.summary;
  const attachment = typeof args.attachment_id === "string" ? args.attachment_id : undefined;
  return { name, kind, paths, command, attachment,
    output: typeof output === "string" ? output : output && Object.keys(output).length ? JSON.stringify(output, null, 2) : "",
    failed: call.status === "error" || call.ok === false, running: call.status === "running",
    ms: Math.round(call.duration_ms ?? 0) } as const;
}

export type ToolInfo = ReturnType<typeof describeTool>;

export function toolSummary(tools: ToolInfo[], zh: boolean) {
  const labels = new Set<string>();
  const counted = new Set<string>();
  for (const t of tools) {
    const kind = t.kind;
    if (kind === "read" || kind === "edit") {
      if (counted.has(kind)) continue;
      counted.add(kind);
      const group = tools.filter(o => o.kind === kind);
      const n = new Set(group.flatMap(o => o.paths)).size + group.filter(o => !o.paths.length).length;
      const verb = kind === "read" ? zh ? "读取" : "Read" : zh ? "编辑" : "Edited";
      labels.add(zh ? verb + "了 " + n + " 个文件" : verb + " " + n + (n > 1 ? " files" : " file"));
    } else if (kind === "command") {
      const cmd = t.command.trim().split(/\s+/)[0].split("/").pop() || t.name;
      labels.add((zh ? "运行了 " : "Ran ") + cmd);
    } else if (kind === "search") labels.add(zh ? "搜索了代码" : "Searched code");
    else if (kind === "web") labels.add(zh ? "搜索了网页" : "Searched the web");
    else labels.add((zh ? "调用了 " : "Called ") + t.name.replace(/^mcp__/, "").replaceAll("__", " / "));
  }
  return [...labels].join(" · ") + (tools.some(t => t.failed) ? " ✗" : tools.some(t => t.running) ? " …" : " ✓");
}
