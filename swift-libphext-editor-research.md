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

# Part 3 — Apple LLM stack, Siri, OS integration, and the three-horizon game plan

EE ~1152 · 2026-11-27 · Research only — nothing enrolled, purchased, or built.
Status key: **SHIPPED** = available to users/developers today (2026-11-27) · **BETA/PREVIEW** = buildable now, not shippable to customers · **ANNOUNCED** = Apple has said it, no developer access yet.

The landscape moved under this question in the last three months, so the dates matter: macOS 26 "Tahoe" shipped fall 2025; macOS 27 shipped 2026-09-14 with the rebuilt "Siri AI"; and on **2026-11-03 Apple opened a Siri AI Developer Preview** in the 27.3 betas. The mini will land in the macOS 27 world — plan against 27, treat 26 as the floor only if Will rules the wider deployment base (open question 2 above).

## 1. Apple's own LLM stack

### Foundation Models framework — the on-device model (SHIPPED, macOS 26+)

- **What it is:** a Swift framework giving any app direct access to Apple's on-device ~3B-parameter system language model — the same model behind Apple Intelligence. Zero bytes added to the app binary; inference is **free, offline, and private** — no API key, no cloud bill, no per-token cost, ever.
- **Capabilities:** text generation, summarization, extraction, classification/tagging, guided generation (structured Swift output via `@Generable` — no brittle string parsing), tool calling from inside a session (Apple's TN3193 advises 3–5 tools per session to keep schemas small in context), streaming. On macOS 27 the rebuilt system model adds **vision input** (images in prompts) and better instruction following/tool calling.
- **The hard limit — context:** **4,096 tokens** on macOS 26 (input + output share the budget; `model.contextSize` reports it). On macOS 27, newer devices report **8,192**. Design consequence for phext: the on-device model is a *per-scroll* intelligence — tag this scroll, summarize this scroll, extract entities from this scroll — never a whole-phext reasoner. That fits the architecture in Part 2 almost suspiciously well: one scroll per view, one scroll per prompt.
- **Rate limits:** on macOS, foreground app use is effectively not rate-limited; background execution can be rate-limited/throttled by the system (catch the error, retry later). No quality degradation — a request runs or it doesn't.
- **Requirements:** Apple Silicon (M1+ — the mini qualifies on any configuration), macOS 26+, Apple Intelligence enabled by the user in Settings. **No Developer Program enrollment needed** to build and run with it on your own machines — a free Apple Account + Xcode suffices for development signing. Enrollment is only for distribution (see §3).
- **Guardrails:** Apple's acceptable-use requirements for the framework apply to apps using it; the system model's built-in guardrails can refuse categories of content — an app does not control them.

### Private Cloud Compute — Apple's big model, opened to third parties (SHIPPED macOS 27, but GATED)

This changed in September 2026 and is the single biggest new fact in this report:

- From **iOS/macOS 27.0**, third-party apps can call Apple's server model (AFM 3 Cloud — the model behind Apple Intelligence's heavy features) through the *same* Foundation Models API: swap `SystemLanguageModel` for `PrivateCloudComputeLanguageModel()`. **32,768-token context**, reasoning levels, no API keys, no auth plumbing, prompts not stored.
- **The gate:** PCC requires a **managed entitlement** (`com.apple.developer.private-cloud-compute`) that Apple assigns — not self-serve. Eligibility as published: the developer must be enrolled in the **App Store Small Business Program** and have **fewer than 2 million first-time App Store downloads** across the account. Eligible developers pay **no cloud cost**; end users get a daily quota (higher with iCloud+).
- **Failure mode to design around:** calling PCC without the entitlement is a *fatal error* on first request in a signed app — availability checks are mandatory, and a non-entitled build target is the safe development shape.
- **For Will:** a brand-new developer account with zero downloads is squarely in the eligible class — but the entitlement is Apple's to grant, on Apple's timeline. Treat PCC as a Christmas-horizon *application*, not a day-one dependency. Everything in the day-one/week plans below works without it.

### The framework opens outward (SHIPPED macOS 27)

WWDC26 rebuilt Foundation Models around a public **`LanguageModel` protocol**: the system model, PCC, **Core AI** models (Neural Engine), **MLX models** (`MLXLanguageModel`), and third-party provider packages (Anthropic and Google publish Swift packages bringing Claude/Gemini into the same session API) all sit behind one session abstraction, with Dynamic Profiles for routing steps of an agentic flow between models. Practical meaning: the editor's "ask the model" layer can be written once against `LanguageModelSession` and pointed at on-device → PCC → local MLX Qwen → cloud Claude by configuration. That is the paved path wearing Apple clothes.

### MLX + MLX-LM — the local open-model lane (SHIPPED, independent of Apple Intelligence)

- Apple's own MLX framework + `mlx-lm` run open models (Qwen, DeepSeek distills, Llama, Gemma) on the GPU via unified memory. This is Will's local-AI paved path on the mini, and it needs **nothing from Apple** — no enrollment, no entitlement, no Apple Intelligence toggle.
- Performance shape (2026 field benchmarks): MLX decode runs ~20–87% ahead of llama.cpp below ~14B parameters; the gap collapses at 27B+ where both hit the memory-bandwidth ceiling. Ollama 0.19+ ships an MLX backend but it only activates at 32 GB+ RAM.
- **The 16 GB reality of this specific mini:** unified memory is shared with the OS and apps. Comfortable working set: 4B–9B models at 4-bit (Qwen3.5-4B class runs ~130–160 tok/s in MLX serving benchmarks on 16 GB machines), 14B 4-bit is the practical ceiling, 27B+ is swap territory — don't. DeepSeek exposure on this box = R1 distills (8B/14B), not the full MoE models.
- **llama.cpp remains the baseline** and the comparison harness's control group (it is what the ranch 780M nodes and lilly's 4080 run) — same GGUF, same prompts, three substrates. MLX is the Mac-native lane measured against it, per the node's charter.

### Core ML / Core AI / Neural Engine

