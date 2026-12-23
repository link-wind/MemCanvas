import { closeHistory, history } from "@tiptap/pm/history";
import { lastTypedAt, cachedEditors, rememberEditor } from "./draftTools";
import { mountedView, suspiciousPaste, useEditorKeys } from "./editorKeys";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import { CloudOff } from "lucide-react";
import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { isImeComposing, Tooltip } from "../../../components/ui";
import { useAgentThreadsStore as threads } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore as workspace } from "../../../stores/useWorkspaceStore";
import { reportError } from "../../agents/dispatch";
import { composerMarkdown } from "./composerMarkdown";
import { draftSlot, draftWriter, readDraft } from "./draftPersistence";
import { mediaChanged, plainContent, plainDoc, reconcileMedia } from "./editorDocument";
import { editorPills, plainLeaf, promptText, type Pill } from "./editorPills";
import { setComposing } from "./imeGuard";
import { ready, EMPTY_ATTACHMENTS, EMPTY_MEMORY_REFS, useComposerMediaStore as media, type ComposerAttachmentItem } from "./useComposerMediaStore";
import type { useComposerUploads } from "./useComposerUploads";

type Props = {
  sessionId: string;
  owner: string;
  onSecret: (value: string) => void;
  canvasId: string;
  prompt: string;
  placeholder: string;
  zh: boolean;
  controls?: string;
  active?: string;
  field: RefObject<Editor | null>;
  composing: RefObject<boolean>;
  preview: (item: ComposerAttachmentItem) => void;
  onPaste: ReturnType<typeof useComposerUploads>["handlePaste"];
  onInput: (editor: Editor) => void;
  onKeyDown: (event: KeyboardEvent, editor: Editor) => void;
};

function DraftNotSaved({ zh }: { zh: boolean }) {
  const message = zh ? "草稿未保存到本机" : "Draft not saved locally";
  return <Tooltip content={message}><button type="button" className="mc-draft-warning" aria-label={message}>
    <CloudOff size={14} />
  </button></Tooltip>;
}

