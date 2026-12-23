import type { Editor, JSONContent } from "@tiptap/react";
import { ArrowLeft, Bot, ChevronRight, MessagesSquare, Package, Paperclip } from "lucide-react";
import { createContext, useContext, useEffect, useId, useLayoutEffect, useMemo, useState, type ReactNode, type RefObject } from "react";
import type { BotView, ComposerSkill } from "../../../api/schema.generated";
import { Input, isImeComposing } from "../../../components/ui";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { reportError } from "../../agents/dispatch";
import { ComposerPopover } from "./ComposerPopover";
import { fileIcon, memoryIcon, pillContent } from "./editorPills";
import { fuzzyFiles } from "./fuzzyMatch";
import type { Picker } from "./usePickerFocusReturn";

interface Command {
  name: string;
  label: string;
  hint?: string;
  run: () => void;
}
export const ComposerCommands = createContext<Command[]>([]);
export const ComposerBots = createContext<Pick<BotView, "bots" | "tasks"> | null>(null);
type Target = { from: number; to: number; key: string; query: string };
type Row = { group: string; label?: string; content: ReactNode; choose: () => void; drill?: boolean };

function match(editor: Editor): Target | undefined {
  const { $from, empty } = editor.state.selection;
  if (!empty) return;
  const before = $from.parent.textBetween(0, $from.parentOffset, "", node => node.type.name === "hardBreak" ? "\n" : " ");
  const token = before.match(/(?:^|\s)(@[^\s@\[]*)$/)?.[1] ?? before.match(/(?:^|\s)(\/[^\s/]*)$/)?.[1];
  if (!token) return;
  // A browser may place the caret inside a freshly inserted multiline token.
  const after = $from.parent.textBetween($from.parentOffset, $from.parent.content.size, "", " ");
  const suffix = after.match(token[0] === "@" ? /^[^\s@\[]*/ : /^[\w-]*/)?.[0] ?? "";
  return { from: $from.pos - token.length, to: $from.pos + suffix.length, key: token[0], query: token.slice(1) + suffix };
}

function highlight(text: string, indices: number[], offset = 0) {
  return text.split("").map((char, i) => indices.includes(i + offset) ? <mark key={i}>{char}</mark> : char);
}

export function useAutocomplete(
  picker: Picker,
  sessionId: string,
  canvasId: string,
  zh: boolean,
  composing: RefObject<boolean>,
  onPickFiles?: () => void,
  onClearDraft?: () => void,
) {
  const commands = useContext(ComposerCommands);
  const view = useContext(ComposerBots);
  const [target, setTarget] = useState<Target>();
  const [index, setIndex] = useState(0);
  const [filter, setFilter] = useState("");
  const [more, setMore] = useState(false);
  const [files, setFiles] = useState<string[]>([]);
  const [bot, setBot] = useState<BotView["bots"][number]>();
  const [skills, setSkills] = useState<ComposerSkill[] | "error" | "loading">("loading");
  const [attempt, retry] = useState(0);
  const id = useId();
  const manual = picker.panel === "reference";
  const visible = manual || picker.panel === "autocomplete";
  const refs = manual || (visible && target?.key === "@");
  const slash = visible && !refs;
  const client = useWorkspaceStore(s => s.client);
  const bound = useWorkspaceStore(s => s.repoStatus?.bound);
  const nodes = useCanvasStore(s => refs && s.detail?.canvas.id === canvasId ? s.detail.nodes : undefined);
  useEffect(() => {
    if (!manual) setFilter("");
    if (!refs) setBot(undefined);
    if (!visible) { setIndex(0); setMore(false); }
  }, [visible, manual, refs]);
  useEffect(() => {
    if (!refs || !client || !bound) return;
    let current = true;
    setFiles([]);
    void client.getRepoFiles(canvasId).then(result => {
      if (current) setFiles(result.files.map(f => f.path));
    }).catch(error => { if (current) reportError(error); });
    return () => { current = false; };
  }, [refs, client, bound, canvasId]);
  useEffect(() => {
    if (!slash) return;
    let current = true;
    setSkills("loading");
    if (!client?.getSkills) setSkills("error");
    else void client.getSkills(canvasId).then(data => {
      if (current) setSkills(data);
    }).catch(() => { if (current) setSkills("error"); });
    return () => { current = false; };
  }, [slash, client, canvasId, attempt]);

  function update(editor: Editor) {
    const item = match(editor);
    setTarget(item);
    setIndex(0);
    setMore(false);
    if (item || picker.panel === "autocomplete") picker.open(item ? "autocomplete" : undefined);
  }
  function insert(value?: JSONContent) {
    const editor = picker.field.current;
    if (!editor || composing.current) return;
    const { from, to } = !manual && target ? target : editor.state.selection;
    if (value) editor.commands.insertContentAt({ from, to }, value);
    else editor.commands.deleteRange({ from, to });
    picker.close();
  }

  const rows: Row[] = [];
  const query = (manual ? filter : (target?.query ?? "")).toLowerCase();
  const matches = (s: string) => s.toLowerCase().includes(query);
  const paths = useMemo(() => refs && bound ? fuzzyFiles(files, query) : [], [refs, bound, files, query]);
  function back() { setBot(undefined); setIndex(0); }
  if (refs && bot) {
    const sessions = new Map([[bot.home_session_id, zh ? "主对话" : "Home conversation"]]);
    for (const task of view?.tasks ?? []) {
      if (task.bot_id !== bot.id) continue;
      for (const sid of task.session_ids) sessions.set(sid, task.title);
    }
    for (const [sid, title] of sessions) {
      if (!matches(bot.name + " " + title)) continue;
      rows.push({
        group: "", content: <><MessagesSquare size={15} />{title}<small>{sid === sessionId ? (zh ? "当前" : "Current") : sid}</small></>,
        choose: () => insert({ type: "text", text: "@[" + bot.name + " · " + title + "](session:" + sid + ")" }),
      });
    }
  } else if (refs) {
    for (const node of nodes ?? []) {
      if (node.status !== "active" || !matches(node.title)) continue;
      const Icon = memoryIcon(node.kind);
      rows.push({
        group: zh ? "记忆节点" : "Memory nodes", label: node.title,
        content: <><Icon size={15} /><span className="truncate">{node.title}</span></>,
        choose: () => insert(pillContent({ type: "memoryRef", ref: {
          canvasId, nodeId: node.id, title: node.title, kind: node.kind,
        } })),
      });
    }
    for (const b of view?.bots ?? []) {
      if (b.archived || b.canvas_id !== canvasId || !matches(b.name)) continue;
      rows.push({
        group: "Bots", drill: true, label: b.name,
        content: <><Bot size={15} />{b.name}<ChevronRight className="ml-auto" size={15} /></>,
        choose: () => { setBot(b); setIndex(0); },
      });
    }
    for (const { path, base, indices } of paths) {
      const Icon = fileIcon(path);
      rows.push({
        group: zh ? "项目文件" : "Project files", label: path,
        content: <><Icon size={15} /><span className="truncate">{highlight(path.slice(base), indices, base)}</span>
          <small className="truncate">{highlight(path.slice(0, base), indices)}</small></>,
        choose: () => insert(pillContent({ type: "fileRef", path })),
      });
    }
  } else if (slash) {
    const slashCommands: Command[] = [
      { name: "model", label: zh ? "切换模型" : "Switch model", run: () => picker.open("model") },
      { name: "effort", label: zh ? "切换推理力度" : "Switch effort", run: () => picker.open("effort") },
      ...(onClearDraft ? [{ name: "clear", label: zh ? "下条消息开启全新上下文" : "Start fresh on the next message", run: onClearDraft }] : []),
    ];
    const seen = new Set(commands.map(c => c.name));
    const group = zh ? "命令" : "Commands";
    for (const command of [...commands, ...slashCommands.filter(c => !seen.has(c.name))]) {
      if (!more && ((!query && ["link", "nodes"].includes(command.name)) || !matches(command.name + " " + command.label))) continue;
      rows.push({
        group, content: <><code>/{command.name}</code>{command.hint}<small className="truncate">{command.label}</small></>,
        choose: () => { insert(); command.run(); },
      });
    }
    if (!more && commands.length && matches("commands")) {
      rows.push({ group, content: <><code>/commands</code><small>{zh ? "更多命令" : "More commands"}</small></>,
        choose: () => { setMore(true); setIndex(0); } });
    }
    if (Array.isArray(skills)) for (const skill of skills) {
      if (!matches(skill.name + " " + skill.description)) continue;
      rows.push({
        group: zh ? "技能" : "Skills",
        content: <><Package size={15} /><span className="truncate">{skill.name}</span>
          <em>{zh ? (skill.scope === "project" ? "项目" : "用户") : skill.scope}</em>
          <small className="truncate">{skill.description}</small></>,
        choose: () => insert(pillContent({ type: "skillRef", name: skill.name, scope: skill.scope })),
      });
    }
  }
  const selected = Math.min(index, Math.max(0, rows.length - 1));
  const active = rows.length ? id + "-" + selected : undefined;
  useLayoutEffect(() => {
    if (active) document.getElementById(active)?.scrollIntoView?.({ block: "nearest" });
  }, [active, bot]);
  function navigate(event: KeyboardEvent | React.KeyboardEvent) {
    if (!visible || composing.current || isImeComposing(event)) return false;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (rows.length) setIndex((selected + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length);
      return true;
    }
    if (bot && (event.key === "ArrowLeft" || (event.key === "Backspace" && !query))) {
      event.preventDefault();
      back();
      return true;
    }
    if (!(event.key === "ArrowRight" && rows[selected]?.drill) && event.key !== "Tab" && event.key !== "Enter") return false;
    if (event.shiftKey) return false;
    event.preventDefault();
    rows[selected]?.choose();
    return true;
  }
  return {
    picker, manual, visible, rows, selected, active, id, filter, zh, onPickFiles, bot, back, composing,
    skills: slash ? skills : undefined, retry: () => retry(n => n + 1),
    close: picker.close, navigate, update,
    search(value: string) { setFilter(value); setIndex(0); },
  };
}
export function ComposerAutocompleteMenu({ menu }: { menu: ReturnType<typeof useAutocomplete> }) {
  const { manual, visible, rows, selected, active, id, zh, onPickFiles, close } = menu;
  if (!visible) return null;
  // A nonmodal search field for the + shortcut leaves the original selection and draft intact.
  return (
    <ComposerPopover picker={menu.picker} className="mc-completions" align="start">
    <div
      role={manual ? "dialog" : undefined}
      aria-modal={manual ? false : undefined}
      aria-label={manual ? (zh ? "引用文件或节点" : "Reference a file or node") : undefined}
    >
      {manual && onPickFiles && (
        <button
          type="button"
          className="mc-attach-action"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            close();
            onPickFiles();
          }}
        >
          <Paperclip size={13} />
          <span>{zh ? "上传图片或本地文件…" : "Attach images or files…"}</span>
        </button>
      )}
      {manual && (
        <Input
          autoFocus
          fieldSize="sm"
          aria-label={zh ? "筛选" : "Filter"}
          aria-controls={id}
          aria-activedescendant={active}
          value={menu.filter}
          onChange={(event) => menu.search(event.target.value)}
          onKeyDown={menu.navigate}
        />
      )}
      {menu.bot && <button type="button" onMouseDown={e => e.preventDefault()} onClick={menu.back}>
        <ArrowLeft size={14} />{menu.bot.name}
      </button>}
      <div id={id} role="listbox" data-open aria-label={zh ? "补全建议" : "Suggestions"}>
        {!rows.length && menu.skills !== "loading" && <p>{zh ? "没有匹配的记录" : "No matching items"}</p>}
        {rows.map(({ group, label, content, choose }, i) => (
          <div key={i} role="presentation">
            {group && rows[i - 1]?.group !== group && <small>{group}</small>}
            <button
              type="button"
              role="option"
              id={id + "-" + i}
              tabIndex={-1}
              aria-selected={selected === i}
              onMouseDown={(e) => e.preventDefault()}
              aria-label={label}
              onClick={() => { if (!menu.composing.current) choose(); }}
            >
              {content}
            </button>
          </div>
        ))}
        {menu.skills && !rows.some(row => row.group === (zh ? "技能" : "Skills")) && <>
          <small>{zh ? "技能" : "Skills"}</small>
          {menu.skills === "loading" ? <div className="mc-skeleton" role="status"><i /><i /></div>
            : menu.skills === "error" ? <button type="button" onClick={menu.retry}>{zh ? "加载失败，重试" : "Failed to load. Retry"}</button>
            : <p>{zh ? "没有匹配的技能" : "No matching skills"}</p>}
        </>}
      </div>
    </div>
    </ComposerPopover>
  );
}
