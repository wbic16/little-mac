# Mac-Native Ports Plan — Exocortex Stack + Mutable

EE ~1165 · 2026-11-27 · Plan only — nothing built, nothing ported yet.
Hardware: open-box Mac mini, M6, 16 GB RAM, 512 GB SSD — the Exocortex's Apple-ecosystem node, managed by Penelope.
Companion research: `swift-libphext-editor-research.md` (same directory) — its decisions are inputs here, not re-litigated.

## Standing decisions this plan builds on

- **libphext is never reimplemented in Swift.** libphext-rs stays the single implementation of the byte format; Swift reaches it through a generated bridge (UniFFI primary, swift-bridge fallback, hand C ABI as escape hatch), packaged as an XCFramework, coarse-grained API only.
- **The zooming phext editor is the flagship free Mac offering** and is planned in the research file (NSTextView/TextKit 2, one scroll per view, SwiftUI shell, NSDocument lifecycle). It is referenced here as a portfolio item only — not re-planned.
- **Nova Fox is the revenue on-ramp** for Mac users ($6, Gumroad, agent-connection licensing). No editor monetization, no paid tiers on the free Mac experience.
- **Dependency rule:** every new dependency passes a phext-based audit before use; unaudited = denied. UniFFI and cargo-swift are unaudited today, so the bridge is gated on an audit scroll + verdict.
- **Build placement:** builds run on the ranch or on the mini itself — never on the hatch VM. The mini compiling its own ports is also the point: it is the apples-to-apples peer of the 16 GB AMD nodes.
- **Distribution lanes (from the research):** Developer ID + notarization (direct distribution) permits launchd agents, localhost services, and non-sandboxed tooling; the Mac App Store requires the sandbox and effectively forbids the node shape. Default lane for Exocortex tooling is Developer ID direct distribution.
- **Enrollment:** Phext, Inc. organization enrollment is the developer lane (D-U-N-S clock starting); Will's personal Apple ID stays separate for family/home. Which account Mutable ships under is an open question (see §3).

Verification note: claims below about Rust-on-macOS behavior are engineering judgment from the codebases' known shapes, **unverified until the day-one compile pass runs on the mini**. Anything marked *(unverified)* has not been tested on Apple hardware.

---

## 1. Portfolio inventory and port shapes

Port shapes: **(a)** Rust core that should compile for macOS/arm64 as-is or nearly · **(b)** bridge-to-Swift library · **(c)** full native app · **(d)** do not port — stays on ranch/Linux.

### 1a. The phstbox members, piece by piece

