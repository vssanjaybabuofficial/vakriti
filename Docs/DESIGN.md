---
name: Vakriti
description: Calm, trustworthy assistant for filing welfare applications as drafts, used by citizens (Android), CSC operators and district officers (web).
colors:
  primary: "#0F5F5C"
  primary-hover: "#0B4C4A"
  primary-press: "#083B39"
  on-primary: "#FFFFFF"
  primary-tint: "#E3EFEE"
  primary-tint-strong: "#C9E0DE"
  accent: "#E8A33D"
  accent-tint: "#FBEFD9"
  ink: "#1B1F23"
  muted: "#5B6470"
  surface: "#FFFFFF"
  surface-2: "#EEF1EE"
  background: "#F6F7F5"
  line: "#E3E6E1"
  line-strong: "#8A929C"
  success: "#1E7B45"
  success-tint: "#EAF5EE"
  warning: "#B26A00"
  warning-ink: "#8A5200"
  warning-tint: "#FBF0DC"
  danger: "#B3261E"
  danger-hover: "#93201A"
  danger-tint: "#F9E3E1"
  info-ink: "#1F4E79"
  info-tint: "#E6EEF6"
typography:
  title:
    fontFamily: "Noto Sans, Noto Sans Tamil, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "0em"
  panel-title:
    fontFamily: "Noto Sans, Noto Sans Tamil, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "0em"
  body:
    fontFamily: "Noto Sans, Noto Sans Tamil, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.6
    letterSpacing: "0em"
  label:
    fontFamily: "Noto Sans, Noto Sans Tamil, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.5
    letterSpacing: "0em"
  number:
    fontFamily: "Noto Sans, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0em"
  code:
    fontFamily: "ui-monospace, SF Mono, Menlo, Consolas, monospace"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "0em"
rounded:
  sm: "8px"
  md: "12px"
  pill: "999px"
spacing:
  "1": "4px"
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "6": "24px"
  "8": "32px"
  "12": "48px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.sm}"
    padding: "0 20px"
    height: "48px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    rounded: "{rounded.sm}"
    padding: "0 20px"
    height: "48px"
  button-danger:
    backgroundColor: "{colors.danger}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.sm}"
    height: "48px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "48px"
    padding: "0 12px"
  card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "16px"
  chip:
    backgroundColor: "{colors.primary-tint}"
    textColor: "{colors.primary}"
    rounded: "{rounded.pill}"
    padding: "2px 10px"
  nav-item-active:
    backgroundColor: "{colors.primary-tint-strong}"
    textColor: "{colors.primary-press}"
    rounded: "{rounded.sm}"
    height: "48px"
---

# Design System: Vakriti

This file is platform-neutral. The web app (`Frontend/`) implements it in `Frontend/src/styles/tokens.css`; the Android app (`Mobile/`) should map the same tokens to its theme (dp for px, sp for font sizes). The demo government portal (`Portal/`) deliberately does **not** use this system (see "Don't").

## Overview

Vakriti helps people with little time or digital confidence get a welfare application drafted correctly. Three audiences:

- **Citizens** on budget Android phones, often in bright daylight, often reading Tamil or Hindi, sometimes with a relative helping.
- **CSC / e-Sevai operators** at a busy counter, with a citizen sitting across the desk who may look at the same screen. Fast, repeated, keyboard-heavy work.
- **District officers** reviewing numbers, flags, policies and held cases at a desk.

The character is **calm, plain and accountable**. Think of a good bank passbook or a well-run clinic: nothing flashy, everything labelled, every number explained. The interface should disappear into the task; brand lives in precise details (rule IDs shown as evidence, explicit "left for you to do" lists, an undo that is always visible while it is valid).

Mode: **Operate** for every Vakriti screen (task first, familiar patterns, consistency over surprise). Light theme only for v1: counters and phones are used under strong ambient light. Dark mode is optional and not yet designed.

