import { ChevronRight, FolderOpen, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { CodingAgentId } from "../../api/types";
import { isImeComposing, SettingsGroup } from "../../components/ui";
import { useModalStore, type SettingsModalTab } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { ShortcutList } from "../modals/KeyboardShortcutsModal";
import { AgentAccounts } from "./AgentAccounts";
import { SettingsNavigation, settingsPanes } from "./SettingsNavigation";
import {
  BackupTab,
  cliIds,
  CodingTab,
  Feedback,
  GeneralPane,
  MemoryTab,
  type Translate,
} from "./SettingsPanes";
import "./settings.css";

function Pane({ id, t, choose }: { id: SettingsModalTab; t: Translate; choose: (id: SettingsModalTab, target?: string) => void }) {
  const api = useWorkspaceStore(s => s.client);
  const zh = useWorkspaceStore(s => s.locale === "zh");
  if (id === "general") return <GeneralPane t={t} />;
  if (id === "shortcuts") {
    return (
      <SettingsGroup data-setting="shortcuts">
        <div className="prefs-card-body">
          <ShortcutList zh={zh} />
        </div>
      </SettingsGroup>
    );
  }
  if (!api) return <Feedback message={t("正在连接服务…", "Connecting to server…")} />;
  if (id === "accounts") return <AgentAccounts api={api} t={t} configure={cid => choose("coding", "cli-" + cid)} />;
  if (id === "memory") return <MemoryTab api={api} t={t} />;
  if (id === "coding") return <CodingTab api={api} t={t} />;
  return <BackupTab t={t} />;
}

function SettingsContent({ t }: { t: Translate }) {
  const tab = useModalStore(s => s.settingsModalTab);
  const openTab = useModalStore(s => s.openSettingsModal);
  const zh = useWorkspaceStore(s => s.locale === "zh");
  const workspace = useWorkspaceStore(s => s.workspace);
  const [visited, setVisited] = useState<SettingsModalTab[]>([tab]);
  const item = useModalStore(s => s.settingsItem);
  const [location, setLocation] = useState<{ id: SettingsModalTab; target: string } | undefined>(
    () => tab === "coding" && item && cliIds.some(id => id === (item as CodingAgentId)) ? { id: tab, target: "cli-" + item } : undefined
  );
  const content = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!location || location.id !== tab || !content.current) return;
    const panel = content.current;
    // CLI preferences may arrive after a search jump.
    let located: HTMLElement | undefined;
    const focusTarget = () => {
      const row = panel.querySelector<HTMLElement>('[data-setting="' + location.target + '"]');
      if (!row) return false;
      if (row instanceof HTMLDetailsElement) row.open = true;
      row.scrollIntoView?.({ block: "nearest" });
      located = row;
      row.setAttribute("data-located", "");
      const field = row.querySelector<HTMLElement>("button[aria-pressed=true]") ??
        row.querySelector<HTMLElement>("input:enabled, textarea:enabled, button:enabled");
      if (!field) row.tabIndex = -1;
      (field ?? row).focus({ preventScroll: true });
      return true;
    };
    // A late response must not pull the user back after they move focus.
    const search = panel.closest(".prefs-layout")?.querySelector<HTMLInputElement>(".prefs-search input");
    const previousFocus = document.activeElement?.closest(".prefs-layout") ? document.activeElement : search;
    const previousQuery = search?.value;
    const observer = new MutationObserver(() => {
      if (document.activeElement !== previousFocus || previousQuery !== search?.value || focusTarget()) observer.disconnect();
    });
    if (!focusTarget()) observer.observe(panel, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["data-setting"],
    });
    return () => {
      observer.disconnect();
      located?.removeAttribute("data-located");
    };
  }, [location, tab]);

  const current = settingsPanes.find(p => p.id === tab)!;
  const close = useModalStore(s => s.closeSettingsModal);
  function choose(id: SettingsModalTab, target?: string) {
    setVisited(prev => prev.includes(id) ? prev : [...prev, id]);
    setLocation(target ? { id, target } : undefined);
    openTab(id);
  }
  return <main aria-label={t("设置", "Settings")} className="prefs-layout" onKeyDown={e => {
    if (e.defaultPrevented || isImeComposing(e) || document.querySelector("dialog[open], .mc-popover-menu")) return;
    if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      const search = e.currentTarget.querySelector<HTMLInputElement>(".prefs-search input");
      search?.focus();
      search?.select();
    }
  }}>
    <div className="prefs-titlebar" data-tauri-drag-region />
    <SettingsNavigation zh={zh} tab={tab} choose={choose} />
    <div className="prefs-content" ref={content}>
      <div className="prefs-breadcrumb" data-tauri-drag-region>
        {t("设置", "Settings")}<ChevronRight size={14} /><strong>{zh ? current.zh : current.en}</strong>
        <button aria-label={t("关闭设置", "Close settings")} onClick={close}><X size={17} /></button>
      </div>
      {settingsPanes.map(({ id, zh: cn, en, group }) => {
        const active = id === tab;
        return <section role="tabpanel" id={"prefs-" + id} aria-label={zh ? cn : en}
          tabIndex={0} key={id} hidden={!active}>
          <header><h2>{id === "accounts" ? t("AI 账户", "AI accounts") : zh ? cn : en}</h2>
            {id === "accounts" && <span>{t("当前设备", "This device")}</span>}
            {(group === "project" || id === "coding") && <span title={workspace?.workspace_dir}><FolderOpen size={14} /><b>{workspace?.name || t("当前项目", "Current project")}</b></span>}
          </header>
          {/* Preserve drafts, but never reuse restore authorization or background account probes. */}
          {(active || (id !== "advanced" && id !== "accounts" && visited.includes(id))) && <Pane id={id} t={t} choose={choose} />}
        </section>;
      })}
    </div>
  </main>;
}

export function SettingsPage() {
  const workspaceDir = useWorkspaceStore(s => s.workspace?.workspace_dir);
  const locale = useWorkspaceStore(s => s.locale);
  const t: Translate = (zh, en) => locale === "zh" ? zh : en;
  return <SettingsContent key={workspaceDir} t={t} />;
}