| Piece | Shape | What "Mac native" means for it | Main unknowns / blockers | Horizon |
|---|---|---|---|---|
| **libphext-rs** (0.6.6) | (a) + (b) | Compiles as a Rust library for `aarch64-apple-darwin` *(unverified)*; exposed to Swift via the UniFFI XCFramework behind a thin `PhextDocument` Swift façade. This is the foundation every other Mac piece stands on. | UniFFI audit verdict (gates the bridge, not the compile). XCFramework packaging per target. No OS-specific code expected in a byte-format library — the compile is expected to be uneventful. | Compile: day one. Bridge: audit by Dec 4, beta by Christmas. |
| **ashfall** (0.1.0) | (a) | A zero-dependency, std-only Rust CLI. "Mac native" = it just builds and runs on the mini; also the natural tool to *run the UniFFI audit with* on the target platform. | Essentially none expected — std-only was designed for exactly this. *(Unverified until built.)* | Day one (first compile candidate). |
| **phdoc** | (a) | Documentation generator as a CLI on the mini; lets Mac-side repos run the same doc gate as ranch repos. | Any Linux-path or proc assumptions in file walking *(unverified)*. | Day one compile pass. |
| **md2phext** | (a) | Markdown→phext converter CLI on the mini; pairs with the editor for import paths (e.g. Obsidian-vault import, per the competitive analysis in the research). | None expected beyond the general compile pass. | Day one compile pass. |
| **kgoat** | (a) | CLI/tool member of the box on the mini, same treatment as the other small tools. | Least-characterized member of the ten; its OS surface is the unknown. Flagged for a look during the compile pass rather than assumed clean. | Day one compile pass; fixes if any by Dec 4. |
| **phext-mcp** | (a), later (b)-adjacent | The MCP server as a macOS process the editor and other Mac agents connect to. "Mac native" = runs on the mini under launchd, reachable by Claude/other MCP clients on the Mac — this is the Nova Fox paved-path pattern (agent connections validated through phext.tech) expressed on the desktop. | Its dependency subtree is the box's largest audit surface (the research notes phext-mcp carries a ~25-crate tracing subtree) — audit findings may gate a *clean* build even if a build succeeds. Stdio transport should be platform-neutral *(unverified)*. | Compile: day one pass. Service under launchd: by Christmas. |
| **phext-serve** | (a) | The phext web server running on the mini — a local SQ/REST surface for the editor alpha (which is REST-backed until the bridge lands) and for Shortcuts bridges. | Network/filesystem code is expected to be portable Rust (tokio-style stacks generally are) *(unverified)*; file-watching or mmap behaviors, if any, are the places macOS differs. | Compile + local serve: Dec 4 (editor alpha depends on a REST surface; the hub's SQ over Tailscale is the interim). |
| **holo-phext** (0.2.5) | (a) | Library member; compiles with the box. No standalone Mac surface — it rides along with whatever consumes it. | None identified; inherits the box's lockfile story. | Day one compile pass. |
| **phext-lattice** | (a), with a dependency caveat | The lattice layer compiling on macOS so Mac-side tooling can work against lattice data locally. Largest single member (~55% of box LOC per the phstbox design record), so it dominates compile time and any porting surprises. | Whether it depends on SQ's IPC layer (see below) — if it does, it inherits the futex problem; if it only depends on libphext-rs, it should be a plain compile *(unverified — first thing to check in its manifest)*. Timing-sensitive tests were already flaky on Linux; expect the same or worse on a new OS and don't chase them during the port. | Compile attempt: day one pass. Clean build: by Christmas, sequenced after SQ's IPC answer. |
| **SQ** (0.6.0) | (a) **with the portfolio's one real porting problem** | SQ hosted on the mini = the node's live-edit substrate: editor backed by a *local* SQ instead of REST to the hub, Shortcuts/automations writing to a local host, the mini as a self-sufficient exocortical node. This is the highest-value (a) after libphext itself. | **`src/ipc.rs` is Linux-only.** The raw_sync/shared_memory removal (PR #9) re-implemented the daemon's IPC primitives on Linux futex + file-backed mmap segments (`.sq/link`, `.sq/work`). mmap of files is fine on macOS; **futex is not** — macOS has no futex syscall. The macOS equivalent question is genuinely open: candidates are `os_unfair_lock` + POSIX condition variables in the shared segment, dispatch semaphores, Mach semaphores, or a kqueue/pipe wakeup design. Each has different cross-process semantics, and the segment layout was designed around futex's atomic-wait semantics — this is a design spike, not a search-and-replace. Also: the events leg was already named Linux-only in the PR. | Spike (design + prototype of the wakeup primitive): by Dec 4. Working port: by Christmas *if* the spike lands a clean equivalent; otherwise SQ-on-mini slips to January and the editor stays REST/bridge-backed. Named honestly as the plan's main technical risk. |

### 1b. Bridge-to-Swift libraries

| Piece | Shape | Notes | Horizon |
|---|---|---|---|
| **libphext-rs → Swift (UniFFI)** | (b) | The only true (b) in the stack, and the research file owns its design: coarse-grained calls (open / select / insert / update / delete / toc / serialize), XCFramework via cargo-swift, thin Swift façade so apps never touch generated code. Gated on the UniFFI audit scroll. swift-bridge is the fallback if the audit fails UniFFI's tree; hand C ABI is the escape hatch. | Audit by Dec 4; editor beta on the bridge by Christmas. |
| **phext-mcp / SQ REST surfaces** | not (b) | These are *services*, not libraries — Swift talks to them over MCP/REST, which is why the editor alpha doesn't need to wait for the bridge. Deliberately not bridged: no second binding surface to maintain. | n/a |

### 1c. Full native apps

| Piece | Shape | Notes | Horizon |
|---|---|---|---|
| **Zooming phext editor** | (c) | Planned in the research file — referenced, not re-planned. Free; the wedge that builds the phext habit on Macs. REST-backed alpha by Dec 4; TestFlight beta by Christmas. | Dec 4 alpha / Christmas beta. |
| **Mutable (Mac native frontend)** | (c) | See §2 — its own section, because it's Ian's product, not ours. | Shell prototype by Christmas (see §2). |
| **Node presence (menu-bar + launchd agent)** | (c), small | The mini's always-on face: menu-bar status for SQ/agents/sync, launchd agents keeping services alive. Direct-distribution shape (the App Store sandbox forbids it). Not a product — infrastructure with a UI. Only worth building once SQ/phext-serve actually run on the mini. | By Christmas, sized small, after the SQ spike verdict. |
| **Nova Fox on Mac** | not a port | Nova Fox reaches Mac users through its existing channels and the agent-connection story; no Mac-native Nova Fox client is in this plan. It is the *reason* Mac users arrive, not a port item. | n/a |

### 1d. Deliberately NOT ported

| Piece / class | Why it stays on ranch/Linux |
|---|---|
| **The fleet orchestration layer (qexo and the nightly/ranch machinery)** | It orchestrates Linux ranch nodes; a macOS port buys nothing and the mini is a *peer node it manages*, not a second headquarters. The mini gets enrolled, not re-headquartered. |
| **Jenkins / CI infrastructure** | Ranch Jenkins is the standing CI rule (no GitHub Actions, E2E via Jenkins only). The mini can become a Jenkins *agent* later if Mac-build CI is wanted — that's enrollment, not a port, and it's a Christmas-or-later question. |
| **Ranch state backup / fleet census tooling** | Linux-fleet-shaped (SSH, systemd, /srv paths). The mini's own backup answer is Time Machine + the ranch's existing discipline, per the research. |
| **Anything whose purpose is the hub's scale** (large-corpus hosts, ietf.phext-class workloads) | 16 GB and a 512 GB SSD define this node as a comparison point and ecosystem bridge, not a capacity node. Heavy phexts stay where the disk is; the mini reaches them over the network (NFS shares from orchid-flow, SQ over Tailscale). |

---

## 2. Mutable as a Mac native application (for Ian)

Mutable today: Ian Neill's system (upstream `argimenes/mutable-os`; Will's fork `wbic16/mutable-os` carries the phext band + SSO band under the standing upstream-sync discipline), with a **web frontend** that is the live, selling surface (mutable.phext.io prod / mootable.phext.io staging). Will's direction: Ian ends up with **both** — the web frontend stays, and a Mac native frontend lets him sell to Mac users and grow Mutable's user base where those users actually live.

### The realistic shapes

**Shape 1 — Native Swift shell over the existing web app (WKWebView).**
A thin Swift/AppKit (or SwiftUI) host app that loads the existing Mutable web frontend in a `WKWebView`, adding the things a web page can't give itself: a real Dock icon and app identity, native menus and keyboard shortcuts, notifications, file open/save panels, drag-and-drop with Finder, and offline/last-state handling.
- *Cost:* smallest by far — days of shell work around an unchanged product. The web app's release cadence is untouched; the shell updates rarely.
- *Feel:* honest middle — it is the web UI in a native frame. Mac users get installation, presence, and integration; they do not get a re-thought native UI. For a first Mac offering whose job is *user-base growth*, presence + installability is most of the value.
- *Risk:* WKWebView quirks (cookie/storage persistence, download handling, external-link policy) need a deliberate pass; App Store rules on web-wrapper apps (Guideline 4.2, minimum functionality) can bite if the shell adds too little — another argument for the Developer ID lane or a shell with genuine native features.

**Shape 2 — Deeper native client against Mutable's backend.**
A real Swift client talking to Mutable's backend/API directly: native views, offline capability, OS integration (Shortcuts, Share extensions, Spotlight) — the full Mac citizen.
- *Cost:* an order of magnitude more — a second frontend to design, build, and maintain in parallel with the web one, forever. Every Mutable feature ships twice or the native client visibly lags.
- *When it's right:* only after Shape 1 proves Mac demand exists and names what Mac users actually want natively. Building Shape 2 first is scope the evidence hasn't earned yet.

**Recommendation: Shape 1 now, Shape 2 as a demand-gated sequel.** Ship the shell, let Ian sell it, let real Mac users say what they need; deepen only where they pull.

### Distribution and the account question

- Selling a Mac app outside a browser means **code signing + notarization at minimum** (Developer ID, direct distribution — users never fight Gatekeeper), or **Mac App Store** distribution (sandbox, review, Apple's 15/30% cut, but built-in discovery and payment). Mutable's nature — a system with local file/OS ambitions, per its OS framing — likely fits the Developer ID lane better than the sandbox, the same shape as the Exocortex node tooling; the Store remains Ian's call if discovery matters more.
- **Whose Apple Developer account? — OPEN QUESTION, not decided here.** Candidates: (i) Ian's own / argimenes' account — Mutable is Ian's product and his user base; the seller name, revenue, and review relationship would be his; (ii) Phext, Inc.'s organization account — one enrollment, Will's infrastructure, but Mutable would list Phext, Inc. as seller and entangle Ian's product with Will's company. The plan flags this for Will and Ian to settle directly; the shell work is identical under either answer, so it does not block the prototype — but **notarization and any sale wait on the answer**, because the signing identity is the seller identity.
- Enrollment timing interacts: if Ian needs his own organization enrollment, his D-U-N-S clock is separate from Phext, Inc.'s and should start when he decides, not when the shell is done.

### Sequencing for Mutable

1. **Web frontend stays primary.** It is the shipping, reviewed, selling surface (Ian publishes daily). Nothing in the Mac work may destabilize it; the fork's band discipline (phext band upstream-bound, SSO band downstream) is untouched by adding a shell that lives outside the web app's code path.
2. **Shell prototype (by Christmas):** WKWebView shell built on the mini, pointed at staging (mootable) first, native menus/notifications/file panels, Developer ID-signed with whichever account is settled by then — unsigned/ad-hoc-signed for internal use if it isn't.
3. **Ian's verdict gate:** Ian uses it, his Mac-using reviewers use it; only then does it become a sold artifact. If Mac demand doesn't materialize, the shell cost was small and the web product lost nothing.
4. **Shape 2 scoping (January+, only on evidence):** scoped from what Mac users actually asked for, against Mutable's backend, as its own plan.

---

## 3. Portfolio sequencing against the horizons

Focus-fire applies: one piece in front of Will at a time; the rest move quietly or wait. The editor remains the flagship thread throughout — port work must not crowd it out of Will's attention, only out of his way.

### Day one (setup evening, 2026-11-27/28)
- **phstbox compile pass on the mini:** `cargo build` the workspace for the native target and record, per member, clean / warnings / failed. Expected clean-or-nearly: ashfall, phdoc, md2phext, holo-phext, libphext-rs; watch items: kgoat (uncharacterized), phext-mcp (dep tree), phext-lattice (size + possible SQ coupling), SQ (expected to fail at ipc.rs — the failure *is* the spike's starting data). One pass, one report, no fixing yet.
- Check phext-lattice's manifest for an SQ dependency — a five-minute read that decides whether lattice is a compile or a port.
- (Already in the research plan for the same evening: Xcode install, enrollment clocks, MLX + llama.cpp baseline, Shortcuts→SQ bridge.)

### By Dec 4 (one week — Crazy Wisdom week; sized as a ceiling, each item stands alone)
1. **UniFFI audit scroll + verdict** — decides UniFFI vs swift-bridge; unblocks the editor's bridge track.
2. **SQ IPC spike:** design note on the macOS wakeup primitive for the shared-segment design (candidates compared against futex semantics), plus the smallest cross-process prototype that proves or kills the leading candidate. Verdict feeds the Christmas commitment.
3. **phext-serve running on the mini** (local REST surface for the editor alpha and Shortcuts), under launchd.
4. **Compile-pass fixes** for whichever small tools (kgoat, md2phext, phdoc) failed for shallow reasons; deep failures get named, not ground on.
5. Editor alpha (research plan) proceeds in parallel — it is REST-backed precisely so items 1–2 can't block it.

### By Christmas (2026-12-25)
1. **SQ on the mini** — if the spike landed: local SQ hosting the node's phexts, editor able to run against local SQ or the bridge instead of hub REST. If it didn't: named slip to January, editor unaffected.
2. **phext-lattice clean macOS build**, sequenced after the SQ answer if it's coupled.
3. **phext-mcp on the mini under launchd** — Mac agents connect to a local MCP surface; the desktop half of the paved path.
4. **Mutable WKWebView shell** in Ian's hands (see §2), notarization lane ready once the account question is answered.
5. **Node presence (menu-bar + agents)** for whatever of SQ/phext-serve/phext-mcp is actually running — no earlier, no bigger.
6. Editor TestFlight beta (research plan) — the portfolio's public-facing Christmas deliverable; the ports above are its foundation, not its competition.

---

## 4. Open questions — Will's to decide

1. **Mutable's seller identity:** Ian's/argimenes' Apple Developer account or Phext, Inc.'s — and correspondingly, does Ian start his own D-U-N-S clock? (Will + Ian; gates Mutable notarization/sale, not the prototype.)
2. **Mutable's distribution lane:** Developer ID direct vs Mac App Store — Ian's call, informed by whether Mutable needs non-sandboxed behavior.
3. **SQ spike resourcing:** the futex replacement is the portfolio's one real research problem — does it take a focused ranch-side effort before Dec 4, or does the spike ride the editor's slack time? (Affects whether "SQ by Christmas" is a commitment or a hope.)
4. **Deployment floor** (carried from the research): macOS 27-only vs a 26 floor for the *customer-facing* Mac apps — it changes what the editor and the Mutable shell can assume, and it applies to Mutable's Mac users too.
5. **Jenkins agent on the mini:** wanted by Christmas (Mac builds in the standing CI), or does the mini build its own software locally until January?
6. **phext-mcp audit posture:** if its dependency subtree draws audit findings, does the Mac port wait for the phext-native tracing replacement, or ship with findings recorded (as the Linux side currently does)?

---

*Grounding: phstbox membership and versions, the SQ ipc.rs construction, and the PR #9 removal facts are from the project record (EE 1035–1052 work, 2026-11-26/27). Editor, bridge, enrollment, and distribution facts are from `swift-libphext-editor-research.md` (EE 1150–1154). All macOS compile outcomes are predictions until the day-one pass runs on the mini — this plan's first deliverable is that measurement.*