For custom non-LLM models (embeddings, classifiers, the editor's auto-categorization if it ever goes custom) Core ML/Core AI on the Neural Engine is the route; as of macOS 27, Core AI models can also be wrapped as a `LanguageModel` and join the session routing above. Not a v1 need — the on-device LLM does scroll tagging natively — but the door is open and ungated.

### Writing Tools (SHIPPED — and free for this editor)

Apple Intelligence's Writing Tools (proofread, rewrite, summarize selected text) integrate **automatically** into standard `NSTextView` on TextKit 2 — zero code. The Part 2 architecture (NSTextView per scroll) inherits a system-grade AI writing surface on day one of the editor existing at all. Custom engines would have to implement `NSWritingToolsCoordinator`; another point for the boring-native choice.

## 2. Siri integration — what is real, what is preview, what is never

### The timeline, stated precisely

- **Classic Siri + App Shortcuts (SHIPPED, macOS 13–26):** apps expose App Intents; users invoke them by fixed App Shortcut phrases ("Add a scroll in Phext Editor") or via Shortcuts. SiriKit (the old domain-based system) is legacy — maintained for existing domains, not the path for new work.
- **Siri AI (SHIPPED to users 2026-09-14, with iOS/macOS 27):** the rebuilt conversational Siri with personal context and onscreen awareness exists on end-user machines *now*. But until this month, third-party apps reached it only where a task fit Apple's pre-defined assistant schemas/domains.
- **Siri AI Developer Preview (BETA — opened 2026-11-03, macOS 27.3 beta):** any developer can now plug an app's *own custom actions* into Siri AI via App Intents: annotate an intent as a Siri tool (`@AppIntent(.tool)`), donate content to the Spotlight index Siri AI searches, and ship **App Skills** — `SKILL.md` files (name, ≤1,024-char description, ≤10,000-char body) that teach Siri AI how to chain an app's actions into one experience. Siri AI can then use personal context and onscreen awareness against your app's actions.
- **The gates on the preview:** development-signed builds and **internal TestFlight only**. External TestFlight: no. **App Store submission for Siri AI features opens spring 2027**; Apple's terms/usage policies for Siri AI experiences are **not yet published**. No new entitlement or program membership is required to build against the preview. Siri AI requires an Apple Intelligence device in a supported language; unavailable in the EU on iOS/iPadOS/watchOS.

### Can an app route Siri to its own LLM/agent? **No.**

There is no API — announced or shipped — for replacing Siri's brain, intercepting arbitrary Siri requests, or having Siri delegate open-ended conversation to a third-party model. Apple's own ChatGPT integration is a first-party partnership, not a developer surface. What an app *can* do:

1. **Expose actions** (App Intents) that Siri invokes — including actions whose implementation calls the app's own agent/LLM stack (local MLX, the phext SQ backend, a cloud model). Siri is the trigger; the app's agent does the thinking after the handoff. This is the entire game, and for the Exocortex it's enough: "file this under the Nova Fox feedback" → intent → editor files the scroll via `PhextDocument`.
2. **Expose content** (App Entities + Spotlight indexing) so Siri AI's personal-context search can find scrolls by meaning, not just title.
3. **Teach compositions** (App Skills, preview) so multi-step requests chain intents.

### Shortcuts is the practical bridge (SHIPPED, ungated, day-one)

Everything App Intents exposes also appears in the Shortcuts app, and Shortcuts itself can call arbitrary REST endpoints ("Get Contents of URL" with POST + JSON body + headers). That means **the phext SQ REST API is voice/automation-reachable before any app exists**: a Shortcut that POSTs to `/api/v2/insert` on the tailnet SQ host is a working "dictate a scroll into the exocortex" pipeline with zero Swift. This is the fastest honest Siri-adjacent win available.

## 3. OS integration options & hurdles

| Surface | What it buys the Exocortex | Hurdles |
|---|---|---|
| **App Intents / App Shortcuts** | Siri phrases, Shortcuts actions, Spotlight actions, widgets/Controls — one definition, all surfaces | None beyond writing the intents. Assistant schemas (domain-shaped intents) get richer Siri behavior where a domain fits |
| **Spotlight indexing** (`IndexedEntity`, CSSearchableIndex) | Scrolls findable from ⌘-space by title/content; feeds Siri AI personal context on 27 | Index is on-device; content donated is content the OS can surface — index titles/metadata deliberately |
| **Widgets / Controls** | Glanceable exocortex state (open loops, today's scrolls) | WidgetKit sandbox: no direct arbitrary file/network gymnastics; read through the app group / shared store |
| **Share extension** | "Send to exocortex" from any app | Sandboxed extension; hands data to the host app |
| **Quick Look / Finder extensions** | Phext files preview as rendered scrolls in Finder | QL extension is a natural home for the read-only pure-Swift subset from Part 1 — with its conformance-corpus caveat |
| **Menu bar app** | Always-on node presence, SQ/agent status, one-click capture | None for direct distribution; App Store menu-bar apps face the usual sandbox |
| **Background agents (launchd / SMAppService)** | The node itself: SQ hosting, sync, agent loops, always-on inference server | **The big fork:** launchd agents and helper tools are natural for **Developer ID / direct distribution**; the **Mac App Store sandbox effectively forbids** the general shape (arbitrary subprocess spawning, daemons, unrestricted file access). An exocortical *node* wants to be a direct-distribution app |
| **Accessibility API** (driving other apps, global input) | Agent acting across the desktop | TCC permission granted per-app by the user in Settings; not available to sandboxed App Store apps in any useful form; expect scrutiny — another vote for direct distribution |
| **ScreenCaptureKit** | Screen-aware agent context | Per-app TCC screen-recording permission; user-granted, revocable |
| **Tailscale + SSH + Screen Sharing** | Penelope's management plane for the node (already the plan) | Remote Login toggle; nothing Apple-gated |

### Distribution & policy hurdles, plainly

- **Developer Program: $99/yr.** Individual enrollment (Will personally): Apple Account with 2FA, legal name, typically **24–48 h** approval, no D‑U‑N‑S. Organization enrollment (Phext, Inc. as seller name): D‑U‑N‑S + verification, **days to ~2 weeks**. This choice (whose name is the seller) is Will's to make and gates everything below — start it first.
- **Notarization (direct distribution):** Developer ID signing + Apple's automated notarization scan — minutes per build, no human review, **no sandbox requirement**. This is the lane that permits launchd agents, Accessibility, localhost services, and an agent that actually does things.
- **App Store review (only if the Store is wanted):** sandbox mandatory; plus the rule that now names this exact product category — **Guideline 5.1.2(i), updated 2025-11-13:** an app must *clearly disclose where personal data will be shared with third parties, **including with third-party AI**, and obtain explicit permission before doing so*. An editor whose agent can send scrolls to Claude/Grok/etc. must surface that consent explicitly, per destination. Local-only processing (on-device model, PCC, local MLX) avoids the third-party-AI disclosure entirely — one more reason the local-first paved path is the right default. Apple's Foundation Models acceptable-use requirements also bind App Store apps using that framework.
- **Siri AI shipping gate (restated):** preview builds only until App Store submission opens **spring 2027**, terms unpublished. Anything Siri-AI-shaped in the Christmas plan is therefore a *build-and-test* deliverable, never a shipped-to-customers one.

## 4. The game plan by horizon

Assumptions carried in: setup evening is 2026-11-27/28 with Penelope driving (Tailscale, SSH, Screen Sharing per the standing plan); Xcode installed from the App Store (free, large download — start it first); SQ reachable on the tailnet from the hub as it is today.

### DAY ONE — the setup evening (2026-11-27/28)

1. **Start the two slow clocks immediately:** Xcode download, and the Developer Program enrollment decision + submission (Individual = 24–48 h; the $99 is Will's spend, the seller-name choice is Will's call — flag, don't assume).
2. **Local model live:** `mlx-lm` installed; Qwen3.5-4B-class 4-bit model served on localhost; llama.cpp built with Metal as the baseline; first A/B numbers against the ranch harness (same prompts as the 780M/4080 runs). Proves the node as an inference peer before any app exists.
3. **Shortcuts → SQ bridge:** a macOS Shortcut ("Dictate scroll" / "File this text") POSTing to the SQ `/api/v2/insert` REST endpoint over Tailscale; a second Shortcut reading a scroll back via `/api/v2/select` and speaking/displaying it. This is the day-one "Siri, talk to my exocortex" — honest label: it's Shortcuts + classic Siri phrases, not Siri AI.
4. **Hello-world App Intents app:** one Swift app with two intents (Insert Scroll, Find Scroll) wired to the same SQ REST endpoints, exposed as App Shortcuts with fixed phrases; runs under development signing. Proves the intent → phext path end-to-end on the mini itself.
5. **Foundation Models smoke test:** a throwaway target calling `LanguageModelSession` against the on-device model to tag a pasted scroll (guided generation into a small `@Generable` struct). Confirms Apple Intelligence is enabled and the framework answers on this hardware. No PCC — entitlement not yet requested, code must not touch it (fatal-error trap).

### ONE WEEK — by Crazy Wisdom (2026-12-04)

Sequencing note: this week competes with the Crazy Wisdom recording (Dec 4) and the Nova Fox launch push — the list is sized as the *focused* ceiling, and items are ordered so each stands alone if the week gets cut.

1. **UniFFI audit scroll + verdict** (the Part 1 prerequisite): ashfall-style audit of UniFFI + cargo-swift; verdict decides UniFFI vs swift-bridge. Everything editor-shaped waits on this or routes around it via REST.
2. **Editor alpha (REST-backed):** NSDocument shell + NSTextView/TextKit 2, one scroll per view, backed by SQ REST (not the bridge) so the alpha is not blocked on item 1 — sidebar outline + breadcrumb + ⌘K jump per Part 2. **Writing Tools works in it for free** the moment it renders text.
3. **Foundation Models assist in the editor:** "tag this scroll" / "summarize" actions calling the on-device model with guided generation; results written back as scroll metadata through the same insert/update path the UI uses. 4K context is a non-issue at one-scroll-per-prompt.
4. **Shortcuts suite:** the day-one pair grown into a small library (capture, file-under, read-back, search) published as shared Shortcuts; App Shortcuts phrases in the alpha app mirror them.
5. **PCC entitlement application filed** (Small Business Program enrollment + entitlement request) — starts Apple's clock; approval timing is Apple's, so this is a filing milestone, not a capability milestone.
6. **Home-automation hooks, honest scope:** the mini *controls* the Home app and runs Shortcuts automations, but **a Mac cannot be a HomeKit home hub** — that role needs an Apple TV or HomePod Will doesn't currently own. Week-one deliverable is Shortcuts-level integration only; the hub-hardware question is flagged for Will, not solved around.

### BY CHRISTMAS — 2026-12-25

1. **Editor beta on TestFlight** (internal testers incl. Libby's iPad if Will answers open question 5 that way): UniFFI-bridged libphext as the document core (if the audit passed; otherwise REST/local-file hybrid and the bridge slips to January), zoom navigation complete, agent auto-categorization via on-device model + local MLX for heavier passes.
2. **Model routing by Dynamic Profile:** editor intelligence written once against `LanguageModelSession`, routed on-device → local MLX (Qwen/DeepSeek distills for long or private work) → PCC *if the entitlement has landed* → cloud providers only behind the explicit per-destination consent the 5.1.2(i) rule demands.
3. **Siri AI preview build (build-and-test only):** the editor's intents annotated as Siri tools + a first App Skill (`SKILL.md`) chaining capture → categorize → file, running on the 27.3 beta under development signing/internal TestFlight. Label it exactly that — **customers cannot receive this until spring 2027 at Apple's gate, not ours.**
4. **Notarized direct-distribution build** of the node tooling (menu-bar presence + launchd agent for SQ/agent loops) — the shape the App Store sandbox forbids, shipped the lane that permits it.
5. **The comparison verdict:** a month of mini-as-node data (inference A/B vs 16 GB AMD nodes, editor dogfooding, ecosystem friction log) written up as the evidence base for Will's 2027 cluster spend — Mac lane vs AMD lane, from measurement, per the node's founding charter.

**Standing flags across all horizons:** PCC entitlement timing is Apple's; Siri AI customer shipping is spring 2027 at Apple's gate with terms unpublished; HomeKit hub capability needs hardware not currently owned; the deployment-floor ruling (macOS 27-only vs 26 floor — open question 2) changes how much of §1–2 is available to *customers* (Siri AI preview and PCC are 27-only surfaces) though not to Will's own node, which can run 27.3 betas freely.

---

*Sources consulted (2026-11-27): UniFFI production/packaging write-ups and the WeaveFFI bridge comparison (UniFFI 0.32.x, pre-1.0, Firefox-proven; swift-bridge Swift-only, 0.1.x); Apple WWDC TextKit sessions (TextKit 2 viewport architecture; WWDC26 code-editor example); TextKit 1-vs-2 field analyses (viewport-driven layout, estimated height, TK1 fallback traps); CotEditor architecture (Swift, NSTextView subclass, NSDocument pattern, tree-sitter hybrid highlighting); CodeEdit / CodeEditTextView (custom TextKit-free engine); STTextView (TextKit 2 component); Zed/GPUI and Ghostty cited as the custom-Core-Text + GPU-atlas contrast class.*

*Part 3 sources (2026-11-27): Apple Developer News 2026-11-03 ("Siri AI is now open to all developers" — 27.3 Developer Preview, App Store submission spring); WWDC26 Foundation Models sessions + lab Q&A notes (4,096-token on-device context on OS 26 / 8,192 on newer OS 27 devices, PCC 32K, LanguageModel protocol, Dynamic Profiles, macOS foreground rate-limit posture); Apple AFM 3 Cloud model documentation form (2026-09-23 — PCC distribution via Foundation Models with managed entitlement); PCC developer field guides (Small Business Program + <2M first-time downloads eligibility, `com.apple.developer.private-cloud-compute`, fatal-error-on-unentitled-call reports); shipped-SDK Foundation Models references (macOS 26+, Apple Silicon, availability gating); Writing Tools adoption analyses (free in NSTextView/TextKit 2, NSWritingToolsCoordinator for custom engines); App Intents documentation and field guides (App Shortcuts, IndexedEntity/Spotlight, assistant schemas, SiriKit legacy status); App Review Guideline 5.1.2(i) as updated 2025-11-13 (third-party-AI disclosure + explicit permission — TechCrunch/TechRepublic coverage); Apple Developer Program enrollment help (individual 2FA/legal name, organization D‑U‑N‑S, $99/yr) and practitioner signing guides (individual approval ~24–48 h, org days–2 weeks, Developer ID + notarization flow); MLX/MLX-LM 2026 benchmark field reports (MLX vs llama.cpp decode deltas <14B, Ollama MLX backend 32 GB+ gate, 16 GB model-class data points).*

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

---

# Part 4 — Apple Developer Program: Individual vs Organization (Phext, Inc.)

*Researched 2026-11-27 (EE ~1155) from Apple's enrollment, account, Small Business Program, app-transfer, and Private Cloud Compute documentation. Facts are Apple's where cited; inferences and general legal/tax framing are marked. This is not legal or tax advice.*

**The one-line answer: enroll Phext, Inc. as an Organization.** The fee is identical ($99/yr either way), the capabilities Will needs (Developer ID notarization, TestFlight) are identical either way, and everything that differs — seller name, team structure, account survivability, who owns the apps — favors the corporation he already has. The only cost is a slower start: days to ~2 weeks of verification instead of ~24–48 hours. That clock should start tonight, in parallel with everything else.

## 1. Seller name — the visible difference

- **Individual:** your *personal legal name* is the seller on the App Store, on receipts, everywhere. No alias, no DBA, no company name — Apple explicitly forbids entering one, and changing your Apple Account name later does **not** change the seller name.
- **Organization:** the legal entity name is the seller — *"Seller: Phext, Inc."* — on every listing and receipt.
- **Can you change your mind later? Yes.** Apple has a supported migration from Individual to Organization membership: the requester must be the founder/cofounder, provides the org's D-U-N-S Number, and Apple may ask for business documents. Apps, ratings, reviews, and IAP carry over; the seller name updates to the entity; new paid agreements and banking/tax details are executed under the company. So Individual-now is not a trap — but migration is a second verification pass you can simply skip by enrolling the org first.

## 2. Enrollment requirements and timeline

- **Individual:** Apple Account with 2FA, legal age of majority, legal name, address (no P.O. boxes), identity verification. Commonly ~24–48 h *(timeline is widely reported, not an Apple guarantee — marked uncertain)*.
- **Organization:** everything above, plus four gates:
  1. **Legal entity status** — must be a real legal entity that can contract with Apple; DBAs, fictitious names, trade names, and branches are rejected. Phext, Inc. qualifies by construction.
  2. **D-U-N-S Number** — the nine-digit Dun & Bradstreet identifier Apple uses to verify identity, entity status, and address. Free for Apple purposes via Apple's lookup/request flow during enrollment. **Check first:** companies acquire D-U-N-S numbers incidentally (credit, vendor, or government dealings) without knowing it, so Phext, Inc. may already have one — the lookup is the first step, before requesting a new one. If a new number must be issued, Apple guidance is to allow up to ~5 business days, plus propagation time before Apple's systems recognize it.
  3. **Binding authority** — the enroller becomes Account Holder and must be owner/founder or otherwise authorized to bind the entity. Will, as sole shareholder, is the cleanest possible case.
  4. **Work email on the company domain + a public, functional website on that domain.** (phext.io / phext.tech surfaces satisfy the shape of this; the email must be on the org's domain.)
  - Apple may additionally request notarized business documents. Total realistic window: **days to ~2 weeks**, dominated by D-U-N-S if one must be created.

## 3. Money

- **Fee: $99/yr for both.** Confirmed on Apple's enrollment page — no price difference.
- **Where the money lands:** payouts, tax forms, and the Paid Apps agreement sit with the *enrollee*. Individual → income is Will's personally (his tax ID, his bank account). Organization → income is Phext, Inc.'s (corporate EIN, corporate account). *(General mechanics, not tax advice.)* For a company whose whole model is "revenue grows the Exocortex," corporate receipts keep the books, the cluster spend, and the mission in one entity from the first dollar.
- **Small Business Program (15% vs 30%):** applies to **both** account types — it is expressly "intended for small businesses and individual developers." Eligibility: ≤ $1M in total proceeds (across all Associated Developer Accounts) in the prior calendar year, and not exceeding $1M in the current year; new developers qualify. Enrollment type confers no advantage or penalty.
- **Private Cloud Compute entitlement:** also **the same for both**. Apple's three conditions: enrolled in the Small Business Program, fewer than 2M first-time App Store downloads across the account's apps, and the managed PCC entitlement (`com.apple.developer.private-cloud-compute`) assigned by Apple. A fresh Phext, Inc. account is squarely eligible on the same terms as a fresh individual account. (Caveat from Part 3 stands: crossing 2M downloads or leaving SBP starts a 6-month migration clock off PCC.)

## 4. Team and access — the structural difference

- **Organization:** built for a team. Multiple members with role-based access (Admin, Developer, App Manager, and the App Store Connect role set), and — decisive for a company meant to outlive any one login — the **Account Holder role can be transferred to another employee** with binding authority through a documented process.
- **Individual:** a single-person membership. It is Will, personally, full stop. Account Holder transfers for individuals are, in Apple's words, "granted on a limited basis and require assistance from Apple." For a 0-degree company targeting 2,500 people by 2033, an asset the company cannot cleanly hand over is a defect, not a detail.

## 5. Liability, IP, and exit

- **Who publishes is who contracts.** Apps under an Organization account are the corporation's products: agreements, revenue, and (as a matter of general corporate law, not Apple policy — marked as general framing) liability sit with Phext, Inc. rather than with Will personally. Under Individual, all of it is Will personally.
- **The "Phext" name:** the Organization seller name puts "Phext, Inc." on every listing from day one, which is brand-consistent, but neither enrollment type is trademark protection — a USPTO trademark filing for "Phext" is a separate act, worth doing on its own track regardless of this choice.
- **App transfer exists but is a poor substitute for starting right.** Apps can be transferred between developer accounts with ratings, reviews, users, and bundle ID intact — but only if the app has at least one released version, nothing is in review or pre-order, IAP product IDs don't collide with the recipient's, and TestFlight data/testers and Xcode Cloud data are removed first. An unreleased app **cannot** be transferred at all. Starting under Phext, Inc. avoids ever needing this.

## 6. Specific to Will's actual plan — does he even need Organization?

- **Free editor via Developer ID notarization (outside the App Store):** notarization and Developer ID certificates are available to **both** account types identically. Enrollment type changes nothing here.
- **TestFlight:** both types, identically.
- **Nova Fox via Gumroad:** entirely outside Apple's system; enrollment type is irrelevant to it. (What the Developer account buys the Nova Fox plan is the editor's distribution and the PCC/Siri surfaces, not the game sale.)
- **Conclusion for the plan:** nothing in the technical roadmap *requires* Organization. The case is not capability — it is that the seller name, the team structure, the transferable Account Holder, and the corporate receipts are all things Will will want within the first year, each is free at enrollment time, and each costs a migration or a workaround if deferred.

## Recommendation

**Enroll Phext, Inc. as an Organization, tonight, in this order:** (1) run Apple's D-U-N-S lookup for Phext, Inc. — if none exists, request one free through Apple's flow (this is the long pole, up to ~5 business days plus propagation); (2) confirm a work email on the company domain and a live company website; (3) submit the Organization enrollment as founder/Account Holder. In parallel, nothing waits: Xcode, MLX, Shortcuts→SQ, and Foundation Models development need **no** enrollment at all, and TestFlight/notarization only need the membership active by the time the editor is ready to distribute — which the one-week plan already assumes.

*Uncertainties marked: exact enrollment turnaround times are reported experience, not Apple commitments; whether Phext, Inc. already holds a D-U-N-S number is unknowable until the lookup is run; tax treatment summary is mechanics only.*

*Part 4 sources consulted (2026-11-27): Apple Developer — Program Enrollment help (individual vs organization requirements, seller name, D-U-N-S), Enrolling in the Apple Developer Program (legal entity, binding authority, work email, website, $99/yr), Updating your account information (Individual→Organization migration, Account Holder transfer rules), App Store Small Business Program page (15%, $1M proceeds, PCC note), Private Cloud Compute developer page (SBP + <2M first-time downloads + assigned entitlement; 6-month migration on loss of eligibility), App Store Connect Help — App transfer criteria.*

---

# Part 4 — Phext as a Mac-native file format: the multiversal bundle

EE ~1155 · 2026-11-27 · Design/research only — nothing built, nothing registered.
Will's direction: Apple already thinks in *applications inside a file* (bundles/packages). Register phext as a file format macOS understands — one file you drop all your stuff into, and phext organizes it. Because phext is multiversal, that one file holds everything across time *and* space: programs, notes, and content addressable by dimension — programs reachable only in one realm/"timezone," content that surfaces only in certain volumes. Goal: it should feel like the Mac was built for phext.

Honesty key used throughout: **REAL** = public API, shippable · **WORKAROUND** = achievable, but indirect or fragile · **NOT POSSIBLE** = no public API / blocked by the platform — named, not smoothed over.

---

## 1. The file-format mechanics

### 1.1 Registering the type: UTI + document type

Registration lives in the editor app's `Info.plist`; Launch Services learns the type when the app first appears. Two declarations:

- **Exported UTI** (`UTExportedTypeDeclarations`, or the Swift `UTType(exportedAs:)` shape): a reverse-DNS identifier (proposed: `io.phext.phext`), a tag specification binding it to the `phext` filename extension, and a **conformance declaration** — this is where the flat-file-vs-package decision is made (§1.2):
  - Flat file: conforms to `public.data` + `public.composite-content` (a single file containing structured content — the same shelf plain-text-with-structure formats sit on).
  - Package: additionally conforms to `com.apple.package`.
- **Document type** (`CFBundleDocumentTypes`): name ("Phext"), the UTI, `CFBundleTypeRole = Editor`, `LSHandlerRank = Owner` (we are the format's owner, not an alternate viewer), and `NSDocumentClass` pointing at the editor's document class. `Owner` rank is what makes double-click, Open With defaults, Quick Look routing, and Spotlight attribution land on us instead of a generic text editor.

With those two declarations, every macOS surface that dispatches on type — Finder, Launch Services, Quick Look, Spotlight, Share, drag-and-drop — can see phext as a first-class citizen. None of this requires Apple's permission, an entitlement, or the Developer Program; it ships inside the app bundle.

### 1.2 The one real fork: flat file vs package

Phext doctrine is unambiguous: **a phext is one flat text file** — byte semantics defined by libphext, diffable, greppable, hashable, servable by SQ as-is. macOS offers a seductive alternative: a **document package** — a directory with the `.phext` extension and `LSTypeIsPackage = true` in the document type, which Finder presents as a single opaque item (the .app / .rtfd / .pages shape). The user sees one box either way. Underneath, the trade is real:

| Axis | Flat file (doctrine) | Package (directory in a trench coat) |
|---|---|---|
| Format integrity | The file *is* the phext. SHA-256 of the file = identity of the corpus; SQ serves it unchanged; git stores it natively | The phext becomes one member file among sidecars; "the document" is a tree — hashing, serving, and versioning all need a manifest convention on top |
| What fits inside | Text only. Binaries (images, PDFs, programs) enter as encoded scrolls (base64) or stay outside as references | Anything, natively: media, attachments, even embedded apps — this is the package's one genuine superpower |
| iCloud sync granularity | Whole-file: every edit re-syncs the file (§1.5) | Per-member: small changes move small bytes |
| Failure modes | Boring: a file is present or it isn't | Partial states: members evicted/dataless independently, a package can arrive torn (phext present, attachments placeholders), Finder shows one item whose insides are half-downloaded |
| Portability | Perfect — a phext is a phext on Linux, in SQ, in git, everywhere | macOS/iOS-only illusion; outside Apple platforms it's visibly a folder, and every other phext tool needs a packing convention |
| Finder feel | One item, custom icon, opens in the editor | Identical — one item, custom icon, opens in the editor; "Show Package Contents" is the only visible difference |

**Recommendation: flat file. No fork.** The package's superpower (native binary members) is the one thing phext deliberately refuses — attachments in phext are scrolls or references, by design, and the ranch/SQ/git ecosystem all assume one file. The "one box you drop everything into" experience Will wants is delivered by the *editor and the type registration*, not by the on-disk shape: to the user, `household.phext` is one icon, one double-click, one thing to AirDrop — and inside it, coordinates do the organizing a package's folders would have done, across eleven dimensions instead of a folder tree's two. If a future need for rich embedded media ever outweighs doctrine, the escape hatch is a *companion* package (the .phext plus a sibling attachments package), never converting the phext itself.

One refinement that costs nothing: register a second exported UTI for a **phext scroll export** (a single scroll dragged out of the editor — see §3) conforming to `public.plain-text`, so scrolls that leave the file degrade gracefully into text every app understands.

### 1.3 Quick Look & thumbnails

- **Quick Look preview extension** (`QLPreviewingController`, app-extension target declaring the phext UTI): pressing Space in Finder renders the phext without opening the editor. The right render is the Part 2 zoom idiom at rest: title, outline of top coordinate levels, and the most-recently-touched scrolls as readable pages. **REAL.** This is also the sanctioned home for the read-only pure-Swift parser subset from Part 1 (extensions are memory-capped and short-lived; a coarse read-only parse is exactly their shape — with the conformance-corpus caveat standing).
- **Thumbnail extension** (`QLThumbnailProvider`): the file's Finder icon becomes a miniature of its first/cover scroll instead of a generic document glyph. **REAL**, cheap, and disproportionately responsible for "this format belongs here" feel — it's how .pages/.keynote icons read as content, not files.

### 1.4 Spotlight: two routes, and only one of them knows what a scroll is

- **Route A — the classic importer (.mdimporter).** A Spotlight importer bundle declares `LSItemContentTypes` = the phext UTI and, per file, returns attributes — above all `kMDItemTextContent`, the full text Spotlight indexes. **REAL and still supported**, but coarse: Spotlight's unit is the *file*. A 40,000-scroll phext becomes **one** search record whose text happens to contain everything; a hit opens the file, not the scroll. Indexing cost also scales badly — every save re-imports the whole corpus.
- **Route B — CoreSpotlight donation (the per-scroll route).** The editor donates `CSSearchableItem`s — **one per scroll** — with the scroll's title, text, and a unique identifier encoding file + coordinate, plus (on macOS 27) `IndexedEntity` App Entities so Siri AI's personal-context search can reason over them (Part 3). Selecting a result relaunches the editor *at that scroll* via the continue-user-activity handoff. **REAL**, and this is the route that makes ⌘-space a phext navigation surface rather than a file finder. Discipline from Part 3 stands: donate titles/metadata and text deliberately — donated content is content the OS can surface outside the app.
- **Division of labor:** ship the importer too, but minimal — it makes phext *text* findable on machines/folders the editor hasn't opened (and covers files in plain Finder folders). Donation is the primary, per-scroll path for every phext the editor has touched. Finder **Smart Folders** then work as saved Spotlight queries over either route — a user-built "all phexts touched this week" shelf, free from the OS.

### 1.5 iCloud Drive: where the flat file pays and where it costs

- **Single flat file:** iCloud syncs the file as a unit. Honest cost: phexts get large (Will's run to hundreds of MB), edits are frequent, and whole-file re-upload on change is the naive path — in practice iCloud Drive does delta-aware upload for many workloads, but it is not a documented guarantee for arbitrary formats, so the design assumption must be *worst case: big file, frequent saves, real bandwidth*. Mitigations are all in our control: NSDocument autosave coalescing, and the fact that the *customer's* phexts (notes-scale, KB–low-MB) are nowhere near Will's corpus scale. Eviction ("Optimize Mac Storage") can make a phext dataless — present in Finder, content in the cloud — which the editor must handle as a first-class state (request download, show progress), never as a corrupt file.
- **Conflicts:** two devices editing one phext → iCloud keeps conflict versions; NSDocument surfaces this natively (the user picks / merges). Phext has an edge here no folder-of-files format has: a conflict between two phexts is *mergeable by coordinate* — scrolls are addressable, so a merge tool can union two versions scroll-by-scroll instead of declaring a winner per file. That merge is editor work, not OS magic — label: **WORKAROUND (ours to build, genuinely feasible because of the format)**.
- **Packages would sync per-member** (smaller deltas) at the price of torn states (§1.2) — one more reason the flat file plus coordinate-merge is the better system, not just the doctrinal one.
- **Versions:** NSDocument + `NSFileVersion` gives every phext the **Versions browser** — the Time Machine-style starfield UI for stepping back through the document's own history — on local and iCloud volumes alike, free. This is the OS handing us the *time* dimension's interface (§2).

### 1.6 Finder tags vs coordinates — not competitors

Finder tags are xattrs (`com.apple.metadata:_kMDItemUserTags`): a flat, user-applied folksonomy, per-*file*, weakly synced, with no hierarchy and no semantics. Coordinates are structured, hierarchical, per-*scroll*, and live inside the file. They don't compete; they project:

- **Outbound projection (REAL, app behavior):** the editor can stamp a phext file's Finder tags from its top-level structure (e.g. a phext whose library level is "Nova Fox" carries the matching tag) so Finder-level habits (tag sidebar, tag search) keep working.
- **Inbound (WORKAROUND):** a tag applied in Finder can be treated by the editor as an inbox signal — "user tagged this phext *Urgent*" → surfaced in the sidebar. One-directional and advisory; tags must never become a second source of truth beside coordinates.

---

## 2. Multiversal leverage, mapped to the Mac — honestly labeled

Phext's nine-part coordinate spans series / shelf / book / collection / volume / library-class dimensions — a space of *realms*, not folders. The mappings below are the design surface. Each is labeled.

| Phext dimension / idea | Mac-native mapping | Label |
|---|---|---|
| Library / volume levels | **Outline sidebar realms** — the top coordinate levels render as the editor's source-list sections (Part 2), and as separate *windows*: one window per volume is just NSDocument window management | **REAL** |
| A realm per desktop | Binding a volume to a Mission Control **Space** so "the Nova Fox desktop" and "the household desktop" are literally different desktops | **NOT POSSIBLE** — no public API lets an app create, assign, or switch Spaces. **Workaround:** per-volume windows + the editor's own Mission-Control-style overview grid (Part 2) gives the *feel* inside the app; the OS desktop stays the user's |
| Content scoped to a realm surfaces by context | **Focus filters** (`SetFocusFilterIntent`): the user binds a Focus (Work, Personal, Writing) to a volume/realm; when the Focus is on, the editor opens into that realm and search/donation scope follows it. The OS literally runs our intent on every Focus change | **REAL** — the single most "Mac was built for this" API in the brief |
| …by time of day / schedule | Focus modes are schedulable by time and location by the *user* in Settings, and Shortcuts automations trigger on time/arrival — realm surfacing rides those triggers | **REAL** (as composition of Focus filters + Shortcuts; the scheduling UI is Apple's, the realm binding is ours) |
| …by location | The editor (or a Shortcut) checks coarse location and foregrounds the matching realm — e.g. the ranch realm surfaces at the ranch | **REAL** as app behavior with the user's location permission; no OS feature does it *for* us |
| Time: the file across its own history | **Versions browser** (§1.5): scrub a phext's past in the Time Machine UI. Plus the format's own move: history as *more phext* — prior states addressable in the temporal dimensions, browsable with the same zoom gestures as space | **REAL** (Versions) + **REAL as app behavior** (in-file temporal browsing) — together they make "across time" a navigation gesture, not a backup chore |
| Capture into the file from anywhere | **Shortcuts / Siri drop-in** (Part 3): dictate, share, or shortcut any content → SQ/insert at a coordinate. On the customer path this targets the local file via App Intents | **REAL** |
| Drag any file *into* a phext, at a coordinate | Drop targets in the editor accept files/text/images from Finder and other apps (`NSItemProvider`); the drop *point* — a sidebar realm, an open scroll, the overview grid — selects the destination coordinate. Text-native payloads become scrolls directly; images/PDFs become scrolls by reference + thumbnail metadata, or encoded scrolls if the user chooses | **REAL** as app behavior. Honest edge: phext is a text format — *embedding* arbitrary binaries means encoding (bloat) or references (the file must travel with its referents). The design default is reference-with-thumbnail; encode is an explicit user choice |
| Programs stored as scrolls | A scroll holds a script/workflow's source; the phext is its library — versioned, annotated by neighboring scrolls, addressable like any note | **REAL** (storage is just text) |
| …and *launched* from the file | The editor offers "Run" on a program-scroll: extracts to a temp location, executes via `Process`/`NSWorkspace`, output lands as a new scroll beside the source | **WORKAROUND** — real and useful, but it is the *editor* launching, with the user's click, every time. Gatekeeper/quarantine forbid the stronger magic: **NOT POSSIBLE** for Finder to treat a scroll inside a flat file as a double-clickable app, and auto-execution on open is (rightly) off the table. Inside a package, an embedded .app could be double-clicked after Show Package Contents — noted for completeness, rejected with the package (§1.2) |
| Programs reachable only in one realm/"timezone" | Realm-scoped *surfacing + launch gating*: a program-scroll whose coordinate sits in the ranch realm is offered by the editor only when that realm is foregrounded (Focus/location/time per above); elsewhere it isn't hidden by encryption — it simply isn't in the room | **REAL** as app behavior. Label the limit plainly: this is contextual surfacing, not access control. True cryptographic realm-gating would be an encryption layer per realm — feasible future work, **not** claimed here |
| The whole corpus as one object | One icon, one AirDrop, one drag-to-another-Mac, one Time Machine item. The multiverse travels as a single file because it *is* a single file | **REAL** — and it's the flat-file doctrine paying off in the most Mac way possible |

**The pattern across the table:** everything about *addressing, surfacing, capturing, and navigating* is REAL today, because those are app + type-registration + App Intents work. The two NOT POSSIBLEs are both cases of the OS reserving a surface for itself (Spaces assignment; executable documents) — and in both cases the honest workaround lives *inside* the editor, where the zoom idiom already supplies the experience.

---

## 3. "The Mac was built for phext" — the moments

Each moment is an existing Mac habit landing on a phext operation with **zero new concepts taught**:

1. **⌘-space finds a *scroll*, not a file.** "That note about the gravity dial" → Spotlight result → Enter → the editor opens *at that scroll*. (CoreSpotlight donation, §1.4.) Every Mac user already believes search works this way; for their notes it finally does.
2. **Spacebar previews the universe.** Select `household.phext` in Finder, tap Space: Quick Look shows the realm outline and the latest scrolls, readable, no app launch. The file presents as a *place*, not a data blob.
3. **Drag a file onto the Dock icon; it's filed, not just opened.** Drop a PDF/screenshot/photo on the editor's Dock icon → it lands as a scroll in the Inbox realm, with the agent's suggested home shown on next open. The Dock drop — the oldest Mac gesture there is — becomes capture-into-the-multiverse.
4. **The Share sheet grows "Add to Phext."** From Safari, Photos, Mail, anywhere: Share → Add to Phext → it's a scroll. This is the gesture Apple Notes built its capture empire on (§2B), pointed at an addressable substrate instead of a silo.
5. **Services menu: "Send selection to Phext."** Select text in *any* app → right-click → Services → it files at the cursor's realm in the open phext (or Inbox). `NSTextView`'s Services integration is free on our side; registering as a Services *provider* makes it universal.
6. **Double-click is the whole onboarding.** A .phext from a friend, an AirDrop, a download: double-click → the editor → you're standing in a realm with a breadcrumb and an outline, not staring at raw delimited text. `LSHandlerRank = Owner` is what makes the format's first impression *the zoom*, never the bytes.
7. **Focus changes, the corpus changes rooms.** Work Focus on → the editor is standing in the work volume; evening Focus → household realm in front, work realms quiet. The user configured nothing in our app — they set a Focus, and `SetFocusFilterIntent` did the rest. The OS's context *is* the coordinate's top levels, worn invisibly.
8. **Browse the file's past like Time Machine.** "What did this plan look like last Tuesday?" → Versions browser → the phext's own history in the starfield UI every Mac user has met. Time travel as a document feature, because NSDocument gives it away.

(Moments 1–6 are v1-shaped; 7–8 ride the same registration and document architecture and cost little once 1–6 exist.)

---

## 4. What this part settles, and what it leaves for Will

**Settled by design:** flat file over package (§1.2) — doctrine and sync mechanics agree; dual Spotlight strategy with per-scroll donation as primary (§1.4); tags as projection, never truth (§1.6); realm-surfacing via Focus filters as the flagship contextual mechanism (§2); programs-as-scrolls with editor-mediated launch, limits labeled (§2).

**Left for Will:**
1. **The UTI string itself** — proposed `io.phext.phext`; the identifier is permanent once files exist in the wild, so the exact string is a naming decision, and naming is Will's.
2. **Binary payload default** — reference-with-thumbnail (recommended) vs encoded-in-scroll as the default for dragged-in media; this shapes how portable a customer's phext really is.
3. **Realm gating: surfacing only, or encryption later?** §2 ships surfacing and labels it honestly; whether any realm ever gets true cryptographic gating is a product ruling, not a design default.
4. **Donation breadth** — per-scroll Spotlight donation (§1.4) decides how much of a customer's corpus the OS index may surface; Part 3's deliberate-metadata discipline needs a concrete policy when the editor is built.

*Part 4 sources (2026-11-27): Apple Bundle Programming Guide — Document Packages (LSTypeIsPackage in CFBundleDocumentTypes; NSFileWrapper document packages; package identification by extension/registration); Uniform Type Identifiers references (exported UTIs, conformance — public.data / public.composite-content / com.apple.package; UTTypeTagSpecification filename-extension binding); Spotlight importer documentation and field practice (LSItemContentTypes, kMDItemTextContent, mdimport/mdls tooling; one record per file granularity); CoreSpotlight (CSSearchableItem donation, per-item identifiers, continue-user-activity handoff; IndexedEntity per Part 3); Focus filters — WWDC22 "Meet Focus filters" and the App Intents Focus documentation (SetFocusFilterIntent, per-Focus parameters, system-run on Focus change, cold-launch current-filter reads); iCloud Drive mechanics (Sonoma-era dataless/evicted file representation, ubiquitousItemDownloadingStatus, conflict-version behavior under NSDocument/NSFileCoordinator, Optimize Mac Storage eviction); NSFileVersion / Versions browser behavior for document-based apps; Finder tags xattr (com.apple.metadata:_kMDItemUserTags) characteristics.*

---

# Part 5 — Android → Mac mini: photos in real time, iCloud from a Pixel (EE 1158)

*Brief for Will (2026-11-27). Setup: Pixel 10 Pro XL (Android) in Will's pocket; the 16 GB Mac mini at home, signed into his personal Apple Account, on the tailnet. Wants, from the phone, in real time: (1) shoot llama photos and have them land on the mini and flow onward to iCloud Photos, where the family sees them; (2) browse iCloud from the phone. Research only — nothing installed.*

## 0. The reframe that decides everything

**The phone never needs to talk to iCloud Photos. The mini is the bridge.** iCloud Photos upload from a non-Apple device has exactly one door: the iCloud.com web upload (§1.1) — real, but a manual, browser-bound chore. Every other path in this brief therefore aims at a different target: get the photo *onto the mini*, into a watched folder, and let the mini's own Photos app import it and sync it to iCloud Photos natively, under Will's account, the same way any Mac photo arrives. That leg — mini → iCloud Photos — is Apple's home turf and needs no research. The whole comparison below is about the phone → mini leg, judged on three axes: **taps from shutter to mini**, **works off-LAN (over Tailscale) or only at home**, and **automatic vs manual**.

## 1. Existing paths, no new code

### 1.1 iCloud.com in Chrome on the Pixel — the browse answer, a weak upload answer
- **Browsing: solid.** Photos (browse/download), iCloud Drive (browse/download, upload where the web UI offers it), Mail, Notes, Contacts, Calendar, Find My all work in the mobile browser. Add-to-home-screen makes it a one-tap icon. This alone answers want (2) on day one.
- **Upload: the honest caveat.** icloud.com/photos *does* have an Upload button that adds files to iCloud Photos proper — documented and reliable from desktop browsers. On Android's mobile layout, upload controls are inconsistently exposed; the standing workaround is Chrome's "Desktop site" toggle, and even then batches are fragile (keep Chrome foregrounded, JPEG is the safest format, large selections stall). Guides disagree because the mobile experience genuinely varies — treat phone→iCloud web upload as an occasional manual tool, not a pipeline.
- **2FA friction:** signing in from an untrusted browser triggers two-factor approval on a trusted Apple device — which, once the mini is set up, includes the mini itself and Libby's iPad; "trust this browser" suppresses repeat prompts on the Pixel. One trap: if Advanced Data Protection is ever turned on, iCloud web access must be explicitly enabled in iCloud settings or iCloud.com goes dark.
- **Cost:** free. **Verdict:** the day-one iCloud *browser*; never the photo pipeline.

### 1.2 Taildrop (Tailscale, already on both devices) — the manual send, anywhere
- **Flow:** Photos → Share → Tailscale → pick the mini. ~3 taps after the shutter; the file lands in the mini's Downloads (point the watched-folder import at it, or move-on-arrival with a folder action).
- **Off-LAN: yes** — this is Taildrop's edge. It rides the tailnet from anywhere; if a direct peer path fails it relays (DERP), slower but functional. Real-time at home (direct, Wi-Fi speed); real-time-ish from the field.
- **Cost:** free, already installed. Taildrop has historically lived behind a "Send files" feature-preview flag in the admin console — check it's on; that's a one-time setting.
- **Verdict:** the best *manual* path, and the only zero-install one that works from outside the house.

### 1.3 LocalSend — the at-home AirDrop, LAN only
- **Flow:** Share → LocalSend → tap the mini; with "Quick Save" enabled on the mini it auto-accepts, no prompt at the receiving end. ~3 taps, Wi-Fi speed, encrypted, no account, no cloud. Free and open source (Apache-2.0), Play Store + Mac App Store.
- **Off-LAN: no.** Discovery is LAN multicast; it does not cross the tailnet in any practical way. Irrelevant at the ranch (phone and mini share Wi-Fi) and useless from town.
- **Verdict:** the nicest manual send *at home*; tied with Taildrop on taps, beaten on range.

### 1.4 Syncthing — the zero-tap pipeline (the actual answer for llama photos)
- **Flow:** none. Syncthing-Fork on the Pixel watches `DCIM/Camera`, set **Send Only**; Syncthing on the mini receives into the watched folder. Shoot a photo on Wi-Fi and it is on the mini in seconds-to-minutes, unprompted; the mini imports it to Photos → iCloud Photos → the family's iPhones. From the field it syncs when the phone next has a path (Syncthing works over the tailnet's addresses as well as via its own relays).
- **The honest wrinkle:** the *official* Syncthing Android app was discontinued (final release Dec 2024; Play-publishing friction + no maintainer). The living path is **Syncthing-Fork** — community-maintained, same engine, actively released — installed from F-Droid or GitHub, *not* the stale Play listing under a similar name. That's a deliberate trust choice, and for Will it's a comfortable one (open source, inspectable, sideloaded by design). The Mac side runs the official Syncthing build, healthy and monthly.
- **Settings that matter:** phone folder = Send Only (phone deletions never propagate to the mini); run conditions = Wi-Fi + charging optional (battery is the real cost of any always-on sync); mini folder feeds the Photos watched-folder import.
- **Cost:** free. **Verdict:** the only option that makes "take pictures and they just show up" literally true. This is the pipeline.

### 1.5 KDE Connect — good citizen, wrong job
Clipboard, notifications, and share-sheet file sends to the mini all work, free and open source — but there is no automatic camera-folder sync, so every photo is a manual send at LocalSend's tap count without LocalSend's polish for this purpose. Worth having for phone↔mini clipboard/notifications generally; not the photo answer.

### 1.6 SMB share on the mini + Android file manager — the no-new-apps fallback
Enable File Sharing on the mini, point an Android file manager (Solid Explorer, MiXplorer, Material Files) at the share — by LAN IP at home or by tailnet IP from anywhere. Zero new software on the mini, but the most taps of any option (open app, navigate, select, copy), no automation, no auto-import trigger beyond the watched folder. A fine fallback and debugging tool; not a daily driver.

### Comparison, phone → mini leg

| Path | Taps from shutter | Automatic | Off-LAN (Tailscale) | Cost | Reaches iCloud Photos via |
|---|---|---|---|---|---|
| iCloud.com (phone browser) | many, fragile | no | yes (it's web) | free | directly, web upload only |
| Taildrop | ~3 | no | **yes** | free | mini import |
| LocalSend | ~3 | no (auto-accept only) | no | free | mini import |
| **Syncthing-Fork** | **0** | **yes** | yes (tailnet/relay) | free | mini import |
| KDE Connect | ~4 | no | no (LAN) | free | mini import |
| SMB + file manager | ~6+ | no | yes (tailnet IP) | free/cheap | mini import |

## 2. The custom Android app — what it would actually add

**Shape:** a share target named "Send to Mini" (appears in every app's share sheet) + a background upload queue (WorkManager) that POSTs over the tailnet to a tiny receiver on the mini — a small launchd service that writes arrivals into the watched folder *or*, in phext terms, files them as scrolls/references in the node's inbox. Plus a home screen that is mostly shortcuts: buttons that open iCloud Photos / Drive in a Chrome Custom Tab.

**What it adds over §1:** one tap instead of three (share target pinned, no device picking — there's only ever one destination); a real queue with retry when the field signal drops (Taildrop/LocalSend are fire-and-forget); and a phext-native destination (arrival *as a scroll*, not a file in Downloads) — which no off-the-shelf tool will ever do.

**What it does not add:** iCloud browsing. An embedded WebView of iCloud.com fights Apple's 2FA/session handling and would need to hold session state for his personal account — fragile and a credential-handling smell. The honest in-app version is links out to the browser, which is §1.1 with a nicer door. And it does not beat Syncthing at its own game: automatic beats one-tap, and Syncthing is already automatic.

**Cost sketch:** deliberately small — share target + upload queue + status screen on Android, ~100 lines of receiver on the mini. Days of work, not weeks, for a competent build; Will's stack (Rust core, Kotlin shell) fits. **Distribution:** sideload the APK — personal use, no Play review, no $25 developer account needed; if the siblings ever wanted it, Play's closed/internal track or plain APK sharing both work. Per standing rule, the deliverable ends in `.apk`.

**Verdict:** for photos alone, it does **not** earn its build — Syncthing-Fork + Taildrop cover the want tonight. It earns its build later, when it stops being a photo app and becomes the **phext capture client**: share anything — photo, link, text — from the Pixel and have it land in the Exocortex as an addressed scroll. That's a Nova-Fox-on-ramp-shaped feature no existing tool substitutes for.

## 3. Recommendation by horizon

**Day one (tonight, alongside the mini setup):**
1. **Syncthing-Fork (F-Droid) on the Pixel ↔ Syncthing on the mini**, camera folder Send Only → mini watched folder → Photos auto-import → iCloud Photos. The llama pipeline, zero taps.
2. **Taildrop** confirmed on (feature flag check) — the manual send from anywhere, for everything that isn't a camera photo.
3. **iCloud.com home-screen shortcut** on the Pixel — the browse answer for want (2), 2FA trusted-browser prompt accepted once.
4. LocalSend installed on both as the at-home manual alternative (optional, two minutes, occasionally the fastest hand-off in the room).

**Later:**
- Build the custom app **only** as the phext capture client (§2) — share-to-scroll from Android — when the editor/node work reaches the point where phone capture into phext is the bottleneck. Judge it then on phext value, never on photo transfer.
- Revisit nothing else: the Syncthing + Taildrop + iCloud.com trio has no paid tier, no account beyond what Will already has, and no component whose discontinuation would break the pipeline overnight (worst case, Syncthing-Fork is replaceable by BasicSync or the receiver half of the custom app).

*Part 5 sources (2026-11-27): Apple iCloud.com feature/web-access guidance and iCloud Photos web-upload documentation; third-party Android-on-iCloud guides (Switching to Mac, EZToolset, iTechGuides, Softorino — cross-checked where they conflict, conflicts noted in §1.1); Tailscale Taildrop documentation and field guides (share-sheet flow, feature-preview flag, DERP relay behavior); LocalSend project documentation (LAN multicast discovery, Quick Save, Apache-2.0); Syncthing project + Syncthing-Fork records (official Android app discontinued Dec 2024; Fork actively maintained via F-Droid/GitHub under new maintainership, 2025–2026); KDE Connect and macOS File Sharing/SMB documentation.*
