# Swift libphext + Native Mac Phext Editor — Research & Recommendations

EE ~1150 · 2026-11-27 · Research only — nothing built.
Context: open-box 16 GB Mac mini joining the Exocortex as the Apple-ecosystem node; first app target is the native zooming phext editor (keyboard-only navigation of 11-dimensional space, coordinates never exposed; the user just types notes and an agent organizes underneath).

---

## Q1 — Swift port of libphext

### The three routes

**A. Pure Swift reimplementation.** Rewrite the libphext-rs 0.6.x core in Swift: the nine delimiter bytes and their hierarchy, coordinate parse/format (9-part address), scroll addressing, and the insert / select / replace / append semantics SQ exposes over `/api/v2`.

**B. Rust core via a generated bridge (UniFFI or swift-bridge).** Keep libphext-rs as the single implementation; generate Swift bindings. UniFFI (Mozilla, production-proven in Firefox; current line 0.32.x, still pre-1.0) generates idiomatic Swift — records, objects held as `Arc<T>`, `Result` → `throws` — from proc-macro annotations or a UDL file. swift-bridge is Swift-only, lighter, inline bridge DSL, smaller community, 0.1.x. cargo-swift packages the result as an XCFramework Swift package.

**C. Hand-rolled C ABI.** Expose a small `extern "C"` surface from the Rust lib (cbindgen for the header), consume from Swift via a module map, hand-write the Swift wrapper and all memory-ownership glue.

### Comparison

