import { Paperclip } from "lucide-react";
import { createContext, useContext, useEffect, useId, useLayoutEffect, useState } from "react";
import { Input, isImeComposing } from "../../../components/ui";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { reportError } from "../../agents/dispatch";
import { useComposerMediaStore } from "./useComposerMediaStore";
import type { Picker } from "./usePickerFocusReturn";

interface Command {
  name: string;
  label: string;
  run: () => void;
}
export const ComposerCommands = createContext<Command[]>([]);
type Target = { start: number; end: number; key: string; query: string };

function match(text: string, caret: number): Target | undefined {
  const before = text.slice(0, caret);
  const token =
    before.match(/(?:^|\s)(@[^\s@\[]*)$/)?.[1] ?? before.match(/(?:^|\n)(\/[^\s/]*)$/)?.[1];
  if (token) {
    return { start: caret - token.length, end: caret, key: token[0], query: token.slice(1) };
  }
}

export function useAutocomplete(
  picker: Picker,
  sessionId: string,
  canvasId: string,
  zh: boolean,
  prompt: string,
  change: (text: string) => void,
  onPickFiles?: () => void,
  onClearDraft?: () => void,
) {
  const commands = useContext(ComposerCommands);
  const [target, setTarget] = useState<Target>();
  const [index, setIndex] = useState(0);
  const [filter, setFilter] = useState("");
  const [more, setMore] = useState(false);
  const [files, setFiles] = useState<string[]>([]);
  const [caret, setCaret] = useState<number>();
  const id = useId();
  const manual = picker.panel === "reference";
  const visible = manual || picker.panel === "autocomplete";
  const refs = manual || (visible && target?.key === "@");
  const client = useWorkspaceStore((s) => s.client);
  const bound = useWorkspaceStore((s) => s.repoStatus?.bound);
  const nodes = useCanvasStore((s) =>
    refs && s.detail?.canvas.id === canvasId ? s.detail.nodes : undefined,
  );
  useEffect(() => {
    if (!manual) setFilter("");
    if (!visible) {
      setIndex(0);
      setMore(false);
    }
  }, [visible, manual]);
  useEffect(() => {
    if (!refs || !client || !bound) return;
    let current = true;
    setFiles([]);
    void client
      .getRepoFiles(canvasId)
      .then((result) => {
        if (current) setFiles(result.files.map((f) => f.path));
      })
      .catch((error) => {
        if (current) reportError(error);
      });
    return () => {
      current = false;
    };
  }, [refs, client, bound, canvasId]);
  useLayoutEffect(() => {
    if (caret == null) return;
    picker.field.current?.setSelectionRange(caret, caret);
    setCaret(undefined);
  }, [caret, picker.field]);

  function update(field: HTMLTextAreaElement) {
    const item = match(field.value, field.selectionStart);
    setTarget(item);
    setIndex(0);
    setMore(false);
    picker.open(item ? "autocomplete" : undefined);
  }
  function insert(value: string) {
    const field = picker.field.current;
    if (!field) return;
    const start = !manual && target ? target.start : field.selectionStart;
    const end = !manual && target ? target.end : field.selectionEnd;
    const space = manual && start && !/\s/.test(prompt[start - 1]) ? " " : "";
    const text = space + value;
    change(prompt.slice(0, start) + text + prompt.slice(end));
    setCaret(start + text.length);
    picker.close();
  }
  function removeTrigger() {
    if (!manual && target) {
      change(prompt.slice(0, target.start) + prompt.slice(target.end));
      setCaret(target.start);
    }
    picker.close();
  }

  const rows: { group: string; label: string; choose: () => void }[] = [];
  const query = (manual ? filter : target?.query ?? "").toLowerCase();
  const matches = (s: string) => s.toLowerCase().includes(query);
  if (refs) {
    for (const node of nodes ?? []) {
      if (node.status === "active" && matches(node.title)) {
        rows.push({
          group: zh ? "记忆节点" : "Memory nodes",
          label: node.title,
          choose: () => {
            useComposerMediaStore.getState().addMemoryRef(sessionId, {
              canvasId,
              nodeId: node.id,
              title: node.title,
              kind: node.kind,
            });
            removeTrigger();
          },
        });
      }
    }
    if (bound) {
      for (const path of files) {
        if (matches(path)) {
          rows.push({
            group: zh ? "项目文件" : "Project files",
            label: path,
            choose: () => insert("@" + path + " "),
          });
        }
      }
    }
  } else if (visible) {
    const builtins: Command[] = [
      { name: "model", label: zh ? "切换模型" : "Switch model", run: () => picker.open("model") },
      { name: "effort", label: zh ? "切换推理力度" : "Switch effort", run: () => picker.open("effort") },
      ...(onClearDraft
        ? [{ name: "clear", label: zh ? "清空草稿与附件" : "Clear draft & attachments", run: onClearDraft }]
        : []),
    ];
    const seen = new Set(commands.map((c) => c.name));
    const all = [...commands, ...builtins.filter((c) => !seen.has(c.name))];
    for (const command of all) {
      const label = "/" + command.name + "  " + command.label;
      if ((!more && ["link", "nodes"].includes(command.name)) || (!more && !matches(label))) continue;
      rows.push({
        group: "",
        label,
        choose: () => {
          insert("");
          command.run();
        },
      });
    }
    const label = zh ? "/commands  更多命令" : "/commands  More commands";
    if (!more && commands.length && matches(label)) {
      rows.push({
        group: "",
        label,
        choose: () => {
          setMore(true);
          setIndex(0);
        },
      });
    }
  }
  const selected = Math.min(index, Math.max(0, rows.length - 1));
  const active = rows.length ? id + "-" + selected : undefined;
  useLayoutEffect(() => {
    if (active) document.getElementById(active)?.scrollIntoView?.({ block: "nearest" });
  }, [active]);
  function navigate(event: React.KeyboardEvent) {
    if (!visible || isImeComposing(event)) return false;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (rows.length) {
        setIndex((selected + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length);
      }
      return true;
    }
    if (event.key !== "Tab" && event.key !== "Enter") return false;
    if (event.shiftKey) return false;
    event.preventDefault();
    rows[selected]?.choose();
    return true;
  }
  return {
    manual,
    visible,
    rows,
    selected,
    active,
    id,
    filter,
    zh,
    onPickFiles,
    close: picker.close,
    navigate,
    update,
    search(value: string) {
      setFilter(value);
      setIndex(0);
    },
  };
}

export function ComposerAutocompleteMenu({ menu }: { menu: ReturnType<typeof useAutocomplete> }) {
  const { manual, visible, rows, selected, active, id, zh, onPickFiles, close } = menu;
  if (!visible) return null;
  // A nonmodal search field for the + shortcut leaves the original selection and draft intact.
  return (
    <div
      className="mc-float mc-completions"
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
      <div id={id} role="listbox" data-open aria-label={zh ? "补全建议" : "Suggestions"}>
        {!rows.length && <p>{zh ? "没有匹配的记录" : "No matching items"}</p>}
        {rows.map(({ group, label, choose }, i) => (
          <div key={i} role="presentation">
            {group && rows[i - 1]?.group !== group && <small>{group}</small>}
            <button
              type="button"
              role="option"
              id={id + "-" + i}
              tabIndex={-1}
              aria-selected={selected === i}
              onMouseDown={(e) => e.preventDefault()}
              onClick={choose}
            >
              {label}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
