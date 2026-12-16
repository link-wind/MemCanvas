import { flushSync } from "react-dom";

export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "memcanvas:theme";

type ViewTransitionLike = {
  ready: Promise<void>;
  finished: Promise<void>;
};

type DocumentWithViewTransition = Document & {
  startViewTransition?: (callback: () => void | Promise<void>) => ViewTransitionLike;
};

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export function readStoredThemePreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  try {
    const stored = window.localStorage?.getItem(THEME_STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
    return "system";
  } catch {
    return "system";
  }
}

export function getSystemTheme(): ResolvedTheme {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return "light";
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function resolveTheme(
  preference: ThemePreference,
  systemTheme: ResolvedTheme = getSystemTheme()
): ResolvedTheme {
  return preference === "system" ? systemTheme : preference;
}

/**
 * Modern Web Guidance two-state quick toggle rule:
 * switches to the opposite of the currently rendered scheme; if that matches the
 * OS preference, reverts to "system" instead of invisibly pinning.
 */
export function computeTwoStateToggleNext(
  preference: ThemePreference,
  systemTheme: ResolvedTheme
): ThemePreference {
  const rendered = resolveTheme(preference, systemTheme);
  const target: ResolvedTheme = rendered === "dark" ? "light" : "dark";
  return target === systemTheme ? "system" : target;
}

export function applyThemeToDocument(
  preference: ThemePreference,
  opts?: { persist?: boolean }
): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const meta = document.querySelector('meta[name="color-scheme"]');
  const metaContent = preference === "system" ? "light dark" : preference;
  if (meta) {
    meta.setAttribute("content", metaContent);
  }
  if (preference === "system") {
    delete root.dataset.theme;
  } else {
    root.dataset.theme = preference;
  }

  if (opts?.persist !== false && typeof window !== "undefined") {
    try {
      if (preference === "system") {
        window.localStorage?.removeItem(THEME_STORAGE_KEY);
      } else {
        window.localStorage?.setItem(THEME_STORAGE_KEY, preference);
      }
    } catch {
      // Theme still applies even when storage is restricted.
    }
  }
}

/**
 * Circular clip-path View Transition reveal from the trigger button origin.
 * Gracefully degrades to instant switch when View Transitions are unavailable
 * or when prefers-reduced-motion is enabled.
 */
export function transitionThemeChange(
  apply: () => void,
  origin?: { x: number; y: number }
): void {
  if (typeof document === "undefined" || typeof window === "undefined") {
    apply();
    return;
  }
  const doc = document as DocumentWithViewTransition;
  if (
    prefersReducedMotion() ||
    typeof doc.startViewTransition !== "function" ||
    typeof document.documentElement.animate !== "function"
  ) {
    apply();
    return;
  }

  const x = origin?.x ?? window.innerWidth / 2;
  const y = origin?.y ?? window.innerHeight / 2;
  const maxRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y)
  );

  const root = document.documentElement;
  root.dataset.themeTransition = "circle";

  let transition: ViewTransitionLike;
  try {
    transition = doc.startViewTransition(() => {
      flushSync(apply);
    });
  } catch {
    delete root.dataset.themeTransition;
    apply();
    return;
  }

  void transition.ready
    .then(() => {
      root.animate(
        {
          clipPath: [
            `circle(0px at ${x}px ${y}px)`,
            `circle(${maxRadius}px at ${x}px ${y}px)`,
          ],
        },
        {
          duration: 460,
          easing: "cubic-bezier(0.22, 1, 0.36, 1)",
          pseudoElement: "::view-transition-new(root)",
        }
      );
    })
    .catch(() => {
      // Ignore skipped view transition readiness errors.
    });

  void transition.finished.finally(() => {
    delete root.dataset.themeTransition;
  });
}

/**
 * Spatial zoom-in / zoom-out View Transition scoped to the canvas stage
 * (.mc-canvas-viewport) for capsule drill-in and breadcrumb return.
 */
export async function runCanvasViewTransition(
  direction: "in" | "out",
  update: () => Promise<void> | void
): Promise<void> {
  if (typeof document === "undefined" || prefersReducedMotion()) {
    await update();
    return;
  }
  const doc = document as DocumentWithViewTransition;
  if (typeof doc.startViewTransition !== "function") {
    await update();
    return;
  }
  const root = document.documentElement;
  const stage = document.querySelector<HTMLElement>(".mc-canvas-viewport");
  if (!stage) {
    await update();
    return;
  }

  root.dataset.canvasTransition = direction === "in" ? "drill-in" : "drill-out";
  stage.style.viewTransitionName = "mc-canvas-stage";

  let transition: ViewTransitionLike;
  try {
    transition = doc.startViewTransition(async () => {
      await update();
    });
  } catch {
    delete root.dataset.canvasTransition;
    stage.style.viewTransitionName = "";
    await update();
    return;
  }

  try {
    await transition.finished;
  } catch {
    // Ignore aborted transitions.
  } finally {
    delete root.dataset.canvasTransition;
    document.querySelectorAll<HTMLElement>(".mc-canvas-viewport").forEach((el) => {
      el.style.viewTransitionName = "";
    });
  }
}