Principles, in priority order:

1. **One main action per screen.** It is the only filled primary button on the screen. Everything else is secondary or a text button.
2. **Show why.** Every AI decision (eligibility, document check, risk hold, extracted fact) shows its reason: a rule ID, a source message, or a document. No bare verdicts.
3. **Say exactly what will happen.** Approval cards list the exact fields that will be filled. "Left for you to do" lists name what the human still must do (pay, submit, sign).
4. **Plain words, short sentences**, in Tamil, English and Hindi. No jargon ("Save as draft", not "Persist application"). The language can be changed on every screen.
5. **Never colour alone.** Every status has text and, where helpful, an icon. Icons are never alone either: always paired with a visible label (icon-only buttons are allowed only with an accessible name and a tooltip, and only for secondary actions such as "close").
6. **Every list and screen has four states**: loading (skeleton shaped like the content), empty (says what will appear here and how to make it appear), error (what went wrong, plus Retry), offline (you are offline; changes resume when you reconnect).
7. **A flag is not proof.** Holds and flags are worded as "needs a manual check", never as accusations, for both citizens and staff views of citizens.

## Colors

Restrained palette: neutrals carry the screen; teal marks action and current location; amber is rare and means "look here now".

### Primary
- **Deep teal `primary` #0F5F5C** with white text (7.5:1). Primary buttons, links, the selected navigation item, focus rings, chart series 1.
- `primary-tint` #E3EFEE and `primary-tint-strong` #C9E0DE: selected rows, active nav background, rule-ID chips. Teal text on both stays above 5.4:1.

### Secondary
- **Saffron-amber `accent` #E8A33D**, used sparingly: the live-voice "on air" marker, the current step in a stepper, the undo countdown bar. Amber is a **fill only**; text on amber is `ink` (7.7:1). Never use amber as text or as a thin line on white (2.1:1).

### Neutral
- `ink` #1B1F23 for text, `muted` #5B6470 for secondary text (6.0:1 on white, 5.6:1 on background).
- `surface` #FFFFFF for cards and inputs, `background` #F6F7F5 for the page, `surface-2` #EEF1EE for the sidebar and toolbars.
- `line` #E3E6E1 for dividers only (decorative). Input and control borders use `line-strong` #8A929C (3.15:1, meets the 3:1 non-text rule).

### Status
| Meaning | Fill / icon | Text on white | Tint background |
|---|---|---|---|
| Success (verified, eligible, completed) | `success` #1E7B45 | same | `success-tint` #EAF5EE |
| Warning (needs retake, on hold, query raised) | `warning` #B26A00 | **`warning-ink` #8A5200** | `warning-tint` #FBF0DC |
| Danger (rejected, blocked, failed, destructive) | `danger` #B3261E | same | `danger-tint` #F9E3E1 |
| Info (draft saved, neutral notices) | `info-ink` #1F4E79 | same | `info-tint` #E6EEF6 |

The brief's warning #B26A00 is only 4.2:1 on white, so it is used for icons, borders and fills; warning **text** uses `warning-ink` #8A5200 (6.3:1).

### Named Rules
- **One teal fill per view.** If two teal filled buttons compete, one of them is wrong.
- **Status is text first.** A badge always reads "On hold", "Verified", "Blocked"; colour reinforces it.
- **Charts:** series 1 is `primary`, comparison series use `muted`-family greys; status charts may use the status colours but always with direct labels. Never a rainbow.

## Typography

One family across three scripts: **Noto Sans**, with **Noto Sans Tamil** and **Noto Sans Devanagari** picked up automatically for those characters. Self-host the fonts (web: `@fontsource` packages bundled at build time; Android: bundle the TTFs or use downloadable fonts with the same families). No runtime CDN.

