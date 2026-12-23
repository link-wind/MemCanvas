import { ChevronDown, ChevronUp, X } from "lucide-react";
import type { useThreadFind } from "./useThreadFind";

export function ThreadFindBar({ find, zh }: { find: ReturnType<typeof useThreadFind>; zh: boolean }) {
  if (!find.open) return null;
  const label = zh ? "在对话中查找" : "Find in thread";
  return <div className="mc-thread-find" role="search">
    <input autoFocus ref={find.input} placeholder={label} aria-label={label} value={find.query}
      onChange={e => find.change(e.target.value)} onKeyDown={e => {
        if (e.key === "Enter" && !e.nativeEvent.isComposing) {
          e.preventDefault();
          find.step(e.shiftKey ? -1 : 1);
        }
      }} />
    <output>{find.total ? find.index + 1 : 0} / {find.total}</output>
    <button disabled={!find.total} aria-label={zh ? "上一个" : "Previous"} onClick={() => find.step(-1)}><ChevronUp /></button>
    <button disabled={!find.total} aria-label={zh ? "下一个" : "Next"} onClick={() => find.step(1)}><ChevronDown /></button>
    <button aria-label={zh ? "关闭查找" : "Close find"} onClick={find.close}><X /></button>
  </div>;
}
