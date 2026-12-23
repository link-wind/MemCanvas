type Format = (elapsedMs: number) => string;
const timers = new Map<HTMLElement, (now: number) => void>();
let interval: ReturnType<typeof setInterval> | undefined;

function tickTextContent() {
  const now = Date.now();
  for (const write of timers.values()) write(now);
}

export function subscribeElapsed(el: HTMLElement, startedAtMs: number, format: Format) {
  const write = (now: number) => {
    const value = format(Math.max(0, now - startedAtMs));
    if (el.textContent !== value) el.textContent = value;
  };
  write(Date.now());
  timers.set(el, write);
  interval ??= setInterval(tickTextContent, 1000);
  return () => {
    if (timers.get(el) === write) timers.delete(el);
    if (!timers.size) {
      clearInterval(interval);
      interval = undefined;
    }
  };
}

export function elapsedRef(start: number) {
  return (el: HTMLElement | null) => el
    ? subscribeElapsed(el, start, ms => Math.floor(ms / 1000) + "s")
    : undefined;
}

let observer: IntersectionObserver | undefined;
const observed = new Set<Element>();

// React 19 callback refs release their observation on detach.
export function pauseOffscreen(el: Element | null) {
  if (!el || typeof IntersectionObserver === "undefined") return;
  observer ??= new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (observed.has(entry.target))
        entry.target.setAttribute("data-offscreen", String(!entry.isIntersecting));
    }
  });
  observed.add(el);
  observer.observe(el);
  return () => {
    observer?.unobserve(el);
    observed.delete(el);
    el.removeAttribute("data-offscreen");
    if (!observed.size) {
      observer?.disconnect();
      observer = undefined;
    }
  };
}