- Weights: 400 regular, 500 medium (labels), 600 semibold (titles, numbers, buttons). No 700+ (Tamil gets heavy fast).
- Body is **16px / 16sp minimum**, line height **1.6** (Tamil vowel signs above and below the line need it). Titles 1.3.
- Letter spacing is 0 for all scripts; never track Tamil or Devanagari.
- Numbers in tables and KPIs use tabular figures (`font-variant-numeric: tabular-nums`). Money is formatted Indian style: ₹1,20,000.
- Monospace only for **identifiers**: rule IDs (`DHAS-R3`), draft refs (`DRF-8K2M4Q1Z`), ARNs, case IDs. Never for prose.
- Tamil words are ~30-50% wider than English; design every label, button and badge for the Tamil length and let text wrap rather than truncate. Truncate (with full text in a tooltip / accessible name) only in dense table cells.

### Hierarchy
| Token | Size | Weight | Use |
|---|---|---|---|
| title | 22px (1.375rem) | 600 | Page title, one per screen |
| panel-title | 18px (1.125rem) | 600 | Card and panel headings |
| body | 16px | 400 | Everything people read |
| label | 14px | 500 | Field labels above inputs, chips, table headers |
| number | 28px | 600 | KPI values |
| code | 14px mono | 500 | IDs only |

Mobile can step the title down to 20sp; body never drops below 16sp.

## Layout

- **Spacing scale (4px base):** 4, 8, 12, 16, 24, 32, 48. Tight inside groups (8-12), generous between groups (24-32). More space above a heading than below it.
- **Web shell:** left sidebar (248px, `surface-2`) with role navigation; content max width 1280px with 24px gutters (16px under 600px). Below 900px the sidebar becomes a top bar with a menu button that opens the navigation as a sheet.
- **Case workspace (web):** two columns from 1100px: conversation (chat or live voice) on the left, case card / checkpoints / documents / timeline on the right. Stacked below 1100px, conversation first.
- **Mobile app:** single column, 16dp gutters, primary action pinned at the bottom of the screen within thumb reach.
- **Responsive down to 360px wide** on every screen. Tables become stacked rows (label: value) under 600px.
- **Step indicators** for any flow with 3+ steps (WhatsApp import, policy upload): numbered steps with titles, current step marked with an amber dot plus "Step 2 of 4" text.

## Elevation & Depth

Flat by default. Depth means "this floats above the page".

- `shadow-1` (cards that sit on the background): `0 1px 2px rgba(27,31,35,.06), 0 2px 8px rgba(27,31,35,.05)`.
- `shadow-overlay` (dialogs, menus, toasts): `0 8px 24px rgba(27,31,35,.16), 0 2px 6px rgba(27,31,35,.08)`.
- Cards inside cards never get a shadow; use a `line` border or a tint instead.

## Shapes

- Radius **12** for cards, panels, dialogs, sheets. Radius **8** for buttons, inputs, list rows and chips inside cards. Radius **999** for pills and status badges.
- Borders are 1px. Focus ring is 3px `primary` outline with 2px offset, on every interactive element, keyboard and D-pad alike. Never remove it without replacing it.

## Components

Every interactive component has default, hover (web), pressed, focus, disabled, loading and error states.

### Buttons
- Height **48** (dp/px) minimum for anything touch or counter-facing. Dense officer tables may use 40px secondary buttons, never for the main action.
- Kinds: **primary** (teal fill, white text: one per view), **secondary** (white, `line-strong` border, teal text), **ghost** (text only, teal), **danger** (red fill for destructive confirmations; destructive actions open a confirm step that names the consequence and asks for a reason where audited).
- Icon + label always. Loading: keep the label, swap the icon for a spinner, set `aria-busy`; never shrink the button.

### Badges and chips
- **Status badge:** pill, tint background + matching ink text + small leading icon. Text from the shared status vocabulary (see translations).
- **Rule chip:** mono rule ID on `primary-tint`, e.g. `DEP-R2`. Failed rules use `danger-tint`. Tapping/hovering shows the rule text when available.
- **Risk badge:** "Risk 72" + reasons on demand; warning tint at 50+, danger tint at 80+.

