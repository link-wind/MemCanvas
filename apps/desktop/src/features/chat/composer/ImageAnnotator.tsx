import { useEffect, useRef, useState, type PointerEvent } from "react";
import { Button } from "../../../components/ui";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { reportError } from "../../agents/dispatch";
import type { ComposerAttachmentItem } from "./useComposerMediaStore";

type Point = { x: number; y: number };
type Mark = { start: Point; end: Point };

function draw(canvas: HTMLCanvasElement, image: HTMLImageElement, marks: Mark[]) {
  const ctx = canvas.getContext("2d");
  if (!ctx || !image.naturalWidth) return false;
  const width = canvas.width = image.naturalWidth;
  const height = canvas.height = image.naturalHeight;
  ctx.drawImage(image, 0, 0);
  const radius = Math.min(width / 4, height / 4, Math.max(8, width / 44, height / 38));
  const theme = getComputedStyle(document.documentElement);
  const accent = theme.getPropertyValue("--color-accent-link");
  const ink = theme.getPropertyValue("--color-accent-primary-ink");
  ctx.lineWidth = radius / 5;
  ctx.font = `bold ${radius * 1.2}px sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  marks.forEach(({ start, end }, i) => {
    const x = Math.min(start.x, end.x) * width;
    const y = Math.min(start.y, end.y) * height;
    const w = Math.abs(end.x - start.x) * width;
    const h = Math.abs(end.y - start.y) * height;
    const cx = Math.min(width - radius, Math.max(radius, x));
    const cy = Math.min(height - radius, Math.max(radius, y));
    ctx.strokeStyle = ctx.fillStyle = accent;
    if (w > radius && h > radius) ctx.strokeRect(x, y, w, h);
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, 2 * Math.PI);
    ctx.fill();
    ctx.fillStyle = ink;
    ctx.fillText(String(i + 1), cx, cy);
  });
  return true;
}

function point(e: PointerEvent<HTMLCanvasElement>) {
  const rect = e.currentTarget.getBoundingClientRect();
  const clamp = (value: number) => Math.min(1, Math.max(0, value));
  return { x: clamp((e.clientX - rect.left) / rect.width), y: clamp((e.clientY - rect.top) / rect.height) };
}

export function ImageAnnotator({ item, canvasId, zh, save }: {
  item: ComposerAttachmentItem; canvasId: string; zh: boolean; save: (file: File) => void;
}) {
  const client = useWorkspaceStore(s => s.client);
  const [url, setUrl] = useState(item.localPreviewUrl);
  const [annotate, toggle] = useState(false);
  const [marks, setMarks] = useState<Mark[]>([]);
  const [drag, setDrag] = useState<Mark>();
  const [busy, setBusy] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (item.localPreviewUrl || !client?.fetchComposerAttachmentBlobUrl) return;
    let disposed = false;
    let blob: string;
    void client.fetchComposerAttachmentBlobUrl(canvasId, item.id).then(src => {
      if (disposed) URL.revokeObjectURL(src);
      else setUrl(blob = src);
    }).catch(reportError);
    return () => { disposed = true; if (blob) URL.revokeObjectURL(blob); };
  }, [canvasId, client, item]);
  useEffect(() => {
    if (annotate && canvas.current && image.current)
      draw(canvas.current, image.current, drag ? [...marks, drag] : marks);
  }, [marks, drag, annotate, url]);

  function exportCopy() {
    const copy = document.createElement("canvas");
    if (!image.current || !draw(copy, image.current, marks)) return;
    setBusy(true);
    try {
      copy.toBlob(blob => {
        setBusy(false);
        if (blob) save(new File([blob], item.name.replace(/\.[^.]+$/, "") + "-annotated.png", { type: "image/png" }));
        else reportError(new Error(zh ? "标注导出失败" : "Annotation export failed"));
      }, "image/png");
    } catch (error) {
      setBusy(false);
      reportError(error);
    }
  }

  return <>
    <div className="flex flex-wrap items-center gap-1 pb-2">
      <Button size="xs" aria-pressed={annotate} onClick={() => toggle(!annotate)}>{zh ? "标注" : "Annotate"}</Button>
      {annotate && <>
        <Button size="xs" disabled={!marks.length} onClick={() => setMarks(marks.slice(0, -1))}>{zh ? "撤销" : "Undo"}</Button>
        <Button size="xs" disabled={!marks.length} onClick={() => setMarks([])}>{zh ? "清空" : "Clear"}</Button>
        <Button size="xs" variant="primary" disabled={!marks.length || busy} onClick={exportCopy}>
          {zh ? "保存标注副本" : "Save annotated copy"}
        </Button>
      </>}
    </div>
    <img ref={image} hidden={annotate} src={url || client?.composerAttachmentUrl?.(canvasId, item.id)}
      alt={item.name} className="max-h-[60vh] max-w-full rounded-md object-contain"
      onLoad={() => { if (canvas.current && image.current) draw(canvas.current, image.current, marks); }} />
    {annotate && <canvas ref={canvas} aria-label={zh ? "点击编号，拖动画框" : "Click to number, drag to box"}
      className="max-h-[58vh] max-w-full self-center touch-none cursor-crosshair rounded-md"
      onPointerDown={e => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        setDrag({ start: point(e), end: point(e) });
      }}
      onPointerMove={e => { if (drag) setDrag({ ...drag, end: point(e) }); }}
      onPointerCancel={() => setDrag(undefined)}
      onPointerUp={e => {
        if (drag) setMarks([...marks, { ...drag, end: point(e) }]);
        setDrag(undefined);
      }} />}
  </>;
}
