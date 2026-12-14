---
name: bambu-hub
inherited_from: Oi Browser DESIGN.md (adapted to Nunito)
colors:
  bg: "#ffffff"
  bg-foreground: "#18181b"
  bg-hover: "#f4f4f5"
  bg-active: "#e4e4e7"
  canvas: "#fcfcfb"
  canvas-foreground: "#18181b"
  surface: "#f7f6f4"
  surface-foreground: "#18181b"
  surface-hover: "#f1f0ec"
  surface-active: "#e6e4e0"
  card: "#f7f6f4"
  card-foreground: "#18181b"
  popover: "#ffffff"
  popover-foreground: "#18181b"
  primary: "#b9382c"
  primary-foreground: "#ffffff"
  primary-hover: "#9f2f25"
  primary-active: "#7f231b"
  secondary: "#f1f0ec"
  secondary-foreground: "#18181b"
  secondary-hover: "#e6e4e0"
  secondary-active: "#d4d2cd"
  muted: "#f4f4f5"
  muted-foreground: "#52525b"
  accent: "#fdf2f3"
  accent-foreground: "#7f231b"
  component: "#0e7490"
  component-foreground: "#ffffff"
  destructive: "#b91c1c"
  destructive-foreground: "#ffffff"
  success: "#15803d"
  success-foreground: "#ffffff"
  warning: "#b45309"
  warning-foreground: "#ffffff"
  info: "#1d4ed8"
  info-foreground: "#ffffff"
  neutral: "#52525b"
  neutral-foreground: "#ffffff"
  border: "#e4e4e7"
  border-subtle: "#f1f0ec"
  border-strong: "#d4d4d8"
  border-focus: "#b9382c"
  input: "#e4e4e7"
  ring: "#b9382c"
typography:
  font-family-sans: "Nunito, -apple-system, BlinkMacSystemFont, sans-serif"
  font-family-display: "Nunito, -apple-system, BlinkMacSystemFont, sans-serif"
  font-size-xs: "11px"
  font-size-small: "12px"
  font-size-caption: "13px"
  font-size-body: "14px"
  font-size-title: "16px"
  font-size-heading: "20px"
  font-size-hero: "32px"
rounded:
  xs: "4px"
  sm: "6px"
  md: "10px"
  lg: "14px"
  xl: "20px"
  composer: "24px"
  pill: "9999px"
spacing:
  space-1: "4px"
  space-2: "8px"
  space-3: "12px"
  space-4: "16px"
  space-5: "20px"
  space-6: "24px"
  space-8: "32px"
  space-10: "40px"
  space-12: "48px"
  sidebar-width: "260px"
---

# Bambu Hub — Design System (Inherited from Ổi Browser)

Single Source of Truth in [`design/design.tokens.json`](design/design.tokens.json) (`75` tokens, `15/15` AA pairs passing) and [`design/soul.md`](design/soul.md) (`status: ratified`).

## Core Rules
- **Warm-paper light theme:** `#fcfcfb` canvas, `#ffffff` clean surfaces, `#f7f6f4` recessed containers, `#e6e4e0` / `#e4e4e7` hairlines, `#18181b` ink, `#b9382c` Guava Coral primary.
- **Single font (`Nunito`):** 100% of UI surfaces (brand mark, headings, body, tabular numbers, controls, and payload viewers) use local bundled `Nunito` with `tabular-nums`.
- **Right-Hand Sidebar Shell:** Navigation and printer selector live in the right-hand dock (`260px` desktop, collapsible), keeping main operational views uncluttered.
- **Single Source of Display:** Each live telemetry reading, button, and state label renders once per screen with `tabular-nums` and `6px` status micro-dots instead of redundant badges or card-in-card nesting.
