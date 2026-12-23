import { useState } from "react";
import { Plus } from "lucide-react";
import type { AgentSession, BotRequest, BotView, CodingAgentId, WorkbenchBot } from "../../api/types";
import { Button, Dialog, Input, SelectMenu, isImeComposing } from "../../components/ui";
import { ActionMenu, Hint } from "../../components/ui/ActionMenu";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";
import { BotPersonaFields, personaDraft, personaRequest } from "./BotPersonaFields";
import { BotDefaultsFields, type BotDefaults } from "./BotDefaultsFields";
import type { Pair } from "./ExecutionDesk";

export type Sheet =
  | "create"
  | "edit"
  | "archive"
  | "link"
  | "plan"
  | "commands"
  | "watch"
  | "session";
export type SheetState = { kind: Sheet; bot: WorkbenchBot };

export function DeskDialog({
  sheet,
  close,
  zh,
  sessions,
  independent,
  request,
  change,
  watch,
  actions,
  startPlan,
  openSession,
}: {
  sheet: SheetState;
  close: () => void;
  zh: boolean;
  sessions: AgentSession[];
  independent: AgentSession[];
  request: (data: Omit<BotRequest, "workspace_dir">) => Promise<BotView | undefined>;
  change: (kind: Sheet) => void;
  watch: (pair: Pair) => void;
  actions: { label: string; run: () => void }[];
  startPlan: (ids: string[]) => void;
  openSession: (id: string) => void;
}) {
  const { kind, bot } = sheet;
  const t = (cn: string, en: string) => (zh ? cn : en);
  const titles = {
    create: t("新建 Bot", "New bot"),
    edit: t("编辑 Bot", "Edit bot"),
    archive: t("归档 Bot", "Archive bot"),
    link: t("关联独立会话", "Link a session"),
    commands: t("命令", "Commands"),
    watch: t("选择两个会话", "Choose two sessions"),
    plan: t("选择分工节点", "Choose plan nodes"),
    session: t("新建独立会话", "New independent session"),
  };
  const [name, setName] = useState(kind === "edit" ? bot.name : "");
  const [persona, setPersona] = useState(() => personaDraft(kind === "edit" ? bot : undefined));
  const fields = personaRequest(persona);
  const invalidBoundaries = fields.safety_boundaries.length > 12 ||
    fields.safety_boundaries.some(line => Array.from(line).length > 240);
  const [defaults, setDefaults] = useState<BotDefaults>(() => ({
    default_agent: kind === "edit" ? ((bot.default_agent ?? null) as CodingAgentId | null) : null,
    default_model: kind === "edit" ? (bot.default_model ?? null) : null,
    default_effort: kind === "edit" ? (bot.default_effort ?? null) : null,
  }));
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [ids, setIds] = useState<string[]>([]);
  const [pair, setPair] = useState<Pair>(["", ""]);
  const nodes = useCanvasStore((s) => s.detail?.nodes)?.filter((n) => n.status === "active") ?? [];
  const rows = nodes.filter(n => n.title.toLowerCase().includes(query.trim().toLowerCase()));
  async function save(id?: string) {
    if (busy || invalidBoundaries) return;
    setBusy(true);
    try {
      if (kind === "session") {
        const result = await useAgentThreadsStore
          .getState()
          .createSession(bot.canvas_id, { title: name.trim() });
        if (result) {
          close();
          openSession(result.id);
        }
      } else if (kind === "edit" || kind === "create" || kind === "archive" || kind === "link") {
        const extra = kind === "edit" || kind === "create" ? { ...defaults, ...fields } : {};
        const result = await request({ action: kind, bot_id: bot.id, session_id: id, name, ...extra });
        if (result) close();
      }
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }
  const editor = kind === "create" || kind === "edit" || kind === "session";
  return (
    <Dialog
      open
      title={titles[kind]}
      onClose={close}
      closeLabel={t("关闭", "Close")}
      size={kind === "create" || kind === "edit" ? "md" : "sm"}
      footer={
        <>
          <Button onClick={close}>{t("取消", "Cancel")}</Button>
          {(editor || kind === "archive") && (
            <Button variant="primary" disabled={busy || invalidBoundaries || (editor && !name.trim())} onClick={() => void save()}>
              {kind === "archive" ? t("归档", "Archive") : t("保存", "Save")}
            </Button>
          )}
          {kind === "plan" && (
            <Button
              variant="primary"
              disabled={!ids.length}
              onClick={() => {
                close();
                startPlan(ids);
              }}
            >
              {t("带入分工草案", "Add to draft")}
            </Button>
          )}
          {kind === "watch" && (
            <Button
              variant="primary"
              disabled={!pair[0] || !pair[1] || pair[0] === pair[1]}
              onClick={() => {
                close();
                watch(pair);
              }}
            >
              {t("并排查看", "View side by side")}
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-3 p-5 text-[13px]">
        {editor && (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) void save();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && isImeComposing(e)) e.preventDefault();
            }}
          >
            <label className="block">
              {t("名称", "Name")}
              <Input
                autoFocus
                className="mt-1 w-full"
                maxLength={64}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            {kind !== "session" && (
              <>
                <BotPersonaFields
                  canvasId={bot.canvas_id} zh={zh} value={persona} onChange={setPersona}
                  suggestName={(label) => setName(current => current.trim() ? current : label)}
                />
                {invalidBoundaries && <p role="alert">
                  {t("安全边界最多 12 条，每条不超过 240 字。", "Use up to 12 boundaries of 240 characters each.")}
                </p>}
                <BotDefaultsFields value={defaults} onChange={setDefaults} zh={zh} />
              </>
            )}
            {kind === "edit" && (
              <ActionMenu
                items={[
                  { label: t("关联独立会话", "Link a session"), run: () => change("link") },
                  {
                    label: t("归档 Bot", "Archive bot"),
                    disabled: !!bot.coordinator,
                    run: () => change("archive"),
                  },
                ]}
                trigger={
                  <button
                    type="button"
                    className="rounded-md bg-surface-muted px-3 py-2"
                    onClick={() => change("link")}
                  >
                    {t("关联独立会话", "Link a session")} · {independent.length}
                  </button>
                }
              />
            )}
          </form>
        )}
        {kind === "archive" && (
          <p>
            {bot.name} · {t("历史可通过搜索查看。", "History will remain searchable.")}
          </p>
        )}
        {kind === "watch" &&
          [0, 1].map((i) => (
            <div key={i} className="flex items-center justify-between">
              {i ? t("右侧", "Right") : t("左侧", "Left")}
              <SelectMenu
                ariaLabel={i ? t("右侧会话", "Right session") : t("左侧会话", "Left session")}
                value={pair[i]}
                placeholder={t("选择会话", "Select session")}
                options={sessions.map((s) => ({
                  value: s.id,
                  label: s.title || s.id,
                  description: s.id,
                  disabled: pair[1 - i] === s.id,
                }))}
                onSelect={(id) => setPair(i ? [pair[0], id] : [id, pair[1]])}
              />
            </div>
          ))}
        {kind === "watch" && sessions.length < 2 && (
          <Button onClick={() => change("session")}>
            {t("会话不足，先新建会话", "Create another session first")}
          </Button>
        )}
        {kind === "commands" &&
          actions.map((a) => (
            <button
              key={a.label}
              className="block w-full rounded-md p-2 text-left hover:bg-surface-muted"
              onClick={() => {
                close();
                a.run();
              }}
            >
              {a.label}
            </button>
          ))}
        {kind === "link" && (
          <div>
            <Hint label={t("创建一条新的独立会话", "Start an independent session")}>
              <button
                onClick={() => change("session")}
                className="flex items-center gap-2 rounded-md p-2 hover:bg-surface-muted"
              >
                <Plus size={14} />
                {titles.session}
              </button>
            </Hint>
            {independent.map((s) => (
              <button
                key={s.id}
                disabled={busy}
                className="block w-full rounded-md p-2 text-left hover:bg-surface-muted"
                onClick={() => void save(s.id)}
              >
                {s.title} · {s.id.slice(-6)}
              </button>
            ))}
          </div>
        )}
        {kind === "plan" && (
          <>
            <Input
              autoFocus
              className="w-full"
              aria-label={t("筛选", "Filter")}
              value={query}
              placeholder={t("搜索…", "Search…")}
              onChange={(e) => setQuery(e.target.value)}
            />
            {!rows.length && <p>{t("没有匹配的记录", "No matching items")}</p>}
            {!nodes.length && (
              <Button
                onClick={() => {
                  close();
                  useWorkspaceStore.getState().showDeskTool("canvas");
                }}
              >
                {t("先在画布中添加节点", "Add a canvas node first")}
              </Button>
            )}
            <div className="max-h-64 overflow-y-auto">
              {rows.map((row) =>
                (
                  <label key={row.id} className="flex gap-2 p-2">
                    <input
                      type="checkbox"
                      checked={ids.includes(row.id)}
                      onChange={(e) =>
                        setIds(e.target.checked ? [...ids, row.id] : ids.filter((id) => id !== row.id))
                      }
                    />
                    {row.title}
                  </label>
                ),
              )}
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}
