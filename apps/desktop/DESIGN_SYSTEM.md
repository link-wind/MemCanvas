# MemCanvas UI Design System (Magpie Minimalist Light)

This document is the single source of truth for UI consistency in `apps/desktop`.
Every component **must** consume semantic tokens from `src/styles/app.css` (`@theme`) and shared UI primitives from `src/components/ui/`. Ad-hoc hex colors, arbitrary border-radius values (`rounded-[7px]`, `rounded-[11px]`), and custom button heights in feature components are forbidden.

## 1. Visual Philosophy
- **Light-mode first, crisp & quiet**: Pure white working surfaces (`#FFFFFF`), whisper-light cool gray secondary surfaces (`#F8F9FB`), hairline 1px dividers (`#EAECEF`), near-black ink (`#111827`), and restrained monochrome primary actions (`#111827`).
- **Flat divider architecture**: Inside the right inspector and sidebars, separate sections with hairline horizontal borders (`border-b border-border-subtle`) and whitespace — never nest bordered cards inside bordered cards.
- **Zero `backdrop-filter` blur**: Preserve crisp 60fps performance in Tauri WKWebView; use solid fills and subtle elevation shadows.

## 2. Locked Design Tokens (`@theme`)

### Surfaces
- `--color-surface`: `#FFFFFF` (topbar, right inspector, node cards, dialogs)
- `--color-surface-subtle`: `#F8F9FB` (left sidebar, canvas background, subtle code/input fills)
- `--color-surface-muted`: `#F1F3F5` (hover fills, neutral pills, progress track)

### Borders (Strictly 2 Tiers + Focus)
- `--color-border-subtle`: `#EAECEF` (layout chrome dividers, internal section dividers)
- `--color-border-default`: `#D8DDE6` (cards, inputs, secondary buttons)
- `--color-border-strong`: `#9CA3AF` (hover border emphasis)

### Text Ink
- `--color-ink-primary`: `#111827`
- `--color-ink-secondary`: `#4B5563`
- `--color-ink-muted`: `#6B7280`
- `--color-ink-faint`: `#9CA3AF`

### Brand & Semantic Accents
- `--color-accent-primary`: `#111827` (primary CTA background; hover `#1F2937`)
- `--color-accent-link`: `#2563EB` (selection ring, links, active progress, focus ring)
- **Node Kinds (soft pastel pill + thin 2.5px top bar on white cards)**:
  - `evidence`: bg `#F0F9FF`, text `#0369A1`, accent `#0EA5E9`
  - `claim`: bg `#ECFDF5`, text `#047857`, accent `#10B981`
  - `decision`: bg `#F5F3FF`, text `#6D28D9`, accent `#8B5CF6`
  - `question`: bg `#FFFBEB`, text `#B45309`, accent `#F59E0B`
  - `capsule`: bg `#EEF2FF`, text `#4338CA`, accent `#6366F1`
- **Risk & Status**:
  - `danger / contradicts`: bg `#FEF2F2`, text `#DC2626`, border `#FECACA`, accent `#EF4444`
  - `warning / qualifies`: bg `#FFFBEB`, text `#B45309`, border `#FDE68A`, accent `#D97706`
  - `success / clean`: bg `#ECFDF5`, text `#047857`, border `#A7F3D0`, accent `#10B981`

## 3. Locked Geometry & Scale
- **Control heights (2 tiers only)**:
  - `sm`: `28px` (`h-7`, minimum WCAG 2.5.8 target >= 24px) — toolbar, header, compact actions
  - `md`: `32px` (`h-8`) — form inputs, primary panel actions, modal footer buttons
- **Border radii (3 tiers only)**:
  - `rounded-sm` (`6px`): buttons, inputs, pills/tags
  - `rounded-md` (`10px`): node cards, floating toolbars, drawers
  - `rounded-lg` (`12px`): modal dialogs
  - `rounded-full`: status dots, circular send button, badges
- **Icon sizes (2 tiers only)**: `14px` inside compact/inline buttons, `16px` for navigation/chrome toggles.
- **Typography**:
  - Base UI text `13px`, compact UI metadata `12px` (never smaller than `11px`).
  - Numeric readouts (tokens, revisions, costs, counts) must apply `tabular-nums` and monospace where appropriate.
- **Elevation (3 tiers only)**:
  - `shadow-xs`: `0 1px 2px rgba(17, 24, 39, 0.04)` (cards, active sidebar items)
  - `shadow-sm`: `0 4px 12px rgba(17, 24, 39, 0.06)` (floating dock, popovers, selected cards)
  - `shadow-md`: `0 16px 40px rgba(17, 24, 39, 0.12)` (dialogs, expanded drawer)

## 4. Accessibility & Modern Web Platform Rules
- **Modals**: Always use our `<Dialog>` primitive backed by native `<dialog>` + `showModal()`, `aria-labelledby` pointing to an `<h1>`, `overscroll-behavior: contain` on `dialog:modal` and `dialog::backdrop`, `closedby="any"` with pointerdown/pointerup outside-click fallback for WKWebView/Safari, and zero manual focus traps or `role="dialog"` / `aria-modal`.
- **Focus & Press Feedback**: Every interactive element preserves a clear `:focus-visible` ring (`2px solid #2563EB`, `outline-offset: 2px`). Buttons give subtle press feedback (`active:scale-[0.98]`) guarded by `prefers-reduced-motion`.
- **No `window.prompt` / `window.alert`**: All creation, packing, and confirmations use native `<Dialog>` modals or `<ToastStack>` (`aria-live="polite"` / `role="alert"`).
- **Primitives own their styling**: Feature components choose `variant` and `size` props on `Button`, `IconButton`, `Badge`, `Input`, `Textarea`, `Select`, `Dialog`, and `EmptyState`.
