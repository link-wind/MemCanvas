# MemCanvas UI Design System (Linear / Figma Precision Light)

This document is the single source of truth for UI consistency in `apps/desktop`.
Every component **must** consume semantic tokens from `src/styles/app.css` (`@theme`) and shared UI primitives from `src/components/ui/`. Ad-hoc hex colors, native browser `<select>` controls, arbitrary border radii, and non-functional metadata copy are forbidden.

## 1. Visual & Interaction Philosophy
- **Canvas-first, zero noise**: Every visible text label must serve an active user function. Hide internal IDs, revision counters, zero-state warnings, and healthy status badges; surface alerts only when action is required (offline, code drift, undisclosed caveats).
- **Context-aware single right panel**: No tab bar on the right inspector. Default shows the Agent Copilot; selecting a canvas node transitions cleanly to Node Details & Multimodal Preview (with `← Agent` and `Ask Agent` quick hops, and 500ms debounced autosave).
- **Unified control language**: Never mix native OS `<select>` dropdowns with custom buttons. Always use `SelectMenu` (viewport-aware floating popover with keyboard navigation) and `SegmentedControl`.
- **Single source of action**: Each core action (`Add`, `Link`, `Layout`, `Pack`, `Impact`) lives in one unique place — the centered floating pill dock on the canvas.
- **Zero `backdrop-filter` blur**: Preserve 60fps clarity in Tauri WKWebView via crisp `#FFFFFF` / `#F8F9FB` surfaces and multi-layered hairline elevation shadows.

## 2. Locked Tokens & Geometry (`@theme`)
- **Surfaces**: `#FFFFFF` primary surface, `#F8F9FB` subtle rail/canvas, `#F1F3F5` muted hover & segmented tracks.
- **Borders**: `#EBEDF0` subtle chrome dividers, `#DCDFE6` card/control hairlines, `#B4BCC8` hover emphasis.
- **Elevation**: `shadow-xs` (resting card), `shadow-sm` (hover card / floating pill dock), `shadow-md` (menus / dialogs).
- **Node Cards**: Pure white cards without thick colored top stripes; quiet pastel icon-led role badge + subtle progress indicator dot + clean 16:10 image/HTML/code/repo preview.
- **Radii**: `rounded-sm` (6px controls), `rounded-md` (10px cards & menus), `rounded-lg` (12px dialogs), `rounded-full` (floating dock & send button).

## 3. Accessibility & Modern Web Platform Rules
- **Modals**: Native `<dialog>` (`showModal()`, `closedby="any"` + WKWebView fallback, `overscroll-behavior: contain`).
- **Menus (`SelectMenu`)**: Portal top-layer floating surface with edge-flipping, `ArrowUp`/`ArrowDown`/`Home`/`End`/`Escape` navigation, and focus restoration to trigger.
- **Focus & Motion**: Visible `:focus-visible` ring (`2px solid #2563EB`) and subtle press/menu micro-motion guarded by `prefers-reduced-motion`.
