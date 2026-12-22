import { Extension } from "@tiptap/react";
import type { Node } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

const key = new PluginKey<DecorationSet>("composerMarkdown");

function decorate(doc: Node) {
  const marks: Decoration[] = [];
  let fenced = false;
  function mark(start: number, length: number, style: string) {
    if (length) marks.push(Decoration.inline(start, start + length, { class: "mc-md-" + style }));
  }
  doc.forEach((block, offset) => {
    const text = block.textBetween(0, block.content.size, "", n => n.type.name === "hardBreak" ? "\n" : "\ufffc");
    let pos = offset + 1;
    for (const line of text.split("\n")) {
      const start = pos;
      pos += line.length + 1;
      const fence = /^\s*```([^\s`]*)/.exec(line);
      if (fence || fenced) {
        mark(start, line.length, "fence");
        if (fence) {
          if (!fenced && fence[1]) mark(start + fence[0].length - fence[1].length, fence[1].length, "language");
          fenced = !fenced;
        }
        continue;
      }
      if (/^#{1,6} /.test(line)) mark(start, line.length, "heading");
      if (/^> /.test(line)) mark(start, line.length, "quote");
      for (const match of line.matchAll(/`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*/g)) {
        mark(start + match.index, match[0].length,
          match[0][0] === "`" ? "code" : match[0].startsWith("**") ? "bold" : "italic");
      }
      const task = /^\s*- \[([ xX])\]/.exec(line);
      if (!task) continue;
      const at = start + task[0].length - 3;
      mark(at, 3, "marker");
      marks.push(Decoration.widget(at, (view, getPos) => {
        const box = document.createElement("input");
        box.type = "checkbox";
        box.className = "mc-md-task";
        box.setAttribute("aria-label", line.slice(task[0].length).trim() || "Task");
        box.checked = task[1] !== " ";
        box.onmousedown = e => e.preventDefault();
        box.onclick = e => {
          const p = getPos();
          if (p == null || view.composing || view.dom.hasAttribute("data-composing")) {
            e.preventDefault();
            return;
          }
          view.dispatch(view.state.tr.insertText(box.checked ? "x" : " ", p + 1, p + 2));
        };
        return box;
      }, { side: -1, stopEvent: () => true }));
    }
  });
  return DecorationSet.create(doc, marks);
}

export function composerMarkdown(composing: () => boolean) {
  return Extension.create({
    name: "composerMarkdown",
    addProseMirrorPlugins: () => [new Plugin({
      key,
      state: {
        init: (_, { doc }) => decorate(doc),
        apply(tr, previous) {
          if (!tr.docChanged && !tr.getMeta("compositionFinished")) return previous;
          return composing() ? previous.map(tr.mapping, tr.doc) : decorate(tr.doc);
        },
      },
      props: { decorations: state => key.getState(state) },
    })],
  });
}
