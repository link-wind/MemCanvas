import { createContext, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

export const FindActive = createContext(false);

export function revealOnMatch(reveal: () => void) {
  return (element: HTMLElement | null) => {
    if (!element) return;
    element.addEventListener("beforematch", reveal);
    return () => element.removeEventListener("beforematch", reveal);
  };
}

function ranges(root: Node, query: string) {
  const result: Range[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const pattern = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu");
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest(".chat-actions,script,style,textarea,[role=dialog]")) continue;
    for (const match of (node.nodeValue ?? "").matchAll(pattern)) {
      const range = document.createRange();
      range.setStart(node, match.index);
      range.setEnd(node, match.index + match[0].length);
      result.push(range);
    }
  }
  return result;
}

function scan(pane: HTMLElement, query: string) {
  const bounds = pane.getBoundingClientRect();
  const zones = Array.from(pane.firstElementChild?.children ?? [], root => {
    const rect = root.getBoundingClientRect();
    return { root, visible: rect.bottom > bounds.top && rect.top < bounds.bottom, hits: [] as Range[] };
  });
  for (const visible of [true, false]) {
    for (const zone of zones) if (zone.visible === visible) zone.hits = ranges(zone.root, query);
  }
  const hits = zones.flatMap(zone => zone.hits);
  const local = zones.find(zone => zone.visible && zone.hits.length)?.hits[0];
  return { hits, index: local ? hits.indexOf(local) : 0 };
}

function paint(name: string, hits: Range[]) {
  const registry = globalThis.CSS?.highlights;
  if (!registry || typeof Highlight === "undefined") return;
  if (!hits.length) return registry.delete(name);
  const group = new Highlight();
  for (const hit of hits) group.add(hit);
  registry.set(name, group);
}

function reveal(hit: Range, pane: HTMLElement) {
  const target = hit.startContainer.parentElement;
  for (let node = target; node && node !== pane; node = node.parentElement) {
    if (node instanceof HTMLDetailsElement && !node.open) {
      node.dispatchEvent(new Event("beforematch"));
      node.open = true;
    }
    if (node.hasAttribute("data-find-fold")) node.dispatchEvent(new Event("beforematch"));
  }
  const frame = requestAnimationFrame(() => {
    if (!target?.isConnected) return;
    const behavior = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
    const rect = hit.getBoundingClientRect?.();
    if (!rect?.height || !pane.scrollBy) return target.scrollIntoView?.({ block: "center", behavior });
    const nested = target.closest<HTMLElement>(".mc-thought .chat-detail,pre");
    if (nested) nested.scrollTop += rect.top - nested.getBoundingClientRect().top - nested.clientHeight / 2;
    pane.scrollBy({ top: hit.getBoundingClientRect().top - pane.getBoundingClientRect().top - pane.clientHeight / 2, behavior });
  });
  return () => cancelAnimationFrame(frame);
}

export function useThreadFind(area: RefObject<HTMLElement | null>, id: string, follow: (value: boolean) => void) {
  const input = useRef<HTMLInputElement>(null);
  const prior = useRef<HTMLElement | null>(null);
  const [open, show] = useState(false);
  const [query, change] = useState("");
  const [{ hits, index }, select] = useState({ hits: [] as Range[], index: 0 });
  const current = hits[index];
  const close = () => {
    show(false);
    change("");
    prior.current?.focus({ preventScroll: true });
  };

  useEffect(() => {
    show(false);
    change("");
    const pane = area.current?.closest(".mc-chat-pane") ?? area.current?.parentElement;
    function key(e: KeyboardEvent) {
      if (e.defaultPrevented || e.isComposing || !pane || pane.closest("[hidden],[inert]") ||
          document.querySelector('dialog[open],[role="dialog"]:not([aria-hidden=true])') ||
          !(e.target instanceof HTMLElement) || !pane.contains(e.target)) return;
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        if (!input.current) prior.current = e.target;
        show(true);
        input.current?.select();
      } else if (input.current && e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    }
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [area, id]);

  useLayoutEffect(() => {
    const pane = area.current;
    if (!pane || !open || !query) {
      select(prev => prev.hits.length ? { hits: [], index: 0 } : prev);
      return;
    }
    const refresh = (initial: boolean) => {
      const results = scan(pane, query);
      paint("thread-find", results.hits);
      select(prev => {
        const old = prev.hits[prev.index];
        if (!initial && old) {
          const index = results.hits.findIndex(hit =>
            hit.startContainer === old.startContainer && hit.startOffset === old.startOffset && hit.endOffset === old.endOffset);
          if (index >= 0) {
            results.hits[index] = old;
            return { hits: results.hits, index };
          }
        }
        return results;
      });
    };
    refresh(true);
    let timer: number | undefined;
    const observer = new MutationObserver(() => {
      if (timer === undefined) timer = window.setTimeout(() => { timer = undefined; refresh(false); }, 120);
    });
    observer.observe(pane, { childList: true, characterData: true, subtree: true });
    return () => {
      observer.disconnect();
      clearTimeout(timer);
      paint("thread-find", []);
    };
  }, [area, query, open]);

  useLayoutEffect(() => {
    if (!current || !area.current || !open) return;
    follow(false);
    paint("thread-find-current", [current]);
    const cancel = reveal(current, area.current);
    return () => { cancel(); paint("thread-find-current", []); };
  }, [current, area, open, follow]);

  function step(delta: number) {
    select(prev => prev.hits.length ? {
      ...prev, index: (prev.index + delta + prev.hits.length) % prev.hits.length,
    } : prev);
  }
  return { open, input, query, change, index, total: hits.length, close, step };
}
