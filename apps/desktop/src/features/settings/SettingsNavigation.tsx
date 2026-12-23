import { useRef, useState, type KeyboardEvent } from "react";
import { ArrowLeft, UserRoundCog, Bot, DatabaseBackup, Keyboard, NotebookText, Search, Settings2, X } from "lucide-react";
import { useModalStore, type SettingsModalTab } from "../../stores/useModalStore";
import { isImeComposing } from "../../components/ui";

export const settingsPanes = [
  { id: "general", icon: Settings2, zh: "常规", en: "General", group: "app" },
  { id: "shortcuts", icon: Keyboard, zh: "快捷键", en: "Shortcuts", group: "app" },
  { id: "coding", icon: Bot, zh: "本机 Agent", en: "Local agents", group: "agents" },
  { id: "accounts", icon: UserRoundCog, zh: "AI 提供商账户", en: "AI provider accounts", group: "agents" },
  { id: "memory", icon: NotebookText, zh: "项目记忆", en: "Project Memory", group: "project" },
  { id: "advanced", icon: DatabaseBackup, zh: "导出与备份", en: "Export & Backup", group: "project" },
] as const;

// Index curated labels only. Never search form values, filenames, keys or project content.
const index: [SettingsModalTab, string, string, string, string][] = [
  ["general", "theme", "外观主题", "Appearance", "深色 浅色 暗色 颜色 跟随系统 light dark system theme"],
  ["general", "language", "界面语言", "Language", "简体中文 英文 English Chinese"],
  ["general", "startup", "默认启动入口", "Default landing page", "bot 主页 启动 打开 画布 start canvas home"],
  ["general", "inspect", "单击显示节点详情", "Inspect nodes on click", "编辑 右栏 画布 双击 canvas inspector"],
  ["general", "minimap", "画布小地图", "Canvas minimap", "导航 缩略图 map"],
  ["coding", "agent", "默认 Agent", "Default agent", "本地 默认编码代理 模型 服务 连接 编码工具 CLI model local login 登录"],
  ["coding", "refresh", "重新检测", "Scan again", "安装 版本 路径 检查 installed tools version"],
  ["coding", "drift", "自动检测代码漂移", "Automatic drift checks", "git 同步 sync"],
  ["coding", "mcp", "宿主机 MCP 服务", "Host MCP servers", "stdio HTTP memcanvas"],
  ["coding", "paths", "CLI 可执行文件路径", "CLI executable paths", "命令行"],
  ["coding", "cli-codex", "Codex 路径", "Codex path", "CLI"],
  ["coding", "cli-claude", "Claude Code 路径", "Claude Code path", "CLI"],
  ["coding", "cli-agy", "Antigravity 路径", "Antigravity path", "CLI agy"],
  ["coding", "cli-custom", "自定义命令路径", "Custom command path", "CLI"],
  ["coding", "cli-dsh", "DSH 路径", "DSH path", "CLI"],
  ["accounts", "accounts", "AI 账户", "AI accounts", "用量 额度 登录 订阅 供应商 usage subscription login"],
  ["memory", "memory", "编辑项目记忆", "Edit project memory", "memory.md 长期记忆 知识"],
  ["advanced", "export", "导出画布", "Canvas export", "markdown mermaid md 复制 下载"],
  ["advanced", "backup", "工作区备份", "Workspace backup", "zip 下载 download"],
  ["advanced", "restore", "从 ZIP 恢复", "Restore from ZIP", "还原 覆盖 导入 import"],
  ["shortcuts", "shortcuts", "键盘快捷键", "Keyboard shortcuts", "按键 命令面板 撤销 搜索 undo command palette hotkeys"],
];

interface NavigationProps {
  zh: boolean;
  tab: SettingsModalTab;
  choose: (next: SettingsModalTab, target?: string) => void;
}

