# MemCanvas UI Design System (Botanical / Mineral Craft Index Cards)

This document is the single source of truth for UI consistency in `apps/desktop`.
Every component **must** consume semantic tokens from `src/styles/app.css` (`@theme`) and shared UI primitives from `src/components/ui/`. Ad-hoc hex colors, native browser `<select>` controls, arbitrary border radii, and non-functional metadata copy are forbidden.

## 1. Visual & Interaction Philosophy
- **Functional multi-color spatial indexing**: A 2D architecture & research canvas relies on color for pre-attentive recognition. Balance 16+ functional colors via **Surface Area × Chroma**: 3–5% atmospheric tints on the 4 blueprint swimlanes, 4% tinted index-card paper on the 8 unique node kinds, and crisp high-contrast signal pills for progress/risk/relations.
- **Canvas-first, zero noise**: Every visible text label must serve an active user function. Hide internal IDs, revision counters, zero-state warnings, and healthy status badges; surface alerts only when action is required (offline, code drift, undisclosed caveats).
- **Context-aware single right panel**: No tab bar on the right inspector. Default shows the Agent Copilot; selecting a canvas node transitions cleanly to Node Details & Multimodal Preview (with `← Agent` and `Ask Agent` quick hops, and 500ms debounced autosave).
- **Unified control language**: Never mix native OS `<select>` dropdowns with custom buttons. Always use `SelectMenu` (viewport-aware floating popover with keyboard navigation) and `SegmentedControl`.
- **Single source of action**: Each core action (`Add`, `Link`, `Layout`, `Pack`, `Impact`) lives in one unique place — the centered floating pill dock on the canvas.
- **Zero `backdrop-filter` blur**: Preserve 60fps clarity in Tauri WKWebView via crisp `#FFFFFF` panels over `#F6F8FA` cool neutral canvas and multi-layered hairline elevation shadows.

## 2. Locked Tokens & Geometry (`@theme`)
- **Surfaces**: `#FFFFFF` primary panels/dialogs, `#F6F8FA` crisp cool neutral canvas, `#F8F9FB` subtle rail/recessed areas, `#F1F3F5` muted hover & segmented tracks, `#E8F1FC` selection tint.
- **Ink (WCAG AA ≥ 5.0:1)**: `#111827` primary, `#4B5563` secondary, `#5C6573` muted & placeholder, `#6F7B8E` muted icons; `#9CA3AF` (`ink-faint`) is strictly decorative.
- **8 Unique Node Kind Index Cards** (zero duplicate hues, each with `card` 4% tint / `bg` header / `border` / `ink` / `accent`): Module Slate Blue (`#2B6CB0`), Capsule Soft Lilac (`#6448B5`), Artifact Sage (`#24805B`), Decision Dusty Rose (`#BE3460`), Evidence Seafoam (`#1C808A`), Claim Olive Moss (`#64821D`), Question Honey Ochre (`#C47313`), Reference Sand Clay (`#B06132`).
- **4 Tinted Blueprint Swimlanes**: Entry Misty Blue (`#EEF3F8`), Core Soft Lilac (`#F2F0F8`), External Warm Sand (`#F7F1EB`), Cross-Cutting Seafoam (`#EEF4F2`).
- **Status & Semantic Channels**: Verified/Diff Added Sage (`#1C6447` on `#E4F3EC`), Building Slate Blue (`#1E4E8C` on `#E4EEFB`), Blocked Dusty Rose (`#9B264B` on `#FBE8EE`), Danger/Drift Crimson (`#9B2226` on `#FDECEB`), Warning/Diff Modified Honey Ochre (`#8F4F08` on `#FDF6E4`), Impact Source Blue (`#1E4E8C`) & Downstream Lilac (`#4E3796`).
- **Elevation**: `shadow-xs` (resting card), `shadow-sm` (hover card / floating pill dock), `shadow-md` (menus / dialogs).
- **Node Cards**: Soft 4% mineral-tinted index cards with matching kind header strip, kind dot + icon, crisp progress pill (including Verified & Blocked), readable planned dashed state, independent blue `outline` selection channel, and zoom-aware typography (14px title, 12.5px summary).
- **Radii**: `rounded-sm` (6px controls), `rounded-md` (10px cards & menus), `rounded-lg` (12px dialogs), `rounded-full` (floating dock & send button).

## 3. Accessibility & Modern Web Platform Rules
- **Modals**: Native `<dialog>` (`showModal()`, `closedby="any"` + WKWebView fallback, `overscroll-behavior: contain`).
- **Menus (`SelectMenu`)**: Portal top-layer floating surface with edge-flipping, `ArrowUp`/`ArrowDown`/`Home`/`End`/`Escape` navigation, and focus restoration to trigger.
- **Focus & Motion**: Visible `:focus-visible` ring (`2px solid #2563EB`) and subtle press/menu micro-motion guarded by `prefers-reduced-motion`.
