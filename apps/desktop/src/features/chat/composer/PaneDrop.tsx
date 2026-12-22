import { Paperclip } from "lucide-react";
import { useEffect, useState, type RefObject } from "react";
import { createPortal } from "react-dom";

export function PaneDrop({ card, upload, zh }: {
  card: RefObject<HTMLElement | null>; upload: (files: File[]) => void; zh: boolean;
}) {
  const [overlay, setOverlay] = useState<HTMLElement>();
  useEffect(() => {
    const pane = card.current?.closest<HTMLElement>(".mc-chat-pane") ?? card.current;
    if (!pane) return;
    const reset = () => setOverlay(undefined);
    function handle(e: DragEvent) {
      const data = e.dataTransfer;
      if (!data || (!data.types?.includes("Files") && !data.files?.length)) return;
      const owner = (e.target as Element).closest(".mc-chat-pane");
      if (owner && owner !== pane) return;
      e.preventDefault();
      if (e.type === "drop") {
        e.stopPropagation();
        reset();
        upload(Array.from(data.files));
      } else if (e.type === "dragleave") {
        if (!pane?.contains(e.relatedTarget as Node | null)) reset();
      } else {
        data.dropEffect = "copy";
        setOverlay(pane ?? undefined);
      }
    }
    const types = ["dragenter", "dragover", "dragleave", "drop"] as const;
    for (const type of types) pane.addEventListener(type, handle, true);
    window.addEventListener("dragend", reset);
    window.addEventListener("drop", reset);
    return () => {
      for (const type of types) pane.removeEventListener(type, handle, true);
      window.removeEventListener("dragend", reset);
      window.removeEventListener("drop", reset);
    };
  }, [card, upload]);
  return overlay && createPortal(<div className="mc-drop-overlay" role="status">
    <Paperclip size={16} />{zh ? "松开以添加图片或文件附件" : "Drop images or files to attach"}
  </div>, overlay);
}
