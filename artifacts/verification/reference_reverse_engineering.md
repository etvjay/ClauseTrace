# Reference reverse engineering: Harvey-style legal AI workspace

Source: `~/workspace/user/files/1001467687_1_csjo.jpg`, supplied by Jason
2026-12-14 23:47 WAT. Purpose: build ClauseTrace against something strong and
real, component by component, instead of inventing a layout.

Method, stated plainly: REA 7.1.0 (`npx rea-agents@latest`) is installed and
verified. Its guidance search for "reconstruct user interface screenshot
layout" returned **no matches**; a second search, "browser screenshot
evidence", returned runtime-observation guidance for live browser/Electron
targets, which does not apply to a static reference image. REA's strength is
reverse engineering binaries, bundles and live applications, not measuring a
screenshot. So this analysis is direct visual measurement of the image
(dimensions and colour samples taken programmatically with PIL, proportions
estimated from the rendered frame). No REA output is claimed where none was
produced. REA remains the right tool later for verifying our own built page
(browser capture, bundle analysis).

## 1. Measured layout

Image: **1080 × 1091 px**, RGB. The product screenshot floats centred on a
white page with black letterbox bars top and bottom (bright rows at centre
column run y≈192–799 of 1091). The app window itself occupies roughly
x≈140–940 (about **74% of image width**) and y≈255–800. Everything below is
measured relative to that app window, not the full image.

### Horizontal structure (three columns)

| Column | Approx. width in image | Share of app window | Role |
|---|---|---|---|
| Icon rail | ~35 px | ~4% | Global navigation: logo/avatar top, +, home, docs, chat, search, clock, library, settings, help bottom |
| Ask rail | ~255 px | ~32% | Conversation: title bar, user prompt, agent reply, version card, next steps, composer pinned bottom |
| Document surface | ~545 px | ~68% | Toolbar, ribbon, review bar, paper sheet |

Rail-to-surface ratio is roughly **1 : 2.1**. The ask rail is a conversation,
not a form: no labels, no dropdowns, prose in, prose out, composer at the
bottom like a chat client. The document surface is the wide, quiet side.

### Vertical structure

