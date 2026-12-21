import { ArrowDown } from "lucide-react";

export function JumpToLatestButton({
  visible,
  unread = 0,
  zh,
  onClick,
}: {
  visible: boolean;
  unread?: number;
  zh: boolean;
  onClick: () => void;
}) {
  if (!visible) return null;
  const label = unread > 0
    ? (zh ? `${unread} 条新消息 · 回到底部` : `${unread} new · Jump to latest`)
    : (zh ? "回到底部" : "Jump to latest");
  return (
    <button type="button" className="desk-jump mc-jump-latest" onClick={onClick} aria-label={label}>
      <ArrowDown size={14} />
      <span>{label}</span>
    </button>
  );
}