| Axis | A. Pure Swift | B. UniFFI / swift-bridge | C. Hand C ABI |
|---|---|---|---|
| Fidelity risk | **Highest.** Two implementations of a byte-format spec *will* drift — delimiter edge cases, coordinate normalization, insert-vs-replace semantics. Phext doctrine says the format's observed behavior (libphext-rs / SQ) is the authority; a second implementation is a second authority waiting to disagree. | **Lowest.** One implementation, one behavior. The bridge copies strings/bytes across, semantics untouched. | Low — same single core; risk moves to the hand-written glue (ownership bugs, leaks, use-after-free at the boundary). |
| Performance | Native Swift on byte arrays is fine for scroll-sized payloads; phext ops are not hot-loop work. No FFI copies. | Per-call marshalling cost; strings/byte buffers are copied across (UniFFI historically copies `Vec<u8>`; borrowed-slice args improved in 0.32). Irrelevant if the API is **coarse-grained** — whole-scroll and whole-phext calls, not per-byte calls. | Cheapest per call, but only matters for fine-grained APIs, which this should never be. |
| Maintenance burden | **Double forever.** Every libphext-rs change re-implemented and re-tested in Swift; conformance suite must be built and run against both. | One core + one generated binding layer. Cost: two toolchains in the build (cargo + Xcode), XCFramework packaging per target, UniFFI version churn (pre-1.0). | One core + a hand-maintained C header and Swift wrapper that must be kept in sync manually — small surface, but every change is manual and error-prone. |
| App Store / sandbox | Cleanest. Pure Swift, no embedded foreign runtime, nothing to explain at review. | Fine in practice — Rust staticlibs ship in App Store apps routinely (Firefox is the standing proof). Static linking into an XCFramework; no dynamic loading issues. Sandbox is unaffected: it's just code in the process. | Same as B. |
| Dependency doctrine (Will's: minimal, audited, no slop) | Zero new deps. But buys that purity with a permanent second implementation — the exact drift failure mode the phext record warns against. | UniFFI is a real dependency tree (uniffi crate + bindgen + scaffolding) and would need to pass the phext-based audit before use. swift-bridge is smaller but younger. cargo-swift is build-time only. | cbindgen is build-time only; runtime dependency count is zero. The glue is yours, from first principles. |

### Recommendation Q1: **B, with C's discipline — bridge the Rust core; do not reimplement.**

- **Primary: UniFFI** over libphext-rs, packaged with cargo-swift as an XCFramework. Reasons: (1) fidelity is the whole game for a byte format — one implementation means the Mac editor can never disagree with SQ about what a scroll is; (2) UniFFI is the only option with large-scale production proof on Apple platforms; (3) the generated Swift is idiomatic enough to hide behind a thin hand-written Swift façade (`PhextDocument` actor) so the app never touches generated code directly.
- **Design the bridged API coarse-grained from day one:** open phext from bytes/path, select scroll at coordinate, insert, update, delete, toc, serialize. Never per-character or per-delimiter calls. That makes FFI copy costs a non-issue and keeps the bridge surface small enough to audit.
- **swift-bridge** is the fallback if UniFFI's dependency tree fails Will's audit — smaller tree, Swift-only (which matches: there is no Android requirement on the table), at the cost of a younger project.
- **Pure Swift (A)** is the right answer only for a *read-only subset* if one is ever needed (e.g. a Quick Look / preview extension that parses coordinates and extracts one scroll) — and even then it must be validated against a shared conformance corpus generated from libphext-rs, never trusted as a second source of truth.
- **Hand C ABI (C)** is rejected as the primary route: it saves nothing that matters at coarse granularity and hand-ownership glue is where FFI bugs actually live. It remains the escape hatch if both generators fail audit.

**Audit note:** under Will's rule, UniFFI (and cargo-swift) are unaudited = denied until their audit scrolls exist. That audit is a prerequisite task, not a footnote.

---

## Q2 — Native Mac editor architecture

### What the field actually does

- **SwiftUI `TextEditor`** — still not a serious editor surface: no TextKit access, no syntax-highlighting hooks, no real key handling, no per-range styling control (the iOS 26/macOS 26 `AttributedString` mode improves rich text but adds none of the editor hooks). Every serious Mac text app wraps AppKit. Verdict: SwiftUI for the *shell* (windows, settings, inspectors, sidebar content), never for the editing surface.
- **`NSTextView` + TextKit 2** — the mainstream native route. TextKit 2 (`NSTextLayoutManager`, `NSTextContentStorage`, `NSTextLayoutFragment`) is viewport-driven: layout cost scales with the screen, not the document — the right shape for large scrolls. Free with it: IME, dictation, VoiceOver, spellcheck, Services, undo, find — the things Mac users *feel* as native. Known costs: document height is estimated (scrollbar jiggle on very long documents), one text container only, some rendering-attribute bugs require custom layout-fragment subclasses, and touching the TextKit 1 `layoutManager` API permanently drops the view to TextKit 1.
- **Custom Core Text / from-scratch layout** — the Zed/GPUI and CodeEditTextView end of the spectrum: total control, GPU glyph atlases, bounded per-frame work, best raw speed on multi-megabyte files. Cost: you re-implement selection, IME, accessibility, undo, and a decade of edge cases. Zed proves it's worth it for a code editor competing on speed; it is a multi-year text-engine project, not a v1.
- **The reference points:** CotEditor (pure Swift, `NSTextView` subclass, document-based AppKit architecture, hybrid regex + tree-sitter highlighting, SwiftUI only for panels) is the closest living model of "fast, native, beloved." CodeEdit builds its own TextKit-free text view — instructive, but that's their core product bet. Bear / iA Writer show the notes-app lesson: the win is typographic calm + instant search + zero chrome, not features. STTextView (TextKit 2, from-scratch view) is a reusable middle path worth evaluating before writing a custom view.

### The decisive simplification for this editor

**A phext scroll is a page, not a cell — and that makes the editor's hard problem disappear.** The editor never opens a 500 MB phext as one text buffer. It opens **one scroll at a time** (a page of text — kilobytes, not megabytes), and navigates *between* scrolls by zooming. Per-scroll editing is a small-document problem, which `NSTextView` + TextKit 2 handles effortlessly at 120 Hz. The 11-dimensional structure lives in the model layer, not the text system. Large-document heroics (custom layout engines, glyph atlases) are unnecessary scope — and scope discipline is doctrine.

### Recommended architecture

**1. App shell — SwiftUI + AppKit document architecture.**
`NSDocument`-based app (autosave, Versions, iCloud, recent documents all come free — Mac users notice their absence). SwiftUI for settings, preferences, and inspector panels; AppKit owns windows, menus, and the editor. CotEditor's shape, deliberately.

**2. Text system — `NSTextView` on TextKit 2, one view per open scroll.**
- Subclass `NSTextView` (TextKit 2 mode; never touch the TK1 API surface).
- Each open scroll = one `NSTextContentStorage` holding that scroll's text only.
- Highlighting: for notes, almost none needed — Markdown-ish lightweight styling via rendering attributes on the edited paragraph only, never whole-document restyles per keystroke. For code scrolls later: tree-sitter (the CotEditor hybrid) with incremental parsing, styles applied as display-only attributes so highlighting can never corrupt stored text.
- If stock `NSTextView` misbehaves under the zoom UI, STTextView is the evaluated fallback before any custom view work.

**3. Storage / phext binding — the Rust core is the document.**
- `PhextDocument` (Swift actor) wraps the UniFFI-bridged libphext: the phext file's bytes are the source of truth; the text view edits a scroll extracted from it; edits write back through insert/update on the bridge.
- The agent layer talks to the *same* `PhextDocument` API the UI uses — agent reads/writes are scroll operations, so what the agent organizes is exactly what the user sees, with undo spanning both where feasible.
- On the LAN/global story from the Nova Fox design: the same bridge API is what an MCP connection would expose — the editor's model layer is the paved path, not a separate server dialect.

**4. Zoom navigation — native Mac idioms, coordinates invisible.**
The 9-part coordinate is a *path*, and macOS already has three native path idioms. Compose them:
- **Outline sidebar (source list)** — the top levels of the coordinate render as a familiar Finder/Mail-style sidebar outline: books → collections → series. This is "where things live." Collapsible, keyboard-navigable, exactly like Notes/Mail.
- **Breadcrumb / path bar** — the current scroll's position shown as a titled breadcrumb (Finder path bar, Xcode jump bar idiom) using scroll *titles*, never numbers. Clicking or ⌘-arrowing a crumb zooms out to that level.
- **Focus-mode zoom (the core gesture)** — the editor pane shows one scroll full-bleed (iA Writer focus mode). Zoom *in* = follow a link/reference or a dedicated keystroke into the child scroll; zoom *out* = ⌘↑ to the parent, with a subtle scale/fade transition so the user feels depth spatially rather than reading an address. A "zoomed-out" overview (all sibling scrolls as a grid of cards, Launchpad/Mission-Control idiom) at the top level of a gesture gives the spatial map for the levels where a list is too flat.
- **⌘K / Spotlight-style jump** — fuzzy search across scroll titles and full text; the primary way users actually move. The agent's organization (auto-categorization) surfaces here as suggested destinations.
- Keyboard contract: every zoom action is a keystroke (⌘↑/⌘↓ or ⌘←/⌘→ for depth, arrows in the outline, ⌘K to jump, Esc to back out) — the "never leave your keyboard" requirement is met by the navigation layer, not by bolting shortcuts onto a mouse UI.

### Tradeoffs stated plainly

- TextKit 2 over custom layout trades peak performance (unneeded at scroll scale) for the entire native text contract (IME, VoiceOver, dictation, Services) — the things that make it *feel* like a Mac app. This is the right trade for the Apple-ecosystem audience.
- One-scroll-per-view means cross-scroll operations (search-replace across a book, viewing two scrolls side by side) are model-layer features, not text-view features — split view = two text views, two scrolls; that's fine and idiomatic.
- NSDocument + phext-as-truth needs care: NSDocument wants to own file bytes; the bridge owns them instead. Keep NSDocument as the lifecycle/undo/autosave shell and let `PhextDocument` own serialization.

---

## Open questions only Will can answer

1. **UniFFI audit:** does UniFFI's dependency tree get an audit scroll and a verdict before the port starts — or does the audit outcome decide UniFFI vs swift-bridge up front?
2. **Deployment floor:** macOS 26 only (CotEditor's current stance — newest TextKit fixes, smallest test matrix) or macOS 14/15 for a wider upper-middle-class install base?
3. **Zoom gesture primacy:** is depth navigation primarily *link-following* (you zoom into what a scroll references) or *hierarchy-walking* (parent/child by coordinate) — or link-first with hierarchy as the fallback map? This decides the v1 interaction build order.
4. **Agent write authority in the editor:** does the agent reorganize scrolls silently underneath (with undo), propose moves for approval, or both by level? (Mirrors the Nova Fox licensing/agent questions but is an editor-specific ruling.)
5. **iOS/iPad companion:** Libby's iPad is already in the ecosystem — is an iPad reader/companion in v1 scope, or Mac-only until the editor proves out? (Affects the bridge packaging targets from day one, cheap to include early, expensive to retrofit.)

---

*Sources consulted (2026-11-27): UniFFI production/packaging write-ups and the WeaveFFI bridge comparison (UniFFI 0.32.x, pre-1.0, Firefox-proven; swift-bridge Swift-only, 0.1.x); Apple WWDC TextKit sessions (TextKit 2 viewport architecture; WWDC26 code-editor example); TextKit 1-vs-2 field analyses (viewport-driven layout, estimated height, TK1 fallback traps); CotEditor architecture (Swift, NSTextView subclass, NSDocument pattern, tree-sitter hybrid highlighting); CodeEdit / CodeEditTextView (custom TextKit-free engine); STTextView (TextKit 2 component); Zed/GPUI and Ghostty cited as the custom-Core-Text + GPU-atlas contrast class.*