export function PromptEditor(props: Props) {
  const { sessionId: sid, canvasId, composing, field, prompt, zh } = props;
  const editing = sid !== props.owner;
  const typed = () => lastTypedAt.set(props.owner, Date.now());
  const latest = useRef(props);
  latest.current = props;
  const [failed, setFailed] = useState(false);
  const [slot] = useState(() => {
    const info = workspace.getState().workspace;
    return draftSlot(info?.workspace_dir ?? canvasId, info?.project_id, sid);
  });
  const [saved] = useState(() => {
    if (editing) return;
    const draft = readDraft(slot);
    const current = threads.getState().draftsBySession[sid];
    return current === undefined || draft?.text === current ? draft : undefined;
  });
  const [cached] = useState(() => {
    const value = cachedEditors.get(slot);
    if (value && !editing && promptText(value.doc) === (saved?.text ?? prompt)) return value;
  });
  const [writer] = useState(() => draftWriter(slot, setFailed));
  const attachments = media(s => s.attachmentsBySession[sid] ?? EMPTY_ATTACHMENTS);
  const replyTarget = media(s => s.replyBySession[sid]);
  const refs = media(s => s.memoryRefsBySession[sid] ?? EMPTY_MEMORY_REFS);
  const [revision, refresh] = useState(0);

  function persist(editor: Editor) {
    if (editing || composing.current) return;
    const state = media.getState();
    writer.schedule({
      text: promptText(editor.state.doc), docJson: editor.getJSON(), caret: editor.state.selection.head,
      replyTarget: state.replyBySession[sid],
      attachments: state.attachmentsBySession[sid]?.filter(ready) ?? [], memoryRefs: state.memoryRefsBySession[sid] ?? [],
    });
  }

  async function activate(pill: Pill) {
    if (composing.current) return;
    const { client, focusCanvasNode } = workspace.getState();
    if (pill.type === "memoryRef") focusCanvasNode(pill.ref.nodeId, pill.ref.canvasId);
    else if ("item" in pill) latest.current.preview(media.getState().attachmentsBySession[sid]?.find(a => a.id === pill.item.id) ?? pill.item);
    else if (pill.type === "fileRef" && client) {
      try {
        const file = await client.getRepoFile(pill.path, canvasId);
        if (client === workspace.getState().client && field.current) latest.current.preview({
          name: pill.path, kind: "text", preview_text: file.content, media_type: "text/plain",
          id: file.uri, url: "", created_at: "", size_bytes: new Blob([file.content]).size,
        });
      } catch (error) { reportError(error); }
    }
  }

  const editor = useEditor({
    onBeforeCreate({ editor }) {
      // History steps refer to node types by identity. Reuse the schema, never the old view plugins.
      if (cached) editor.schema = editor.extensionManager.schema = cached.schema;
    },
    shouldRerenderOnTransaction: false,
    content: saved?.docJson ?? plainDoc(prompt),
    enableInputRules: false,
    enablePasteRules: false,
    extensions: [
      StarterKit.configure({
        blockquote: false, bold: false, bulletList: false, code: false, codeBlock: false,
        heading: false, horizontalRule: false, italic: false, listItem: false, orderedList: false,
        strike: false, link: false, underline: false, listKeymap: false, trailingNode: false,
        gapcursor: false, dropcursor: false,
      }),
      Placeholder.configure({ placeholder: () => latest.current.placeholder }),
      ...editorPills(activate), composerMarkdown(() => composing.current),
    ],
    editorProps: {
      attributes: () => ({
        role: "textbox", "aria-multiline": "true", "aria-label": editing ? (zh ? "编辑排队消息" : "Edit queued message") : latest.current.zh ? "任务描述" : "Message",
        class: "mc-prompt",
        ...(latest.current.controls ? { "aria-controls": latest.current.controls } : {}),
        ...(latest.current.active ? { "aria-activedescendant": latest.current.active } : {}),
      }),
      clipboardTextSerializer: slice => slice.content.textBetween(0, slice.content.size, "\n", n => plainLeaf(n, true)),
      handleDOMEvents: {
        compositionstart(view) {
          typed();
          composing.current = true;
          setComposing(sid, true);
          view.dom.setAttribute("data-composing", "");
          return false;
        },
        compositionend(view) {
          typed();
          composing.current = false;
          setComposing(sid, false);
          view.dom.removeAttribute("data-composing");
          view.dispatch(view.state.tr.setMeta("compositionFinished", true));
          threads.getState().setDraft(sid, promptText(view.state.doc));
          refresh(value => value + 1);
          return false;
        },
        keydown(_, event) {
          if (event.key.length === 1 || event.key === "Backspace" || event.key === "Delete") typed();
          if (composing.current || isImeComposing(event)) return true;
          if (field.current) latest.current.onKeyDown(event, field.current);
          if (!event.defaultPrevented && event.key === "Backspace" && field.current) {
            const { empty, $from, from } = field.current.state.selection;
            if (empty && $from.nodeBefore?.attrs.pill) {
              event.preventDefault();
              field.current.commands.deleteRange({ from: from - 1, to: from });
            }
          }
          return event.defaultPrevented;
        },
        paste(_, event) {
          if (composing.current) return true;
          typed();
          const text = event.clipboardData?.getData("text/plain") ?? "";
          if (suspiciousPaste(text)) {
            event.preventDefault();
            latest.current.onSecret(text);
            return true;
          }
          const current = field.current;
          if (current) latest.current.onPaste(event, current, text => current.commands.insertContent(plainContent(text)));
          return event.defaultPrevented;
        },
      },
    },
    onUpdate({ editor, transaction }) {
      if (composing.current) return;
      if (!transaction.getMeta("mediaSync")) mediaChanged(sid, transaction.before, editor.state.doc);
      threads.getState().setDraft(sid, promptText(editor.state.doc));
      if (!transaction.getMeta("mediaSync")) { typed(); latest.current.onInput(editor); }
      persist(editor);
    },
    onSelectionUpdate: ({ editor }) => persist(editor),
  }, [sid]);
  useEditorKeys(editor);

  useLayoutEffect(() => {
    const view = composing.current ? null : mountedView(editor);
    if (editor && view) view.updateState(editor.state);
  }, [editor, composing, props.active, props.controls, props.placeholder, zh]);

  useLayoutEffect(() => {
    if (!editor) return;
    field.current = editor;
    if (saved) {
      if (saved.replyTarget) media.getState().setReplyTarget(sid, saved.replyTarget);
      for (const item of saved.attachments ?? []) media.getState().addAttachment(sid, item);
      for (const ref of saved.memoryRefs ?? []) media.getState().addMemoryRef(sid, ref);
      threads.getState().setDraft(sid, saved.text);
      if (typeof saved.caret === "number") editor.commands.setTextSelection(saved.caret);
    }
    let applied = false;
    const onMount = () => {
      const view = mountedView(editor);
      if (applied || !view) return;
      applied = true;
      if (cached) {
        view.updateState(cached.reconfigure({ plugins: editor.state.plugins }));
        view.dispatch(closeHistory(editor.state.tr));
      }
      if (editing) {
        editor.commands.setTextSelection(editor.state.doc.content.size - 1);
        view.focus();
      }
    };
    onMount();
    if (!applied) editor.on("mount", onMount);
    const client = workspace.getState().client;
    window.addEventListener("pagehide", writer.flush);
    return () => {
      editor.off("mount", onMount);
      if (!editing && !editor.isDestroyed && client === workspace.getState().client)
        rememberEditor(slot, editor.state.reconfigure({ plugins: [history()] }));
      field.current = null;
      setComposing(sid, false);
      window.removeEventListener("pagehide", writer.flush);
      writer.flush();
    };
  }, [editor, field, saved, sid, writer]);

  useLayoutEffect(() => {
    if (!editor || composing.current) return;
    const text = threads.getState().draftsBySession[sid] ?? "";
    const current = promptText(editor.state.doc);
    if (text !== current) {
      // External commands (history, quote, clear) must never parse HTML.
      if (current && text.startsWith(current)) {
        editor.chain().insertContentAt(editor.state.doc.content.size - 1, plainContent(text.slice(current.length)))
          .setMeta("preventUpdate", true).run();
      } else {
        editor.chain().setContent(plainDoc(text), { emitUpdate: false }).setTextSelection(text.length + 1).run();
      }
    }
    const state = media.getState();
    reconcileMedia(editor, state.attachmentsBySession[sid]?.filter(ready) ?? [], state.memoryRefsBySession[sid] ?? []);
    persist(editor);
  }, [editor, prompt, attachments, refs, replyTarget, sid, revision, composing]);

  return <>
    <EditorContent editor={editor} />
    {failed && <DraftNotSaved zh={zh} />}
  </>;
}