- **Ask rail:** title bar ("← Change of Control Analysis … ✕", ~28 px) →
  user prompt block (small avatar glyph, 5 lines) → agent block ("H Finished
  in 12 steps ⌄" collapsible status, then 5-line summary) → **Version 1 card**
  (Word icon, "Version 1", Download right-aligned, light grey fill, ~34 px) →
  Copy / Export row with thumbs up/down right → "Here are some next steps you
  may want to take:" → three next-step suggestions, each with a small return
  arrow glyph, two lines, generous line spacing → large empty space →
  **composer** pinned bottom ("Request a revision or ask a question…", attach
  and tools icons left, expand/mic right, light grey rounded box ~64 px).
- **Document surface:** title bar ("« 📄 Material Contracts Section Draft
  Request.docx ✎" left; Share ghost button, **Export black filled button**, ✕
  right) → ribbon tabs (Home, Insert, Layout, **Review** with count badge 35)
  → review bar (Track changes, Show edits, ‹ 1 of 35 ›, ✓ Accept, ✕ Reject,
  Accept all, Reject all) → paper sheet.

### Document sheet

- White sheet on a very light grey ground, inset about **90 px each side**
  within the surface (text column is only ~65% of surface width), top margin
  ~35 px below the review bar. Thin border, almost no shadow, small radius.
- Sheet internal margins are wide: text starts ~35 px inside the sheet edge.
- Content hierarchy: **MATERIAL CONTRACTS** (bold, uppercase, ~13 px at
  screenshot scale) → body paragraph → **A. Overview of Change of Control
  Provisions** (bold section head) → intro line → **table** (Category /
  Count / Representative Agreements, hairline row rules, counts rendered as
  bracketed citation pills like `[4]`) → **B. Agreements with Termination
  Rights…** → dense body text with **inline red citations and red underlined
  source names** woven into the prose.

### Typography

- UI chrome: humanist sans (Inter-like), 11–13 px at screenshot scale,
  regular weight body, medium/semibold only for titles and buttons. Nothing
  is large; the whole interface is dense and quiet.
- Document: small serif-leaning body text (~10–11 px rendered), 1.45–1.55
  line height, justified feel, bold uppercase document title, bold sentence-
  case section heads. Headings are weight changes, not size jumps: title is
  barely larger than body.
- Citation pills: tiny bracketed numerals `[4]`, `[12]`, muted, superscript
  feel. Source names in the table and body are **red, underlined** links.

### Colour palette (sampled + visual)

| Role | Approx. hex | Notes |
|---|---|---|
| Page / app ground | `#ffffff` to `#fafafa` | Sampled sheet `#fdfffe`, composer `#f5f5f5`, icon rail `#f7f7f5` |
| Borders / hairlines | `#e5e5e5`–`#e8e8e8` | Every separation is a hairline, no heavy dividers |
| Ink | `#111111`–`#1a1a1a` | Near-black, never pure black text |
| Muted text | `#6b7280` approx. | Status lines, placeholders, tab labels |
| Primary action | `#111111` filled | Export button is black with white text; Share is ghost |
| Citation / source accent | `#b42318`–`#c0392b` red | Red underlined source names, red inline citation text; the only saturated colour in the product |
| Version card fill | `#f5f5f5` | Light grey, no border emphasis |
| Selected nav item | `#ececec` pill | Home icon highlighted with soft grey rounded square |

One accent colour total, and it means "source". Everything else is greyscale.
That restraint is the trust signal.

### Spacing rhythm

- 4/8 px rhythm throughout: 8 px gaps in toolbars, 12–16 px block gaps in
  the rail, 24–35 px around the sheet.
- Radius: small everywhere, 6–8 px cards/composer, 4 px buttons. No pills
  except the selected nav item and count badge.
- Density: high. The rail fits prompt + reply + version + 3 next steps +
  composer in one viewport with whitespace to spare, because type is small
  and chrome is minimal.

### Component inventory

Left (ask rail): back arrow + matter title + overflow + close; user prompt
with avatar glyph; agent identity glyph ("H"); collapsible steps indicator
("Finished in 12 steps"); agent summary prose; version card (file icon,
Version 1, Download); Copy/Export actions; feedback thumbs; next-steps
suggestions with return-arrow glyphs; composer with placeholder, attach,
tools, expand, mic.

Right (document surface): collapse chevrons; document icon + filename +
edit pencil; Share; Export (primary); close; ribbon tabs with badge count;
track-changes toggle; show-edits toggle; edit pager (1 of 35); Accept /
Reject / Accept all / Reject all; paper sheet; document title; section
heads; summary table with citation pills; body prose with inline red
citations and red underlined sources.

## 2. Interaction model implied

1. **Ask in natural language**, with attachments and precedent documents as
   context ("based only on the provisions… Leverage the attached precedent
   memo"). The prompt is a brief, not a form.
2. **Agent works in steps**, shown as a collapsible "Finished in 12 steps"
   status. Work is auditable after the fact, quiet during.
3. **Output is a versioned document**, not a chat bubble: Version 1 card with
   Download, rendered live on the right surface. Revisions presumably create
   Version 2, 3…
4. **Next steps are suggested**, three concrete follow-ups, one click each.
   The agent proposes the workflow, the lawyer steers.
5. **Document edits are reviewable**: 35 tracked edits, pager, Accept/Reject
   per edit or all. The human keeps final authority over every change.
6. **Citations jump to source**: bracketed pills and red source names are
   links; the claim and its evidence are one click apart, inside the prose
   itself rather than in a separate panel.

The model in one line: conversation on the left produces a reviewable,
cited document on the right, and the lawyer accepts or rejects.

## 3. Mapping to ClauseTrace

Current state read from `demo/index.html` (896 lines) after the split-
workspace build. Status: **have** / **partial** / **gap**.

| Reference component | ClauseTrace equivalent | Status | Gap |
|---|---|---|---|
| Icon rail (global nav) | Site header with badges | Gap | No icon rail; header is a marketing banner. Low value tonight, skip or slim |
| Ask rail 32% width | `.rail` 360 px in `.workspace` grid | Have | Ours is fixed 360 px; at 1180 px wrap that is ~31%, close to reference 32% |
| Matter title bar (← title … ✕) | "Ask your NDA" heading | Partial | No back/overflow/close, no matter name; title is generic, not the document |
| User prompt as prose | Paste textarea + preset dropdown + question input | Partial | Form-like, labelled; reference is conversational. Labels add friction judges feel |
| Steps indicator ("Finished in 12 steps") | Status line text | Gap | No collapsible steps; our pipeline stages (extract → traverse → answer) are exactly this, unshown |
| Agent summary prose | Verdict chip + rationale on paper | Have | Ours is structured verdict-first, arguably stronger for NLI |
| Version card + Download | Export answer button in toolbar | Partial | Export exists; no version concept. History entries are our versions, unlabelled as such |
| Copy / Export + feedback | Export only | Partial | No copy-to-clipboard, no feedback affordance |
| Next steps suggestions | Suggested next questions | Have | Present, click-to-ask, reuses persisted graph. Matches reference behaviour |
| Composer pinned bottom | Question input + Ask button mid-rail | Partial | Not pinned; rail is a form stack. Reference composer anchors the rail |
| Document title bar + Share/Export | Toolbar: doc name, arm badge, Export | Have | Close match; ours lacks Share (fine) and filename edit affordance |
| Ribbon tabs (Home/Insert/Layout/Review) | None | Gap | Word cosplay; low value. A slim tab row (Answer / Evidence / Graph / Document) would be the honest equivalent |
| Review bar (track changes, Accept/Reject) | None | Gap | No accept/reject. Our equivalent: Needs-human-review state + evidence click-to-verify. A "mark reviewed" per evidence row could mirror it |
| Paper sheet, wide margins | `.paper` margin 18 px, padding ~28 px | Partial | Sheet exists; margins narrower than reference (~90 px inset). Widening sells the document feel |
| Doc title / section heads | `.dochead` serif uppercase | Have | Similar hierarchy |
| Summary table with citation pills | Evidence rows `[1] [2]` with offsets | Have | Ours adds span ID + char offsets, stronger provenance than `[4]` |
| Inline red citations in prose | Yellow `<mark>` highlights in document | Partial | Highlights exist, click-to-locate works; colour language differs. Reference red = source; ours yellow = highlight. Either is defensible, consistency matters |
| Red underlined source names | Graph path node chips (navy pills) | Partial | Ours is more explicit (typed edges); reference is subtler. Navy pills are louder than anything in reference |
| Greyscale + one accent | Navy/teal/yellow/red multi-accent | Gap | Biggest visual difference. Reference restraint reads "law firm"; ours reads "hackathon" |
| Small dense type | 14.5 px body, 34 px brand | Partial | Ours is larger and airier; reference density signals professional tool |
| History | Question history with verdict chips | Have | Reference implies matter history via icon rail; ours is explicit per session |

## 4. Prioritised build list for tonight

Only high-value items, ordered by judge-visible impact per hour:

1. **Greyscale discipline.** Demote navy/teal to ink and hairlines inside the
   workspace; keep one accent for evidence/source (keep yellow highlight or
   adopt reference red for citations, not both loudly). Export button black
   filled like reference. This single change closes most of the visual gap.
2. **Sheet proportions.** Widen paper inset (margin ~48–64 px sides on
   desktop, internal padding 40 px), narrow the text column. Document feel
   comes from margins, not decoration.
3. **Steps indicator.** Replace the status line with a collapsible
   "Finished in 3 steps" (Extracted graph · Traversed N edges · Answered
   with M citations) using real counts from the API response. Mirrors the
   reference and shows the internal implementation the organisers asked for.
4. **Composer pinned to rail bottom**, question input + Ask in one rounded
   box, presets as small chips above it. Removes form feel.
5. **Version labelling.** History entries become "Version 1, 2, 3…" cards
   with verdict chip and download, matching the reference card. Data already
   exists in history state.
6. **Citation pills inline.** In the rationale, append `[1] [2]` pills that
   scroll to the evidence row and highlight the span, mirroring reference
   inline citations. Evidence rows already carry the numbers.
7. **Slim tab row on the surface** (Answer · Evidence · Graph · Document)
   scrolling to sections, as the honest equivalent of the ribbon. Optional
   if time remains.
8. **Type scale down inside workspace** (body 13.5 px, headings by weight not
   size) for professional density. Cheap CSS change, do with item 1.

Explicitly not tonight: icon rail, Share, track-changes accept/reject,
ribbon cosplay, feedback thumbs. They imitate the reference without serving
ClauseTrace's claim.

## Bottom line

The reference's strength is not any single component; it is restraint:
greyscale, hairlines, small type, one red accent meaning "source", and a
document that looks like a document. ClauseTrace already has the harder
parts, live ask, verdict, offset-exact evidence, typed graph path, history,
next questions, export. The gap is presentation discipline, and items 1–4
above close most of it in CSS and small markup changes.
