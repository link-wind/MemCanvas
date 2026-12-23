import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from "react";

export function anchoredEndSpace(height: number, tail: number) {
  return Math.max(0, Math.ceil(height - tail - 16));
}

export function useTimelineScroll(area: RefObject<HTMLElement | null>, id: string, snap?: string, visible = true) {
  const follow = useRef(true);
  const anchor = useRef<HTMLElement | null>(null);
  const spacer = useRef<HTMLDivElement>(null);
  const previous = useRef(snap);
  const jumping = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  const [away, setAway] = useState(false);
  const setFollowing = useCallback((value: boolean) => {
    follow.current = value;
    if (value) {
      clearTimeout(timer.current);
      timer.current = undefined;
      setAway(false);
    } else if (timer.current === undefined) {
      timer.current = window.setTimeout(() => setAway(true), 150);
    }
  }, []);

  const detach = useCallback(() => {
    jumping.current = false;
    setFollowing(false);
  }, [setFollowing]);

  const release = useCallback(() => {
    const pane = area.current;
    const gap = spacer.current;
    if (!pane?.clientHeight || !gap?.offsetHeight) return;
    // Shrink with streaming output or upward scrolling without moving the reader
    // or crossing back into the 40px follow zone.
    const distance = pane.scrollHeight - pane.scrollTop - pane.clientHeight;
    if (distance > 41) gap.style.height = Math.max(0, gap.offsetHeight - distance + 41) + "px";
  }, [area]);

  const fit = useCallback(() => {
    const pane = area.current;
    const gap = spacer.current;
    if (!pane?.clientHeight || !gap || !visible) return;
    if (!follow.current) return release();
    const target = anchor.current;
    const space = target && pane.contains(target)
      ? anchoredEndSpace(pane.clientHeight,
        pane.firstElementChild!.getBoundingClientRect().bottom - target.getBoundingClientRect().top)
      : 0;
    if (!space) anchor.current = null;
    gap.style.height = space + "px";
    pane.scrollTop = pane.scrollHeight;
  }, [area, visible, release]);

  useLayoutEffect(() => {
    const pane = area.current!;
    setFollowing(true);
    anchor.current = null;
    jumping.current = false;
    previous.current = snap;
    spacer.current!.style.height = "0px";
    const scroll = () => {
      if (!pane.clientHeight) return;
      const distance = pane.scrollHeight - pane.clientHeight - pane.scrollTop;
      if (jumping.current && distance > 40) return;
      jumping.current = false;
      setFollowing(distance <= 40);
      if (distance > 40) {
        anchor.current = null;
        release();
      }
    };
    const interrupt = () => { jumping.current = false; };
    const events = ["wheel", "touchstart", "pointerdown", "keydown", "scrollend"];
    events.forEach(name => pane.addEventListener(name, interrupt));
    pane.addEventListener("scroll", scroll);
    return () => {
      events.forEach(name => pane.removeEventListener(name, interrupt));
      pane.removeEventListener("scroll", scroll);
      clearTimeout(timer.current);
      timer.current = undefined;
    };
  }, [id, area, setFollowing, release]);

  useLayoutEffect(() => {
    if (snap && previous.current !== snap) {
      setFollowing(true);
      const targets = area.current?.querySelectorAll<HTMLElement>("[data-turn-user]");
      anchor.current = targets?.item(targets.length - 1) ?? null;
    }
    previous.current = snap;
    fit();
    const pane = area.current;
    if (!pane || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(fit);
    observer.observe(pane);
    observer.observe(pane.firstElementChild!);
    return () => observer.disconnect();
  }, [area, fit, snap, id, setFollowing]);

  const jumpToLatest = () => {
    setFollowing(true);
    anchor.current = null;
    spacer.current!.style.height = "0px";
    const el = area.current!;
    if (el.scrollTo && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      jumping.current = el.scrollHeight - el.scrollTop - el.clientHeight > 40;
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
    else el.scrollTop = el.scrollHeight;
  };
  return { follow, setFollowing, detach, away, spacer, jumpToLatest, fit };
}
