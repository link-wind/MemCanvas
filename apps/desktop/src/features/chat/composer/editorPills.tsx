import { Node, NodeViewWrapper, ReactNodeViewRenderer, type ReactNodeViewProps } from "@tiptap/react";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Brain, ClipboardList, FileCode2, FileText, GitBranch, Image, Lightbulb, Package } from "lucide-react";
import { Tooltip } from "../../../components/ui";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import type { ComposerAttachmentItem, ComposerMemoryRef } from "./useComposerMediaStore";

export type Pill =
  | { type: "fileRef"; path: string }
  | { type: "memoryRef"; ref: ComposerMemoryRef }
  | { type: "skillRef"; name: string; scope: "project" | "user" }
  | { type: "imageRef"; item: ComposerAttachmentItem; number: number }
  | { type: "pastedText"; item: ComposerAttachmentItem; text: string };

export function fileIcon(path: string) {
  if (/\.(png|gif|jpe?g|webp|svg)$/i.test(path)) return Image;
  return /\.(md|txt|rst|pdf)$/i.test(path) ? FileText : FileCode2;
}

export function memoryIcon(kind?: string) {
  return kind === "decision" ? GitBranch : kind === "idea" ? Lightbulb : Brain;
}

export function pillContent(pill: Pill) {
  return { type: pill.type, attrs: { pill } };
}

// Memory tokens are encoded by serializeOutgoingPrompt, snippets travel as attachments.
export function plainLeaf(node: PMNode, copy = false): string {
  const pill: Pill = node.attrs.pill;
  if (!pill) return node.type.name === "hardBreak" ? "\n" : "";
  switch (pill.type) {
    case "fileRef": return "@" + pill.path;
    case "skillRef": return "$" + pill.name;
    case "imageRef": return "#" + pill.number;
    case "memoryRef": return copy ? "@" + pill.ref.title : "";
    case "pastedText": return copy ? pill.text : "";
  }
}

export function promptText(doc: PMNode) {
  return doc.textBetween(0, doc.content.size, "\n", node => plainLeaf(node));
}

function PillView({ node, extension }: ReactNodeViewProps) {
  const pill: Pill = node.attrs.pill;
  const zh = useWorkspaceStore(s => s.locale === "zh");
  if (!pill) return <NodeViewWrapper as="span" />;
  const Icon = pill.type === "fileRef" ? fileIcon(pill.path)
    : pill.type === "skillRef" ? Package : pill.type === "imageRef" ? Image
    : pill.type === "memoryRef" ? memoryIcon(pill.ref.kind) : ClipboardList;
  const label = pill.type === "memoryRef" ? pill.ref.title
    : pill.type === "fileRef" ? "@" + pill.path.split("/").pop()
    : pill.type === "pastedText" ? "Pasted text · " + pill.text.split("\n").length + (zh ? " 行" : " lines")
    : plainLeaf(node);
  const tip = pill.type === "fileRef" ? pill.path : pill.type === "skillRef"
    ? (zh ? (pill.scope === "project" ? "项目技能" : "用户技能") : pill.scope + " skill")
    : pill.type === "memoryRef" ? pill.ref.title : pill.item.name;
  return (
    <NodeViewWrapper as="span" contentEditable={false} data-pill={pill.type}>
      <Tooltip content={tip}>
        <button className="mc-inline-pill" type="button" onMouseDown={e => e.preventDefault()}
          onClick={() => extension.options.activate(pill)}>
          <Icon size={13} /><span className="truncate">{label}</span>
        </button>
      </Tooltip>
    </NodeViewWrapper>
  );
}

export function editorPills(activate: (pill: Pill) => void) {
  return ["fileRef", "memoryRef", "imageRef", "skillRef", "pastedText"].map(name =>
    Node.create({
      name, inline: true, group: "inline", atom: true, selectable: false,
      addOptions: () => ({ activate }),
      addAttributes: () => ({ pill: { default: null, rendered: false } }),
      renderHTML: ({ node }) => ["span", {}, plainLeaf(node, true)],
      renderText: ({ node }) => plainLeaf(node),
      addNodeView: () => ReactNodeViewRenderer(PillView, { as: "span" }),
    }),
  );
}
