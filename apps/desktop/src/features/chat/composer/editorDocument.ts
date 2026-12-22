import type { Editor, JSONContent } from "@tiptap/react";
import type { Node } from "@tiptap/pm/model";
import { pillContent, type Pill } from "./editorPills";
import { useComposerMediaStore as media, type ComposerAttachmentItem, type ComposerMemoryRef } from "./useComposerMediaStore";

export function plainContent(text: string): JSONContent[] {
  const content: JSONContent[] = [];
  for (const [index, line] of text.split(/\r?\n/).entries()) {
    if (index) content.push({ type: "hardBreak" });
    if (line) content.push({ type: "text", text: line });
  }
  return content;
}

export function plainDoc(text: string) {
  return { type: "doc", content: [{ type: "paragraph", content: plainContent(text) }] };
}

function mediaNodes(doc: Node) {
  const nodes = new Map<string, { pill: Pill; positions: number[] }>();
  doc.descendants((node, pos) => {
    const pill: Pill | undefined = node.attrs.pill;
    if (!pill) return;
    const id = pill.type === "memoryRef" ? pill.ref.nodeId : "item" in pill ? pill.item.id : null;
    if (!id) return;
    const entry = nodes.get(id) ?? { pill, positions: [] };
    entry.positions.push(pos);
    nodes.set(id, entry);
  });
  return nodes;
}

// Include undo/redo and range deletions. Multiple mentions can share one payload.
export function mediaChanged(session: string, before: Node, after: Node) {
  const previous = mediaNodes(before);
  const next = mediaNodes(after);
  for (const [id, { pill }] of previous) {
    if (next.has(id)) continue;
    if (pill.type === "memoryRef") media.getState().removeMemoryRef(session, id);
    else media.getState().removeAttachment(session, id);
  }
  for (const [id, { pill }] of next) {
    if (previous.has(id)) continue;
    if (pill.type === "memoryRef") media.getState().addMemoryRef(session, pill.ref);
    else if ("item" in pill) media.getState().addAttachment(session, pill.item);
  }
}

export function reconcileMedia(editor: Editor, attachments: ComposerAttachmentItem[], refs: ComposerMemoryRef[]) {
  const nodes = mediaNodes(editor.state.doc);
  const tr = editor.state.tr;
  const desired = new Map<string, Pill>();
  let number = 0;
  for (const item of attachments) {
    if (item.kind === "image") desired.set(item.id, { type: "imageRef", item, number: ++number });
    if (item.pastedText) desired.set(item.id, { type: "pastedText", item, text: item.pastedText });
  }
  for (const ref of refs) desired.set(ref.nodeId, { type: "memoryRef", ref });
  for (const [id, { positions, pill }] of nodes) {
    const replacement = desired.get(id);
    for (const pos of positions) {
      const at = tr.mapping.map(pos);
      if (!replacement) tr.delete(at, at + 1);
      else if (replacement.type === "imageRef" && pill.type === "imageRef" && replacement.number !== pill.number) {
        tr.setNodeMarkup(at, undefined, { pill: replacement });
      }
    }
    desired.delete(id);
  }
  for (const pill of desired.values()) {
    tr.insert(tr.selection.to, editor.schema.nodeFromJSON(pillContent(pill)));
  }
  if (tr.docChanged) editor.view.dispatch(tr.setMeta("mediaSync", true).setMeta("addToHistory", false));
}
