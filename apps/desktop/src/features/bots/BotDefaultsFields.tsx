import { useAgentCatalogEntry } from "../../stores/useCatalogStore";
import type { CodingAgentId } from "../../api/types";
import { Input, SelectMenu } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { rememberedModel, resolveModel } from "../modelCatalog";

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
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const preferred = useWorkspaceStore((s) => s.lastUsedAgent ?? s.preferredCodingAgent);
  const t = (cn: string, en: string) => (zh ? cn : en);
  const effectiveAgent = value.default_agent ?? preferred;
  const entry = useAgentCatalogEntry(effectiveAgent);
  const models = entry?.models ?? [];
  const lastModel = useWorkspaceStore(s => s.lastUsedModels[effectiveAgent]);
  const selectedModel = resolveModel(entry, value.default_model || rememberedModel(entry, lastModel));
  const efforts = selectedModel?.efforts ?? [];
  const custom = value.default_model && !selectedModel ? value.default_model : null;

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
            { value: "", label: t("自动（上次所选）", "Auto (last used)") },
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
        <SelectMenu
          size="sm"
          ariaLabel={t("默认模型", "Default model")}
          value={value.default_model ?? ""}
          options={[
            { value: "", label: t("自动（上次所选）", "Auto (last used)") },
            ...(custom ? [{ value: custom, label: custom }] : []),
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
      </div>
      {entry?.supports_custom_model !== false && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs">{t("自定义模型 ID", "Custom model ID")}</span>
          <Input
            aria-label={t("自定义模型 ID", "Custom model ID")}
            className="max-w-44"
            placeholder={t("自动（上次所选）", "Auto (last used)")}
            value={value.default_model ?? ""}
            onChange={(e) =>
              onChange({ ...value, default_model: e.target.value.trim() || null, default_effort: null })
            }
          />
        </div>
      )}
      {(efforts.length > 0 || value.default_effort) && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs">{t("默认推理力度", "Default effort")}</span>
          <SelectMenu
            size="sm"
            ariaLabel={t("默认推理力度", "Default effort")}
            value={value.default_effort ?? ""}
            options={[
              { value: "", label: t("默认", "Default") },
              ...(value.default_effort && !efforts.includes(value.default_effort)
                ? [{ value: value.default_effort, label: value.default_effort }] : []),
              ...efforts.map((ef) => ({ value: ef, label: ef })),
            ]}
            onSelect={(next) => onChange({ ...value, default_effort: next || null })}
          />
        </div>
      )}
    </div>
  );
}
