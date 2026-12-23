import { useEffect, useState } from "react";
import type { MemCanvasApiClient } from "../../api/client";
import type { BotTemplate, BotTemplateKey, ComposerSkill, WorkbenchBot } from "../../api/types";
import { Textarea } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const catalogs = new WeakMap<MemCanvasApiClient, Promise<BotTemplate[]>>();

export function useBotTemplates() {
  const client = useWorkspaceStore(s => s.client);
  const [templates, setTemplates] = useState<BotTemplate[]>([]);
  useEffect(() => {
    if (!client?.listBotTemplates) return;
    let current = true;
    const pending = catalogs.get(client) ?? client.listBotTemplates();
    catalogs.set(client, pending);
    void pending.then(rows => { if (current) setTemplates(rows); })
      .catch(() => catalogs.delete(client));
    return () => { current = false; };
  }, [client]);
  return templates;
}

export function personaDraft(bot?: WorkbenchBot) {
  return {
    template_key: bot?.template_key ?? ("custom" as BotTemplateKey),
    role: bot?.role ?? "",
    soul_markdown: bot?.soul_markdown ?? "",
    boundaries: bot?.safety_boundaries?.join("\n") ?? "",
    look_around_focus: bot?.look_around_focus ?? "",
    default_skills: bot?.default_skills ?? [],
  };
}

type Draft = ReturnType<typeof personaDraft>;

export function personaRequest({ boundaries, ...fields }: Draft) {
  return { ...fields, safety_boundaries: boundaries.split("\n").map(s => s.trim()).filter(Boolean) };
}

export function BotPersonaFields({ canvasId, zh, value, onChange, suggestName }: {
  canvasId: string;
  zh: boolean;
  value: Draft;
  onChange: (next: Draft) => void;
  suggestName: (name: string) => void;
}) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const templates = useBotTemplates();
  const client = useWorkspaceStore(s => s.client);
  const [skills, setSkills] = useState<ComposerSkill[]>([]);
  useEffect(() => {
    if (!client?.listComposerSkills) return;
    let current = true;
    void client.listComposerSkills(canvasId).then(rows => { if (current) setSkills(rows); })
      .catch(() => { if (current) setSkills([]); });
    return () => { current = false; };
  }, [client, canvasId]);
  const selected = templates.find(row => row.template_key === value.template_key);
  const bound = value.default_skills;
  const names = [...new Set([...skills.map(s => s.name), ...bound])];
  function apply(template?: BotTemplate) {
    if (!template) return onChange({ ...value, template_key: "custom" });
    suggestName(t(template.label_zh, template.label_en));
    onChange({
      ...value, template_key: template.template_key,
      role: template.role, soul_markdown: template.soul_markdown,
      boundaries: template.safety_boundaries.join("\n"),
    });
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={t("角色模板", "Role template")}>
        {[...templates, undefined].map(row => {
          const key = row?.template_key ?? "custom";
          return <button key={key} type="button" aria-pressed={key === value.template_key}
            onClick={() => apply(row)}
            className="rounded-full border border-border-subtle px-3 py-1 text-xs text-ink-secondary hover:bg-surface-muted aria-pressed:bg-surface-muted aria-pressed:text-ink aria-pressed:font-semibold">
            {row ? t(row.label_zh, row.label_en) : t("自定义", "Custom")}
          </button>;
        })}
      </div>
      <label className="block">
        {t("职责说明", "Role description")}
        <Textarea rows={2} maxLength={400} className="mt-1 w-full" value={value.role}
          onChange={e => onChange({ ...value, role: e.target.value })} />
      </label>
      <label className="block">
        SOUL
        <Textarea rows={4} maxLength={4000} className="mt-1 w-full" value={value.soul_markdown}
          placeholder={selected?.soul_markdown ?? t("描述工作方式和交付要求", "Working style and deliverables")}
          onChange={e => onChange({ ...value, soul_markdown: e.target.value })} />
      </label>
      <label className="block">
        {t("安全边界", "Safety boundaries")}
        {selected?.recommended_permission === "read-only" &&
          <span className="ml-2 text-xs text-ink-secondary">{t("建议只读", "Read-only recommended")}</span>}
        <Textarea rows={2} className="mt-1 w-full" value={value.boundaries}
          placeholder={t("每行一条，最多 12 条，每条 240 字", "One per line, up to 12 lines of 240 characters")}
          onChange={e => onChange({ ...value, boundaries: e.target.value })} />
      </label>
      <label className="block">
        {t("巡检重点", "Patrol focus")}
        <Textarea rows={2} maxLength={600} className="mt-1 w-full" value={value.look_around_focus}
          placeholder={t("深度巡检时优先关注的模块或风险", "Modules or risks to prioritize during deep patrol")}
          onChange={e => onChange({ ...value, look_around_focus: e.target.value })} />
      </label>
      <fieldset className="min-w-0">
        <legend>{t("默认技能", "Default skills")} · {bound.length}/8</legend>
        <div className="mt-1 flex max-h-24 flex-wrap gap-x-4 gap-y-1 overflow-auto text-xs text-ink-secondary">
          {!names.length && t("未找到本地技能", "No local skills found")}
          {names.map(name => {
            const checked = bound.includes(name);
            const skill = skills.find(s => s.name === name);
            return <label key={name} title={skill?.description} className="flex min-w-0 items-center gap-1">
              <input type="checkbox" checked={checked} disabled={!checked && bound.length >= 8}
                onChange={() => onChange({ ...value, default_skills: checked
                  ? bound.filter(s => s !== name) : [...bound, name] })} />
              <span className="[overflow-wrap:anywhere]">${name}{!skill && t("（不可用）", " (unavailable)")}</span>
            </label>;
          })}
        </div>
      </fieldset>
    </>
  );
}
