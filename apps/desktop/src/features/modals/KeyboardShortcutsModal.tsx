import { Dialog } from "../../components/ui";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

interface ShortcutGroup {
  titleZh: string;
  titleEn: string;
  items: Array<{ keys: string[]; zh: string; en: string }>;
}

const SHORTCUT_GROUPS: ShortcutGroup[] = [
  {
    titleZh: "全局与视图",
    titleEn: "Global & Layout",
    items: [
      { keys: ["⌘", "K"], zh: "搜索任务和会话，独立页面打开命令面板", en: "Search chats and tasks, or commands on separate pages" },
      { keys: ["⌘", "⇧", "K"], zh: "打开命令面板与跨画布搜索", en: "Open Command Palette & Search" },
      { keys: ["⌘", ","], zh: "打开设置", en: "Open settings" },
      { keys: ["["], zh: "展开 / 折叠左侧边栏", en: "Toggle Left Sidebar" },
      { keys: ["]"], zh: "展开 / 折叠右侧面板", en: "Toggle Right Inspector" },
      { keys: ["F"], zh: "适配全部节点到当前视野", en: "Fit Canvas to View" },
      { keys: ["?"], zh: "显示 / 关闭快捷键速查", en: "Show / Hide Shortcuts" },
    ],
  },
  {
    titleZh: "画布编辑与连线",
    titleEn: "Canvas Editing",
    items: [
      { keys: ["N"], zh: "快速新建语义节点", en: "Quick Add Semantic Node" },
      { keys: ["L"], zh: "从选中节点发起连线", en: "Start Link Mode from Selected Node" },
      { keys: ["Shift", "拖拽"], zh: "框选多个节点（可一键折叠胶囊）", en: "Marquee Multi-Select (Batch Pack)" },
      { keys: ["⌫"], zh: "归档删除所选节点", en: "Archive Selected Node(s)" },
      { keys: ["⌘", "Z"], zh: "撤销画布变更", en: "Undo Canvas Edit" },
      { keys: ["⌘", "⇧", "Z"], zh: "重做画布变更", en: "Redo Canvas Edit" },
      { keys: ["Esc"], zh: "退出连线 / 波及 / 回放 / 关闭浮层", en: "Exit Mode or Dismiss Overlay" },
    ],
  },
  {
    titleZh: "历史回放与 Agent",
    titleEn: "Timeline Replay & Agent",
    items: [
      { keys: ["←", "→"], zh: "历史快照回放翻步", en: "Step Snapshot Replay" },
      { keys: ["⌘", "Enter"], zh: "发送 Agent 指令或直接批准写入", en: "Send Agent Prompt or Approve Write" },
    ],
  },
];

export function KeyboardShortcutsModal() {
  const open = useModalStore((s) => s.shortcutsModalOpen);
  const close = useModalStore((s) => s.closeShortcutsModal);
  const locale = useWorkspaceStore((s) => s.locale);
  const zh = locale === "zh";

  return (
    <Dialog
      open={open}
      onClose={close}
      size="sm"
      title={zh ? "键盘快捷键" : "Keyboard Shortcuts"}
      description={zh ? "工作台、会话与项目画布" : "Workbench, chats and project canvas"}
      closeLabel={zh ? "关闭快捷键速查" : "Close shortcuts"}
    >
      <ShortcutList zh={zh} />
    </Dialog>
  );
}

export function ShortcutList({ zh }: { zh: boolean }) {
  return (
      <div className="divide-y divide-border-subtle px-5 py-3">
        {SHORTCUT_GROUPS.map((group) => (
          <section key={group.titleEn} className="py-3 first:pt-1 last:pb-1">
            <h2 className="m-0 mb-2 text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
              {zh ? group.titleZh : group.titleEn}
            </h2>
            <ul className="m-0 list-none space-y-1.5 p-0">
              {group.items.map((item) => (
                <li
                  key={item.en}
                  className="flex items-center justify-between gap-3 text-[13px] text-ink-secondary"
                >
                  <span>{zh ? item.zh : item.en}</span>
                  <span className="inline-flex shrink-0 items-center gap-1">
                    {item.keys.map((keyLabel) => (
                      <kbd
                        key={keyLabel}
                        className="inline-flex min-w-6 items-center justify-center rounded-sm border border-border-default bg-surface-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium text-ink-primary shadow-[0_1px_0_var(--color-border-default)]"
                      >
                        {keyLabel}
                      </kbd>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
  );
}
