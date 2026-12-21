import { useEffect, useState } from "react";
import type { AgentModelCatalogEntry, CodingAgentId } from "../../api/types";
import { Input, SelectMenu } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export type BotDefaults = {
  default_agent: CodingAgentId | null;
  default_model: string | null;
  default_effort: string | null;
};

export function BotDefaultsFields({
  value,
  onChange,
  zh,
}: {
  value: BotDefaults;
  onChange: (next: BotDefaults) => void;
  zh: boolean;
}) {
  const client = useWorkspaceStore((s) => s.client);
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const preferred = useWorkspaceStore((s) => s.preferredCodingAgent);
  const [catalog, setCatalog] = useState<AgentModelCatalogEntry[]>([]);

  useEffect(() => {
    let live = true;
    void client?.getCodingCatalog?.().then((rows) => {
      if (live) setCatalog(rows);
    }).catch(() => {});
    return () => {
      live = false;
    };
  }, [client]);

  const t = (cn: string, en: string) => (zh ? cn : en);
  const effectiveAgent = value.default_agent ?? preferred;
  const entry = catalog.find((item) => item.agent_id === effectiveAgent);
  const models = entry?.models ?? [];
  const selectedModel = models.find((m) => m.id === value.default_model)
    ?? models.find((m) => m.is_default);
  const efforts = selectedModel?.efforts ?? [];

  return (
    <div className="space-y-2.5 rounded-md border border-border-subtle p-3">
      <p className="text-xs font-medium text-ink-secondary">
        {t("默认模型配置（新建对话与子任务默认继承）", "Default agent & model")}
      </p>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs">{t("默认执行器", "Default agent")}</span>
        <SelectMenu
          size="sm"
          ariaLabel={t("默认执行器", "Default agent")}
          value={value.default_agent ?? ""}
          options={[
            { value: "", label: t("沿用项目默认", "Project default") },
            ...agents.map((a) => ({
              value: a.id,
              label: a.name + (a.available ? "" : t("（未检测到）", " (unavailable)")),
            })),
          ]}
          onSelect={(next) =>
            onChange({
              default_agent: (next || null) as CodingAgentId | null,
              default_model: null,
              default_effort: null,
            })
          }
        />
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs">{t("默认模型", "Default model")}</span>
        {models.length > 0 ? (
          <SelectMenu
            size="sm"
            ariaLabel={t("默认模型", "Default model")}
            value={value.default_model ?? ""}
            options={[
              { value: "", label: t("沿用 CLI 默认", "CLI default") },
              ...models.map((m) => ({ value: m.id, label: m.label || m.id })),
            ]}
            onSelect={(next) =>
              onChange({
                ...value,
                default_model: next || null,
                default_effort: null,
              })
            }
          />
        ) : (
          <Input
            aria-label={t("默认模型", "Default model")}
            className="max-w-44"
            placeholder={t("沿用 CLI 默认", "CLI default")}
            value={value.default_model ?? ""}
            onChange={(e) => onChange({ ...value, default_model: e.target.value.trim() || null })}
          />
        )}
      </div>
      {efforts.length > 0 && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs">{t("默认推理力度", "Default effort")}</span>
          <SelectMenu
            size="sm"
            ariaLabel={t("默认推理力度", "Default effort")}
            value={value.default_effort ?? ""}
            options={[
              { value: "", label: t("默认", "Default") },
              ...efforts.map((ef) => ({ value: ef, label: ef })),
            ]}
            onSelect={(next) => onChange({ ...value, default_effort: next || null })}
          />
        </div>
      )}
    </div>
  );
}