### Cards / Containers
- White surface, radius 12, `shadow-1` on the page background, 16px padding (24px on wide screens).
- Assistant **cards in chat** (eligibility, documents needed, approval, draft saved, hold, link portal, info) are full-width inside the message column with a 1px border instead of a shadow, a title row with icon + text, and at most one primary action.
- **Approval card** lists every field that will be filled (label: value), then "Left for you to do" as a checklist, then Approve (primary) and Correct (secondary). Correct turns values into inputs in place.
- **Undo bar** appears for the full undo window with a shrinking amber bar and the seconds left in text; Undo is a secondary button that stays in view (sticky) until the window ends.

### Inputs / Fields
- Label always visible above the input (never placeholder-as-label). Hint text below in `muted`; error text below in `danger` with an icon, and `aria-invalid` + `aria-describedby`.
- Height 48, radius 8, border `line-strong`, focus ring as above. Phone inputs show +91. Dates are YYYY-MM-DD in data, localised in display.
- File pickers show accepted types and size limit in the hint ("PDF, JPG or PNG, up to 200 KB" for portal documents).

### Navigation
- Web: sidebar items 48px tall, icon + label, active item `primary-tint-strong` background with `primary-press` text and `aria-current="page"`. Role decides the menu; the admin group is shown only to platform admins.
- Mobile: bottom tab bar with 4 items max (Home, Assistant, Applications, Profile), icon + label always.
- Language switcher (தமிழ் / English / हिन्दी) reachable from every screen, labelled in each language's own script.

### Loading, empty, error, offline
- **Skeleton** blocks in the shape of the content (rows, cards), `surface-2` with a slow shimmer that is disabled under reduced motion.
- **Empty:** short sentence of what appears here + the one action that fills it ("No clients yet. Add the first client.").
- **Error:** what failed in plain words + Retry. Show the server message only if it is human-readable.
- **Offline:** a persistent banner across the top ("You are offline. We will retry when you are back online.") plus paused queries; never a blank screen.

### Conversation (signature component)
- User messages right-aligned on `primary-tint`; assistant messages left on white with border. Streaming text renders as it arrives with a polite live region (`aria-live="polite"`), announced once complete, not per token.
- **Tool chips** under the assistant message: icon + plain name ("Checking eligibility", "Saving draft") + state (running / done / needs a person / failed).
- Voice: a clear on/off state with text ("Listening", "Off") plus the amber on-air dot; transcript lines labelled "Citizen" / "Vakriti".

## Do's and Don'ts

### Do:
- Show the rule ID or source for every AI decision.
- Write for the Tamil string first; check every screen with the longest translation.
- Keep Undo and Approve visible without scrolling while they are valid.
- Use real formats: ₹ with Indian grouping, local dates, +91 phone numbers, masked Aadhaar (XXXX XXXX 1234).
- Respect `prefers-reduced-motion`: transitions 150-200ms ease-out, none when reduced.
- Theme the browser surfaces too: text selection uses `primary-tint-strong`, caret is `primary`.

### Don't:
- Don't use emoji or Unicode symbols as icons; use one stroke icon set (web: lucide).
- Don't use amber or warning #B26A00 as text on white.
- Don't put a coloured bar down one side of a card to show status; use a tint, a full border or a badge.
- Don't use gradients, glass blur, or decorative illustrations.
- Don't show real state, department, scheme names, emblems or flags anywhere. Schemes are the fictional DHAS, DEP and DIC with labels from `/api/schemes`.
- Don't use this system on the demo portal: the portal has its own formal look (navy #1F3A5F header, serif headings, permanent amber DEMO banner) so no one confuses the two.
- Don't use modals for things that can be inline. Dialogs are for confirmations that need a reason (block, view conversation, clear hold) and step-up OTP.
