import { useCallback, useEffect, useState } from "react";
import { ChevronDown, Plus, Power } from "lucide-react";
import type { AutomationRuleRecord } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";

export function AutomationRulesSection({ canvasId, zh }: { canvasId: string; zh: boolean }) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  const client = useWorkspaceStore((s) => s.client);
  const [rules, setRules] = useState<AutomationRuleRecord[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!client) return;
    try {
      setRules(await client.listAutomationRules(canvasId));
    } catch {
      /* Ignore transient errors on initial load */
    }
  }, [canvasId, client]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  async function addPreset(kind: "fail_reminder" | "verify_memory") {
    if (!client || busy) return;
    setBusy(true);
    try {
      await client.createAutomationRule(canvasId, {
        name:
          kind === "fail_reminder"
            ? t("失败生成提醒", "Failure reminder")
            : t("验收生成记忆草稿", "Draft memory on verify"),
        event_type: kind === "fail_reminder" ? "attempt.failed" : "item.verified",
        action_type: kind === "fail_reminder" ? "reminder" : "draft_memory_candidate",
        enabled: true,
      });
      await load();
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }

  async function toggleRule(rule: AutomationRuleRecord) {
    if (!client || busy) return;
    setBusy(true);
    try {
      await client.updateAutomationRule(rule.id, { enabled: !rule.enabled });
      await load();
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details
      className="desk-group"
      open={open}
      onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary>
        <ChevronDown />
        {t("本地规则", "Local rules")}
        {rules.length > 0 && <small className="ml-auto">{rules.filter((r) => r.enabled).length}/{rules.length}</small>}
      </summary>
      <div className="space-y-1.5 px-2 py-1 text-[11px]">
        <p className="text-ink-muted">
          {t("仅产生提醒或待审记忆草稿，不执行、不授权、不合入。", "Reminders & pending drafts only. Never runs, approves, or merges.")}
        </p>
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            className="desk-link"
            disabled={busy}
            onClick={() => void addPreset("fail_reminder")}
          >
            <Plus size={12} /> {t("失败提醒", "Fail reminder")}
          </button>
          <button
            type="button"
            className="desk-link"
            disabled={busy}
            onClick={() => void addPreset("verify_memory")}
          >
            <Plus size={12} /> {t("验收草稿", "Verify draft")}
          </button>
        </div>
        {rules.map((r) => (
          <div key={r.id} className="rounded border border-border-subtle p-1.5" data-rule={r.id}>
            <div className="flex items-center gap-1">
              <strong className="truncate">{r.name}</strong>
              <span className="text-[10px] text-ink-muted">{r.event_type}</span>
              <button
                type="button"
                className="ml-auto inline-flex items-center gap-0.5 text-[10px] text-accent-link hover:underline"
                disabled={busy}
                onClick={() => void toggleRule(r)}
              >
                <Power size={10} /> {r.enabled ? t("停用", "Disable") : t("启用", "Enable")}
              </button>
            </div>
            {r.recent_results.slice(0, 2).map((res) => (
              <p key={res.id} className="mt-0.5 truncate text-[10px] text-ink-muted" title={res.summary}>
                · {res.summary}
              </p>
            ))}
          </div>
        ))}
      </div>
    </details>
  );
}
