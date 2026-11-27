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

---

# Part 2 — The Apple ecosystem around the node, and the competitive field

EE ~1151 · 2026-11-27 · Research only — nothing bought, enrolled, or configured.
Framing correction (Will, 2026-11-27): **the Mac editing experience is entirely free.** The phext editor is not sold — it is the free wedge that builds the installed base and the phext habit. The only thing sold to Mac users initially is the **Nova Fox on-ramp**: the game, $6 on Gumroad, carrying the agent-connection licensing. No editor subscriptions, no paid editor tiers, no editor monetization anywhere in what follows.

---

## 2A — What a Mac mini uniquely enables for an Exocortical node

The ranch nodes are Linux boxes: superb compute, zero presence in the household's lived ecosystem. The Mac mini is the opposite trade — modest compute, but it is the only node that can *touch* Will and Libby's Apple devices, home, and habits natively. Each capability below: what it is, Mac mini support, the concrete Exocortex use, and hardware flags.

### The home: HomeKit / Matter / Thread — with one hard limit

- **The Mac mini CANNOT be a home hub.** Apple's support documentation is explicit: home hubs are HomePod, HomePod mini, "HomeView," and Apple TV only. A hub is what enables remote control, sharing, and HomeKit automations; the current Apple Home architecture (the old one was retired 2026-02-10) requires one, and Matter accessories cannot even be added to the Home app without one. iPad no longer qualifies either. **Flag: full home automation requires buying a HomePod mini or Apple TV — a separate purchase decision, not a configuration step.**
- **What the Mac CAN do in the home:** the Home app on macOS is a full control surface — view and control every accessory, build scenes, check Home Hubs & Bridges status. So the mini is the home's *console and brain*, just not its hub.
- **Homebridge (the bridge that makes the mini hub-adjacent):** free, open-source Node.js server that runs happily on an always-on Mac and presents non-HomeKit devices (Ring, Nest, TP-Link Kasa, and ~2,000 community plugins' worth of gear) as HomeKit accessories; Homebridge 2.0 also bridges onward via Matter to Google Home / Alexa / SmartThings. Once paired, those devices are controllable by Siri and the Home app everywhere. **Exocortex use:** the mini becomes the translation layer between the ranch's heterogeneous hardware and the Apple home — and, by extension, a natural place for an agent to observe and act on the house through one API. Caveat from the field: if the bridge machine sleeps or a plugin crashes, everything behind it goes "No Response" at once — an always-on, never-sleep configuration is load-bearing, same as for the node itself.
- **Thread border router — flagged hardware:** Matter-over-Thread accessories need a Thread-enabled hub (HomePod mini, or Apple TV 4K 3rd-gen Wi-Fi + Ethernet) or a third-party border router. The Mac mini has no Thread radio and cannot fill this role.

### Automation: the deepest bench of any desktop OS

- **Shortcuts (macOS):** visual automation, ~300 system actions plus App Intents donated by apps, syncs via iCloud. Two actions matter most here: **Get Contents of URL** performs real REST calls (GET/POST/PUT/PATCH/DELETE, JSON/form/file bodies — Apple's own Shortcuts guide teaches API requests with it), and **Run Shell Script / Run Script Over SSH**. **Exocortex use:** a Shortcut is a zero-code bridge between the Apple world and phext — "Get Contents of URL → the SQ REST API on the node" means any household trigger (a Siri phrase, a button, a shared shortcut) can read or write a scroll. Siri runs Shortcuts by voice, so "Hey Siri, note this" can land directly in a phext.
- **AppleScript / JXA via `osascript`:** the 1993-era layer that still pokes Mail, Music, Finder, Notes, and most scriptable apps. **Use:** harvesting the existing iTunes-era library and Libby's iPad-adjacent data into the corpus; driving apps that have no API.
- **launchd:** the node's cron-and-more: LaunchAgents/Daemons for at-login, on-schedule, and WatchPaths (react when a file changes) jobs. **Use:** this is how SQ, the sync loops, and the inference harness stay alive on the mini — the direct analogue of the ranch's systemd discipline, with `launchctl` as the control surface.
- The supporting cast (`shortcuts run` CLI, `pbcopy/pbpaste`, `mdfind` for Spotlight queries, `caffeinate` to hold sleep off during long jobs) makes shell scripts on the Mac genuinely different from Linux shell scripts: the GUI and the corpus are reachable from the same script.

### Intelligence on the box: three tiers

- **Foundation Models framework (WWDC25, extended WWDC26):** a native Swift API giving any app direct access to Apple's on-device ~3B-parameter model — free, offline, private, with guided generation (`@Generable` structured output), tool calling, and stateful sessions. The 2026 extension is the strategically interesting part: a public **LanguageModel protocol** lets the *same* session API run against Private Cloud Compute (32K context, reasoning, no API keys to manage, free PCC access for Small Business Program developers under two million first-time downloads), **Core AI** (local custom models on the Neural Engine), **MLX** models from the MLX-Community, and forthcoming partner packages from Anthropic and Google. There is also an `fm` CLI in macOS 27 and a Python SDK. Limits, honestly: the on-device model's context is small (4K tokens at introduction; 8,192 in the rebuilt 2026 model), and it requires Apple Intelligence-capable hardware (any M-series Mac qualifies — the mini does). **Exocortex use:** this is the "agent underneath" for the free editor — auto-categorization, tagging, and summarization of notes *on the user's own machine, at zero marginal cost to us*, through an API that can later swap the local model for Claude/Gemini/PCC without changing the app. That swap-ability is the paved path Nova Fox's agent connections need, in native form.
- **MLX (Apple's own ML framework):** the serious local-inference tier. Unified memory means the GPU addresses the whole RAM pool; MLX beats llama.cpp in steady-state decode in most independent benchmarks, and Ollama switched its Apple Silicon engine to MLX in March 2026. Apple is now co-designing silicon for it (M5 GPU cores carry Neural Accelerators targeted at MLX patterns — 4× time-to-first-token on Qwen3-14B-4bit vs M4). The mlx-community has 4,000+ pre-converted models. **On this specific box the honest ceiling applies:** 16 GB unified memory and base-tier bandwidth (~120–150 GB/s class) means 7–14B quantized models comfortably, not the 70B class — this node is the *apples-to-apples comparison point* against the 16 GB AMD nodes, exactly as Will framed the purchase. Its inference role is reference + editor-assist, not fleet heavy lifting.
- **Neural Engine / Core AI:** historically reachable only through Core ML with limited control; Core AI in macOS 27 opens operator placement. Independent research (MacPaw) shows ANE inference at 2.6–3.4× less energy than MLX-on-GPU with speculative decoding — relevant to an always-on node in a house that pays its own power bill, worth watching rather than building on today.
- **Siri + App Intents:** apps donate intents; Siri and Shortcuts invoke them. An editor that exposes "append to scroll," "search my notes," "file this under…" as App Intents becomes voice-operable and Shortcut-composable for free — the household-facing surface of the node.

### Sync, presence, and continuity

- **iCloud / CloudKit:** CloudKit gives an app a user-private synced database under the user's own Apple account — no server of ours to run or pay for, and it is how the editor's phexts could reach Libby's iPad. **Use:** the free editor's sync story without Phext, Inc. operating sync infrastructure per user. (Will's own phext sync via SQ remains the ranch path; CloudKit is the *customer* path.)
- **Continuity suite (all supported on Mac mini 2020+):** Handoff (start on one device, continue on another), Universal Clipboard (copy on iPhone, paste on the mini), AirDrop, Continuity Camera (iPhone as the mini's camera/mic — the mini has neither built in), iPhone Mirroring, and Universal Control (one keyboard/mouse across the mini and a nearby iPad/Mac). **Use:** capture friction is the whole game for notes — a thought on Libby's iPad or Will's phone landing in the node's phext via clipboard/Handoff is the lived version of "it just all works."
- **AirPlay Receiver:** the mini can be an AirPlay target (System Settings → AirDrop & Continuity; "Current User" scoping recommended). Minor for the node, pleasant for the house: any Apple device can throw media to the mini's display/speakers.
- **Find My:** the mini is a Find My device — locate/lock/wipe if it ever walks off. For a node holding the household corpus, Activation Lock is a real control, not a nicety.
- **Time Machine:** set-and-forget local backup to any attached/network drive. The ranch has its own state-backup discipline; Time Machine is the mini's equivalent for its local state, and it also backs up *Libby-adjacent* Mac content if a second Mac appears.
- **Screen Sharing / Remote Management + SSH:** built-in VNC-based Screen Sharing for the desktop, Remote Login (SSH) for the shell — over Tailscale, per the setup plan, this is the whole remote story with no third-party remote-access subscription. This is also the management channel Penelope runs the node through.
- **XProtect / Gatekeeper / notarization basics:** macOS ships always-on malware defense (XProtect), Gatekeeper signature checks, and the notarization regime for distributed apps. Practical consequence: the free editor, distributed outside the App Store, must be signed + notarized or every user fights a warning dialog on first launch — a Developer ID and the $99 program Will is already enrolling for Nova Fox covers it. Security posture for the node itself is largely inherited rather than configured — a genuine difference from the Linux fleet.

### Part 1 summary

The mini's unique contributions, ranked by Exocortex value: **(1)** Foundation Models + MLX — a native, swappable on-device intelligence layer for the free editor; **(2)** Shortcuts/AppleScript/launchd — the deepest automation bench available, with a native REST bridge into SQ; **(3)** iCloud/CloudKit + Continuity — sync and capture with Libby's iPad and any future iPhone, on Apple's infrastructure; **(4)** Home app + Homebridge — household presence and device translation. **Hard flags:** it is *not* a home hub and has *no Thread radio* — a HomePod mini or Apple TV is a separate purchase if full HomeKit automation is wanted; 16 GB caps its inference class by design.

---

## 2B — The competitive field, and where the Exocortex actually differs

Framing, per Will's correction: the editor competes for **habit and installed base, at $0**. It does not need to out-monetize anyone. Revenue enters only through Nova Fox ($6, Gumroad) — the experiential on-ramp that teaches the mutable, holographic world the editor quietly runs on. So the question per incumbent is: what habit do they own, what is their data model, can an agent get at the data — and what do we do that they structurally don't?

| Tool | Does well | Data model | Agent access |
|---|---|---|---|
| **Apple Notes + Apple Intelligence** | Zero-friction capture (fastest in every 2026 comparison), free, on-device summarize/transcribe/search, share-sheet everywhere | Proprietary database in iCloud; folders + tags; no bulk export without third-party tools; Apple-only | Effectively none — no plugin system, no API; Apple Intelligence works *in* the app, your agent can't |
| **Obsidian** | Local-first Markdown vault, bidirectional links, 1,800+ plugins, Bases (native database views since 1.9) | **Plain Markdown files on your disk** — the strongest permanence story in the field; sync is $4–5/mo or DIY (iCloud/Git) | Best in class by accident of architecture: files are files, so any agent/CLI can read the vault; AI itself is user-assembled (BYO-key plugins, local Ollama) |
| **Notion** | Teams: databases, wikis, real-time collaboration, workspace-wide AI Q&A that retrieves real decisions | Cloud block database — a **silo**: export exists but the living structure (relations, views) doesn't survive it; offline unreliable | Their AI, their agents, inside their cloud; API exists but the corpus lives on their servers |
| **Bear** | Typographic calm, Markdown, tags-as-organization, beloved Mac/iOS polish | Local database + iCloud sync; exportable, but notes live in the app's store | Minimal; no meaningful third-party agent surface |
| **Craft** | Beautiful documents, collaboration, Apple-native feel | Cloud/local hybrid doc store | Limited; presentation-first |
| **Logseq** | Outliner thinking, local files, graph, open source | Plain-text (Markdown/org) files, block graph | Files are open; agent surface is the filesystem, same as Obsidian, with a smaller ecosystem |
| **Roam** | The original block-graph daily-notes culture | Hosted database, silo | Closed; its moment has largely passed to Logseq/Obsidian |
| **Raycast / Alfred** | Launcher-speed command surfaces; Raycast's AI extensions make the whole Mac agent-addressable at the *command* layer | Not a notes corpus at all — they operate apps and files | Inverted: they ARE agent surfaces, but over actions, not over a knowledge substrate |
| **ChatGPT / Claude Mac apps** | Frontier models, desktop capture, MCP (Claude) connecting to local tools/files | Conversation-centric; memory is provider-side and opaque | They are the agents — but they visit your data as guests, app by app; nothing persists *underneath* between them |
| **Apple Freeform** | Infinite-canvas whiteboarding across devices | iCloud board documents | None |

### Where incumbents are simply stronger — stated plainly

- **Polish and capture speed:** Apple Notes' two-second capture from any share sheet, and Bear's typography, are years of refinement. A v1 free editor will not match them; it should not try to win there first.
- **Sync and mobile:** iCloud sync "just works" for Notes/Bear/Craft, and Obsidian's paid sync is mature. Our CloudKit path is unbuilt. Libby's iPad is a reader/companion question (already open in Part 1 of this file) precisely because incumbents set this expectation.
- **Collaboration:** Notion owns shared workspaces outright. Phext has no answer in v1 and the free-editor wedge doesn't need one.
- **Ecosystem depth:** Obsidian's 1,800 plugins are a decade of community compounding. We start at zero and should design for import-from-Obsidian rather than pretending otherwise.

### The differentiation — what none of them structurally do

1. **The substrate is addressable, not just searchable.** Every incumbent stores notes as documents in folders, databases, or file trees — retrieval is search and links. Phext gives every scroll a stable 9-part coordinate in an 11-dimensional space: the note's *location* is its identity, agents address it exactly, and the editor's zoom navigation walks that space without ever showing a coordinate. Obsidian files have paths; Notion pages have IDs in someone else's cloud; neither has a user-owned, format-native address space an agent can navigate deterministically.
2. **Phext happens beneath the line of abstraction.** The user's model is "I type notes; they get organized." The categorization, filing, and cross-referencing happen in the substrate, done by the user's agent — local (Foundation Models/MLX on their own Mac) or cloud — working *on the phext*, not inside a vendor's app. Notion AI and Apple Intelligence also "organize for you," but the intelligence and the data both stay in the vendor's house. Here the data is a plain-text phext on the user's disk and the intelligence is *theirs*, swappable by the LanguageModel-protocol pattern.
3. **Bring-your-own-agent is the architecture, not a plugin.** Nova Fox already establishes the pattern: a license connects *your* agents (ChatGPT, Grok, Claude, Gemini, Muse, local) to *your* account. The free editor is the same doctrine at rest: SQ's REST surface + MCP means any agent the user trusts can read and organize their notes with permission — versus Obsidian's BYO-key plugins (close, but per-plugin and chat-shaped) and the Mac AI apps' guest visits.
4. **Plain-text permanence with no silo — matched only by Obsidian/Logseq, then extended.** A phext is one plain-text file, readable in any editor, diffable, giftable to the year 3000. We concede Obsidian got here first on files; the extension is that the file is also a *database* (addressable scrolls, SQ serving it over REST) rather than a tree of small files an agent must crawl and guess about.
5. **The free wedge feeds the paid world, not a paywall.** Every incumbent's free tier is a funnel to its own subscription. Ours is a funnel to an *experience*: the editor builds the phext habit and the installed base at $0; **Nova Fox ($6)** is where money changes hands, and it teaches — by playing in a mutable, holographic world where your builds persist and are shared — the exact mental model the editor runs on. The game is the tutorial for the substrate; the substrate makes the game legible. No incumbent has a world that teaches its data model.
6. **The node in the house.** Nobody else ships the notes app *and* the always-on home node story: the same Mac mini that holds your phext runs your Homebridge, your Shortcuts→SQ bridges, your local models. The Exocortex is a place, not an account.

### Part 2 summary

Win on **substrate and sovereignty**, concede **polish, sync maturity, and collaboration** for now, and never compete on price because the price is zero. The wedge sequence: free editor → phext habit + agent-organized notes on the user's own machine → Nova Fox $6 on-ramp teaches the mutable/holographic model experientially → the user's agents, licensed through the game, are already the agents that tend their notes. The moat is not a feature; it is that the user's corpus lives at coordinates they own, in a format that outlives every vendor on the list above — including us.

---

*Part 2 sources consulted (2026-11-27): Apple Support — home hub setup (hubs are HomePod/HomePod mini/HomeView/Apple TV only; Matter requires a hub; Thread accessories require a Thread-enabled hub or border router) and the February 10, 2026 retirement of the old Apple Home architecture; Apple Developer — Foundation Models framework (on-device model, guided generation, tool calling; WWDC26 LanguageModel protocol spanning PCC 32K context, Core AI, MLX, and Anthropic/Google partner packages; `fm` CLI; Small Business Program PCC access); Apple Support Shortcuts guide — Get Contents of URL REST actions (GET/POST/PUT/PATCH/DELETE); macOS automation references (launchd scheduling/WatchPaths, AppleScript/JXA, `shortcuts run` CLI); Homebridge (open-source Node bridge, 2.0 Matter bridging, always-on host requirement, child bridges); MLX benchmarks and Ollama's March 2026 switch to MLX on Apple Silicon; M5 Neural Accelerators MLX research; MacPaw ANE inference research (Core AI); Apple Support Continuity requirements (AirPlay to Mac / Handoff / Universal Clipboard on Mac mini 2020+); 2026 note-app comparisons (Apple Notes capture speed and Apple Intelligence features, Obsidian 1.13 local Markdown + Bases + pricing, Notion pricing/AI tiers and silo characteristics, Bear/Craft/Logseq/Roam positioning).*