export function SettingsNavigation({ zh, tab, choose }: NavigationProps) {
  const [query, setQuery] = useState("");
  const [match, setMatch] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const q = query.trim().toLowerCase();
  const matches = index.filter(([id, ...fields]) => {
    const pane = settingsPanes.find(p => p.id === id)!;
    const text = [...fields, pane.zh, pane.en].join(" ").toLowerCase();
    return q.split(/\s+/).every(term => text.includes(term));
  });
  function clear() {
    setQuery("");
    setMatch(0);
    input.current?.focus();
  }
  function select(i: number) {
    const item = matches[i];
    if (!item) return;
    clear();
    choose(item[0], item[1]);
  }
  function move(e: KeyboardEvent<HTMLButtonElement>, position: number) {
    const count = settingsPanes.length;
    const next = e.key === "Home" ? 0 : e.key === "End" ? count - 1 :
      e.key === "ArrowDown" ? (position + 1) % count : e.key === "ArrowUp" ? (position + count - 1) % count : -1;
    if (next < 0) return;
    e.preventDefault();
    const id = settingsPanes[next].id;
    choose(id);
    document.getElementById("settings-tab-" + id)?.focus();
  }
  const label = zh ? "搜索设置" : "Search settings";
  return <aside className="prefs-navigation">
    <button className="prefs-back" onClick={() => useModalStore.getState().closeSettingsModal()}>
      <ArrowLeft size={16} />{zh ? "返回应用" : "Back to app"}
    </button>
    <div className="prefs-search">
      <Search size={15} aria-hidden />
      <input type="text" role="searchbox" enterKeyHint="search" ref={input} autoFocus aria-label={label} placeholder={label} value={query}
        aria-controls={q ? "prefs-results" : undefined}
        aria-activedescendant={q && matches.length ? "prefs-result-" + match : undefined}
        onChange={e => { setQuery(e.target.value); setMatch(0); }}
        onKeyDown={e => {
          if (isImeComposing(e)) return;
          // Clear a query first. A second Escape returns to the workbench.
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            if (query) clear();
            else useModalStore.getState().closeSettingsModal();
            return;
          }
          if (!q || !matches.length) return;
          if (e.key === "Enter") { e.preventDefault(); select(match); }
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const next = (match + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
            setMatch(next);
            document.getElementById("prefs-result-" + next)?.scrollIntoView?.({block:"nearest"});
          }
        }} />
      {query && <button aria-label={zh ? "清除搜索" : "Clear search"} onClick={clear}><X size={14} /></button>}
    </div>
    {q && <div id="prefs-results" role="listbox" aria-label={zh ? "匹配的设置" : "Matching settings"}>
      {matches.map(([id,target,cn,en], i) => {
        const pane = settingsPanes.find(p => p.id === id)!;
        return <button key={target} role="option" id={"prefs-result-" + i} aria-selected={match === i}
          onClick={() => select(i)}>
          <span>{zh ? cn : en}</span><small>{zh ? pane.zh : pane.en}</small>
        </button>;
      })}
    </div>}
    {q && !matches.length && <p role="status">{zh ? "没有匹配的设置" : "No matching settings"}</p>}
    <div role="tablist" aria-label={zh ? "设置分类" : "Settings sections"} aria-orientation="vertical" hidden={!!q}>
      {settingsPanes.map(({ id, zh: cn, en, group, icon: Glyph }, i) => <div key={id} role="presentation">
        {settingsPanes[i-1]?.group !== group && <p aria-hidden>{group === "app" ?
          (zh ? "应用" : "Application") : group === "agents" ? (zh ? "智能体" : "Agents") : (zh ? "当前项目" : "Current project")}</p>}
        <button role="tab" id={"settings-tab-" + id} aria-selected={tab === id} tabIndex={tab === id ? 0 : -1}
          aria-controls={"prefs-" + id} onClick={() => choose(id)} onKeyDown={e => move(e,i)}>
          <Glyph size={16} aria-hidden />{zh ? cn : en}
        </button>
      </div>)}
    </div>
  </aside>;
}
