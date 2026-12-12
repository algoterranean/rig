# OpenAI Codex and Google Gemini CLI (plus Jules and Antigravity): feature inventory as of 2026-12-02

Notes on method: doc pages were fetched through a summarising fetch tool, so wording in quotes is the tool's paraphrase of the page, not verbatim unless stated. OpenAI docs have moved: `developers.openai.com/codex/...` URLs now redirect (HTTP 308) to `learn.chatgpt.com/docs/...`. Model names in the sources (GPT-6.x Sol/Astra/Terra/Luna, Gemini 3.5/4 "Neon"/"Argon") are reported as the sources give them; I did not verify them elsewhere.

## 0. Product status in late 2026 (read first: it changes what "Gemini CLI" means)

### Takeaway
Gemini CLI is no longer Google's flagship for individuals. On 2026-06-18 consumer access (free, AI Pro, AI Ultra) was cut over to a closed-source Go rewrite, Antigravity CLI (`agy`). Gemini CLI survives, open source, for enterprise Code Assist licences and paid API keys. Google Jules is being shut down (read-only since 2026-11-11, closed 2026-12-31). Codex is the one still expanding across CLI, IDE, desktop app, web/cloud and mobile.

### Cited Findings
- Google announced on 2026-05-19 that Gemini CLI is moving into Antigravity CLI. On 2026-06-18 Gemini CLI and Gemini Code Assist IDE extensions stopped serving Google AI Pro/Ultra subscribers and free Code Assist for individuals. Orgs with Code Assist Standard/Enterprise, Code Assist for GitHub via Google Cloud, and users with paid Gemini/Gemini Enterprise Agent Platform API keys keep Gemini CLI. — [Google Developers Blog](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- Google said there would be no "1:1 feature parity right out of the gate"; Antigravity CLI keeps Agent Skills, Hooks, Subagents and Extensions (renamed Antigravity plugins). It is built in Go, runs multiple agents in the background and shares its harness with the Antigravity 2.0 desktop app. — [Google Developers Blog](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- The Gemini CLI GitHub README itself now says the CLI "isn't tuned for Gemini 4+", and that it is maintained mainly for organisations. Release channels: nightly daily, preview weekly, stable weekly (Tuesdays). — [google-gemini/gemini-cli README](https://github.com/google-gemini/gemini-cli)
- Gemini CLI is still being released: v0.72.0 "Latest" on 2 Dec 2026, v0.73.0 preview/nightly the same day (fixes: Windows IDE command quoting, hooks, shell command-substitution checks, ACP session close, a2a-server bearer auth). — [Gemini CLI releases](https://github.com/google-gemini/gemini-cli/releases)
- Gemini CLI lead PM said the repo stays Apache 2.0 and will be updated for enterprise customers (model releases, bug fixes, security patches). Antigravity CLI's repo holds only changelog/readme/demo GIF; source not published. Developers complained about the closed source and about weekly usage limits being hit after few requests. — [The Register, 2026-05-20](https://www.theregister.com/ai-ml/2026/05/20/bye-bye-gemini-cli-google-nudges-devs-toward-antigravity/5243605)
- Antigravity 2.0 (Google I/O, 2026-05-19): desktop app built around multi-agent orchestration (parallel agents, custom subagent workflows, scheduled background tasks, voice), a Go CLI, an SDK, links to AI Studio/Firebase/Android; new $100/month AI Ultra tier (5x Pro limits), top Ultra tier cut from $250 to $200. — [The Next Web](https://thenextweb.com/news/google-antigravity-2-desktop-cli-sdk-io-2026)
- Jules wind-down: notice dated 2026-10-29. Sessions can finish until 2026-11-11; read-only after that; shutdown 2026-12-31. Framed as unifying Google's agentic coding under Antigravity. Export covers settings, env vars, scheduled tasks, repos, memories, setup scripts, and sessions with plans, activity logs and patches; the export procedure uses Jules Tools (`npm i -g @google/jules`). — [Jules changelog](https://jules.google/docs/changelog)
- Conflicting date: TechRadar's article (2026-11-02) says users have "until 11 November 2027" to finish sessions. This contradicts Google's own changelog and looks like a typo; I use Google's dates. — [TechRadar](https://techradar.com/pro/google-kills-off-jules-its-ai-coding-agent-which-promised-to-do-all-the-jobs-you-didnt-want-to), contradicted by [Jules changelog](https://jules.google/docs/changelog)
- Codex surfaces listed by OpenAI: ChatGPT desktop app, mobile app, web, Codex CLI, IDE extension, Codex Cloud (plus an SDK). Docs navigation has moved to learn.chatgpt.com/docs and sits alongside ChatGPT Work, "dots", Sites and Space products. — [Codex docs home](https://learn.chatgpt.com/docs), [Glossary](https://learn.chatgpt.com/docs/glossary)
- Codex CLI is open source (Apache-2.0), Rust codebase suggested by the `codex-rs` directory (the README does not state the language; this is the fetch tool's inference); installs via script, npm or Homebrew; signs in with a ChatGPT plan or API key; repo ~137k stars. — [openai/codex](https://github.com/openai/codex)
- Recent Codex cadence: CLI 0.171.0 (2026-11-20), 0.172.0 (11-24), 0.173.0 (12-02); GPT-6.2 Sol (default) and Astra added 2026-11-17/20. — [Codex changelog](https://learn.chatgpt.com/docs/changelog), [What's new](https://learn.chatgpt.com/codex/whats-new)

### Inferences
- A Rig author comparing to "Gemini CLI" should treat Antigravity CLI (closed, Go, `agy`) as Google's current terminal harness, and Gemini CLI's open-source code as a still-readable reference design (good docs on policy engine, checkpointing, hooks, ACP) that is in maintenance mode.
- Jules's value was asynchronous cloud tasks; as of today Google has no equivalent in Antigravity (one report says cloud execution is not yet there; see Gaps).

### Gaps
- Antigravity CLI source is closed; its sandbox design is not documented in anything I read (the DeployHQ comparison says it does not describe one; headless runs can use `--dangerously-skip-permissions`) — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow).
- Whether Antigravity gets cloud execution: a search snippet from testingcatalog.com ("cloud execution is coming to antigravity soon") was seen but not fetched. Unverified.
- The Google "gcli-migration" doc (antigravity.google/docs/gcli-migration) was not fetched.

---

## 1. Agent loop and tools (built-in tools, edit application, shell, web search, parallelism)

### Takeaway
Codex: a Responses-API loop with a shell tool, a freeform `apply_patch` tool (model emits a patch envelope, not JSON), a plan tool, web search and MCP; stateless requests with exact-prefix prompt caching and server-side compaction. Gemini CLI: a classic function-calling toolset where edits are exact-string `replace` calls plus `write_file`, with a Google-search grounding tool and `write_todos`.

### Cited Findings
**Codex**
- Loop: build prompt, sample, run tool calls, re-query, until an assistant message ends the turn. Requests go to a configurable Responses API endpoint (ChatGPT login, API key, `--oss` with gpt-oss, Azure). — [OpenAI, Unrolling the Codex agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- Prompt has `instructions`, `tools` (shell, built-in plan tool, Responses web search, MCP tools) and an ordered `input` list that includes a permissions message (sandbox and approval policy), `config.toml` developer instructions, AGENTS.md content (capped at 32 KiB by default, more specific files later), skill metadata, and environment context (cwd, shell). — [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- Statelessness: Codex does not use `previous_response_id`; each request carries full history (supports Zero Data Retention); reasoning items are reused via `encrypted_content`. Prompt caching needs exact prefix matches, so Codex appends new messages rather than editing earlier ones when the sandbox, approval mode or cwd change; changing the tool list mid-conversation or the model breaks the cache (an MCP tool-ordering bug caused misses). — [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- The sandbox applies only to Codex's built-in shell tool; MCP tools are not sandboxed by Codex. — [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- `apply_patch`: community ports describe it as a custom (freeform) Responses-API tool whose input is constrained by a Lark grammar: `*** Begin Patch` ... file operations ... `*** End Patch`; with a function-tool fallback taking an `input` string for runtimes without grammar tools. This is secondary evidence; I did not retrieve OpenAI's own grammar. — [pkg.go.dev applypatch (Go port)](https://pkg.go.dev/github.com/fgn/applypatch), [pi-codex-tools](https://pi.dev/packages/pi-codex-tools?name=Rtk)
- Codex hooks docs confirm the name: `apply_patch` is a matchable tool name (also matchable as `Edit` or `Write`) alongside `Bash` and `mcp__server__tool`. — [Codex hooks](https://learn.chatgpt.com/docs/hooks.md)
- Web search modes: `cached` (default), `live`, `indexed`, `disabled`; full-access modes default to live. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md)
- Compaction: Codex now calls `/responses/compact`, which returns a compaction item with opaque `encrypted_content`; runs automatically past `auto_compact_limit`. An earlier version needed manual `/compact` and used a plain-text summary. `/compact` and `/recap` (summarise without compacting) exist as commands; hooks `PreCompact`/`PostCompact` exist. — [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/), [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [Codex hooks](https://learn.chatgpt.com/docs/hooks.md)
- Background terminals: `/ps` shows background terminals and recent output, `/stop` stops them; `/side` (`/btw`) opens a side chat. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- "Code Mode" exists in the 0.172.0 changelog (uses gRPC; `code_mode_host_grpc` deprecated) but I did not find what it does. — [Codex changelog](https://learn.chatgpt.com/docs/changelog)

**Gemini CLI**
- Built-in tools: `run_shell_command` (interactive sessions and background processes via `is_background`), `glob`, `grep_search`, `list_directory`, `read_file` (text, images, audio, PDF), `read_many_files` (often triggered by `@`), `replace`, `write_file`, `ask_user`, `write_todos`, experimental task tracker (`tracker_*`, with dependencies, `experimental.taskTracker`), `list_mcp_resources`/`read_mcp_resource`, `activate_skill`, `get_internal_docs`, `enter_plan_mode`/`exit_plan_mode`, `complete_task` (subagent return), `update_topic`, `google_web_search`, `web_fetch`. — [Gemini CLI tools reference](https://geminicli.com/docs/reference/tools/)
- Edits: `replace` takes `file_path`, `old_string`, `new_string`, `instruction`, `allow_multiple` (exact-text replacement); `write_file` takes whole content. Both require confirmation, showing a diff. — [Tools reference](https://geminicli.com/docs/reference/tools/)
- Shell: `!command` in the prompt runs a command directly; `web_fetch` checks outbound requests against private/reserved IP ranges. — [Tools reference](https://geminicli.com/docs/reference/tools/)
- Compression: `/compress` replaces chat context with a summary; automatic compression triggers as the window nears capacity (third-party note: stored history after compression keeps only the post-compression state). — [Commands reference](https://geminicli.com/docs/reference/commands/), [search summary of session-management docs](https://geminicli.com/docs/cli/session-management/); third-party: [lin-guanguo research note](https://lin-guanguo.github.io/llm-memory-research/gemini-cli.research/)
- Large context: reviewers cite a 1,048,576-token window on Gemini 3.1 Pro. — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)

### Inferences
- Table stakes shared with every harness: shell, file read/search, web search/fetch, MCP, to-do/plan tool, auto-compaction.
- Distinctive to Codex: the freeform patch envelope (a model-trained edit format, so edits do not need an exact old-string match), encrypted server-side compaction items, and stateless cache-preserving prompt construction (a design discipline worth copying: never mutate earlier prompt items).
- Distinctive to Gemini CLI: Google Search grounding as a first-class tool, `read_file` for PDFs/audio, and a very large context that reduces need for compaction.

### Gaps
- Whether either harness issues parallel tool calls: the Gemini tools page says nothing; Codex docs I read do not say either. Unverified.
- OpenAI's own apply_patch documentation/grammar was not retrieved.
- Gemini `replace` fuzzy-matching behaviour not documented on the page I read.

---

## 2. Context management (AGENTS.md / GEMINI.md, compaction, memory, resume)

### Takeaway
Both use hierarchical Markdown instruction files and the open "Agent Skills" SKILL.md format with progressive disclosure. Codex adds opt-in background-generated memories, named/pinned/forked sessions, and `codex exec resume`. Gemini CLI loads GEMINI.md just-in-time per directory, supports `@file` imports, and has `/memory show` and `/rewind`.

### Cited Findings
**Codex**
- AGENTS.md: global `~/.codex/AGENTS.override.md`/`AGENTS.md` (first non-empty wins), then files from repo root down to cwd; per-directory candidate names `AGENTS.override.md`, `AGENTS.md`, `TEAM_GUIDE.md`, `.agents.md`; built once per run; 32 KiB cap by default. — [Search result summary of Codex docs](https://developers.openai.com/codex/guides/agents-md.md), [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- `/init` scaffolds an AGENTS.md. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- Skills: `SKILL.md` with optional scripts/references/assets; Codex keeps a small catalogue (name, description, path) and loads the full instructions only when a skill is chosen (progressive disclosure); repo skills in `.agents/skills` from cwd up to repo root; can be invoked explicitly or implicitly; may be omitted from the initial list with a warning if the budget is exceeded. — [Codex Skills docs (search summary)](https://developers.openai.com/codex/skills.md), [Glossary](https://learn.chatgpt.com/docs/glossary)
- OpenAI's suggested adoption order for customisation: AGENTS.md, then a plugin or skill, then MCP, then subagents. — [Customization overview](https://learn.chatgpt.com/docs/customization/overview.md)
- Memories: off by default, not available in EEA/UK/Switzerland at launch; Codex summarises eligible earlier threads in the background into local Markdown under `~/.codex/memories/` (a newer `memories_v2/` store is also mentioned), skips active/short sessions, redacts secrets; `memories.use_memories` and `memories.disable_on_external_context` settings; `/memories` per-thread control. Chronicle is a separate Mac-only Pro research preview adding screen context. — [Codex Memories docs (search summary)](https://developers.openai.com/codex/memories.md)
- Session resume and management: `/resume`, `/fork` (branch the chat), `/new`, `/rename`, `/archive`, `/delete`, `/export` (Markdown), `/copy`, `/side`; `codex exec resume` restores sandbox permissions, working directory and workspace roots (0.172.0); thread links open saved conversations and nested agents. Session transcripts are stored under `~/.codex/sessions`. CLI 0.146.0 added named sessions with pinning and thread forking (third-party write-up). — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [Codex changelog](https://learn.chatgpt.com/docs/changelog), [Auto-review doc](https://learn.chatgpt.com/docs/sandboxing/auto-review.md), [DEV write-up on 0.146.0](https://dev.to/terminalblog/codex-01460-explained-session-management-agent-plugins-and-thread-forking-for-beginners-302g)
- `/goal`: set, view, edit, pause, resume or clear a persistent task goal; progress shows above the composer in the app; may need `features.goals`. Suggested to run `/plan` first. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), search summary of [learn.chatgpt.com reference](https://learn.chatgpt.com/docs/reference/slash-commands)
- `/import` migrates Claude Code or Cursor setup, projects and chats into Codex. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)

**Gemini CLI**
- GEMINI.md: three levels concatenated and sent with every prompt: global `~/.gemini/GEMINI.md`; workspace dirs and their parents; and just-in-time (JIT) files discovered when a tool touches a path (scans that location and ancestors up to a trusted root). `@file.md` imports. `/memory show|refresh|list`. `context.fileName` can be a list (e.g. include `AGENTS.md`), so AGENTS.md is supported by configuration, not by default. Footer shows the number of loaded context files. `/init` generates GEMINI.md. — [GEMINI.md docs](https://geminicli.com/docs/cli/gemini-md/), [Commands](https://geminicli.com/docs/reference/commands/)
- Skills: Agent Skills open standard; tiers (built-in, extension, user `~/.gemini/skills` or `~/.agents/skills`, workspace `.gemini/skills` or `.agents/skills`); only name+description in the system prompt; model calls `activate_skill`; a consent prompt shows name/purpose/directory before load. — [Gemini skills](https://geminicli.com/docs/cli/skills/)
- Sessions: saved automatically, scoped to the project directory; resume with `--resume` (latest, index or UUID) or `/resume` browser (`/chat` is an alias); v0.72.0 fixed "resuming the most recently active session". `/rewind` (Esc twice) steps back through the conversation and can revert chat and/or file changes. — [Session management](https://geminicli.com/docs/cli/session-management/) (via search summary), [Commands](https://geminicli.com/docs/reference/commands/), [Releases](https://github.com/google-gemini/gemini-cli/releases)
- Antigravity migration moves context files from GEMINI.md to AGENTS.md and skills from `.gemini/skills/` to `.agents/skills/` (third-party migration guides; separate config trees and auth). — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)

### Inferences
- Convergence: AGENTS.md and `.agents/skills/` (SKILL.md) are now the cross-vendor convention; both OpenAI and Google read them. A Rig harness mode should read AGENTS.md and `.agents/skills`.
- JIT subdirectory context loading (Gemini) and nested AGENTS.md (Codex, closest wins) are both ways to keep the base prompt small; Codex's skills catalogue plus Gemini's `activate_skill` are the same progressive-disclosure idea.

### Gaps
- Exact Codex compaction trigger thresholds per model were not found. `auto_compact_limit` is named but its default is not.
- Gemini compression threshold (fraction of window) not retrieved.

---

## 3. Permissions and safety (approval modes, sandboxing, network, sandbox-first vs prompt-first)

### Takeaway
Codex separates two orthogonal controls: a sandbox mode (what is technically possible, enforced by the OS: Seatbelt, bwrap+seccomp, a Windows sandbox) and an approval policy (when to stop and ask). Default is on: workspace-write, network off, protected `.git`. Newer: an LLM "auto-review" reviewer agent for approval prompts. Gemini CLI is prompt-first: approval modes plus a TOML policy engine decide per tool call; sandboxing is opt-in and has several backends.

### Cited Findings
**Codex**
- Sandbox modes: `read-only`, `workspace-write` (network off unless enabled), `danger-full-access`. Approval policies: `on-request`, `never`, granular (per-category: sandbox approvals, rules, MCP elicitations, `request_permissions`, skill-script approvals); `untrusted` is retired and a config that still sets it can stop Codex starting. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md)
- Presets: Auto (default in version-controlled folders) = workspace-write + on-request; Safe read-only = read-only + on-request; CI = read-only + never; Auto-review; Full access = `--dangerously-bypass-approvals-and-sandbox` (`--yolo`). Non-version-controlled folders default to read-only. `/permissions` switches mid-session. `--full-auto` no longer appears in current docs (the old suggest/auto-edit/full-auto names are gone). — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md), [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)
- OS mechanisms: macOS Seatbelt via `sandbox-exec` with a profile per mode; Linux `bwrap` plus `seccomp` (since 0.115 uses bwrap; the docs mention a `landlock` alias but do not describe Landlock as the enforcement mechanism; WSL1 no longer supported); Windows native sandbox (MXC preferred, with legacy `elevated`/`unelevated` fallbacks), WSL2 uses the Linux implementation. May fail in containers lacking namespaces. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md), [Sandboxing concept](https://learn.chatgpt.com/docs/sandboxing.md)
- Protected paths inside writable roots: `.git` (and resolved git dir), `.agents`, `.codex`, `.aws` remain read-only. `writable_roots` extends the writable set. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md)
- Network: off by default in workspace-write; `network_access = true` enables it; a `network_proxy` feature applies an allowlist-first domain policy (exact hosts, `*.x` subdomains, `**.x` apex+subdomains, deny wins, local/private destinations blocked, best-effort DNS rebinding checks). Command proxy does not cover web search, MCP/app calls, browser, cloud tasks or model requests. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md)
- Auto-review: `approvals_reviewer = "auto_review"` (app: "Approve for me") sends approval requests (escalated shell, prompt-rule commands, network, edits outside roots, MCP/app tool calls, Computer Use) to a separate reviewer agent that sees a compact transcript (no hidden reasoning), can run read-only checks, returns approve/deny with rationale. Risk tiers: low/medium may proceed, high needs user authorisation, critical denied; fails closed; CLI interrupts the turn after 3 consecutive or 10-of-50 denials; `/approve` retries one denied action; policy customisable via `[auto_review].policy`; OpenAI says it is "not a deterministic security guarantee". — [Auto-review](https://learn.chatgpt.com/docs/sandboxing/auto-review.md)
- Rules (execution policy) allow/prompt on command prefixes; admins can constrain via `requirements.toml` (`allowed_approval_policies`, `allowed_approvals_reviewers`, `allowed_web_search_modes`, approved MCP servers) and MDM. — [Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security.md)
- Subagents inherit the parent's sandbox and approvals (including `/permissions` and `--yolo` changes). — [Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents.md)
- A third-party blog says a precursor, "Smart Approvals" (guardian subagent), appeared in v0.115.0 (March 2026) as opt-in experimental; not official. — [codex.danielvaughan.com](https://codex.danielvaughan.com/2026/03/26/codex-cli-approval-modes-sandbox-security)

**Gemini CLI**
- Approval modes: `default`, `autoEdit` (some write tools auto-approved), `plan` (read-only), `yolo`. Mutating tools (file edits, shell) need confirmation by default, with a diff or exact command shown. — [Policy engine](https://geminicli.com/docs/reference/policy-engine/), [Tools](https://geminicli.com/docs/reference/tools/)
- Policy engine: TOML rules (`toolName`, `mcpName`, `subagent`, `argsPattern`, `commandPrefix`, `commandRegex`, `modes`, `interactive`, `decision` allow/deny/ask_user, `priority`, `denyMessage`); tiers Default(1) < Extension(2) < Workspace(3, currently disabled, issue #18186) < User(4, `~/.gemini/policies`) < Admin(5, system dir); a denied tool without `argsPattern` is hidden from the model; `ask_user` acts as deny in non-interactive mode; shell redirection triggers confirmation unless `allowRedirection`. — [Policy engine](https://geminicli.com/docs/reference/policy-engine/)
- Sandbox is opt-in (`-s`, `GEMINI_SANDBOX`, or `tools.sandbox`): macOS Seatbelt (six profiles: permissive/restrictive/strict x open/proxied; default `permissive-open`: writes limited to the project dir, reads and network broad), Docker/Podman (image `ghcr.io/google/gemini-cli`), Windows native (`icacls` Low Mandatory Level), gVisor/runsc, experimental LXC. By default isolation applies per tool call (`security.toolSandboxing`), with a dialog to grant extra permissions for one run when a command (e.g. `npm install`) needs more. — [Sandbox docs](https://geminicli.com/docs/cli/sandbox/)
- Trusted folders (off by default; enable `security.folderTrust.enabled`): untrusted folders run in "safe mode": no project `.gemini/settings.json`, no project `.env`, no extension changes, no auto-accept, no MCP connections, no custom commands. Trust decided by IDE signal first, then `~/.gemini/trustedFolders.json`; dialog offers trust folder / trust parent / don't trust and lists commands, MCP servers, hooks, skills found. `/permissions` changes it; headless in an untrusted folder errors unless `--skip-trust`/`GEMINI_CLI_TRUST_WORKSPACE=true`. — [Trusted folders](https://geminicli.com/docs/cli/trusted-folders/)
- Hooks are fingerprinted so a changed project hook warns before running. — [Gemini hooks](https://geminicli.com/docs/hooks/)
- Reviewers: Codex is the only one of the three that sandboxes shell commands and blocks network out of the box (DeployHQ's claim); Gemini CLI's sandbox is off unless enabled. — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)

### Inferences
- Codex's sandbox-first design means approvals are only needed at the boundary, so most commands run without any prompt; prompt-first designs (Gemini's default, Claude Code's allowlists) prompt per tool. The cost: Codex users report approval friction when the first attempt fails inside the sandbox and the agent has to ask to escalate (see Q8); auto-review is OpenAI's answer.
- Features a Rig harness could take: (a) separate "sandbox mode" from "approval policy"; (b) protected paths (`.git`, config dirs) inside writable roots; (c) Gemini's priority-tiered TOML policy with a rule that hides denied tools from the model; (d) trusted-folder gating of project-local config, hooks, MCP.

### Gaps
- Landlock: docs mention a landlock alias only; earlier Codex Linux builds used Landlock+seccomp (from my background knowledge, not verified in a 2026 source).
- Gemini CLI network policy for Docker/gVisor/LXC not documented on the page.

---

## 4. Extensibility (MCP, commands, skills, plugins/extensions, hooks, subagents, profiles)

### Takeaway
Both have the same set of extension points (MCP, Markdown skills, hooks, subagents, slash commands, bundled plugins/extensions). Codex hooks have more events and a trust-by-hash model; Gemini's extensions bundle more types of artefact (including policies and themes) and have a public gallery.

### Cited Findings
**Codex**
- Hooks: events `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreCompact`, `PostCompact`, `UserPromptSubmit`, `SubagentStart`, `SubagentStop`, `Stop`, `SessionStart`, `SessionEnd`, `Interrupt`, plus diagnostic `PreModelRequest`/`PostModelRequest`; handlers are `command` or `mcp_tool`; defined in `hooks.json` or `[hooks]` in config.toml at system, user, trusted-project and plugin levels, plus managed hooks in `requirements.toml`; JSON on stdin; exit 2 or JSON `permissionDecision: "deny"` blocks; `PreToolUse` can rewrite input via `updatedInput`; `Stop` hook block continues the turn; non-managed hooks must be trusted via `/hooks` and are hash-pinned; 0.173.0 added "block on failure" for sync hooks. Note the hooks docs say they are "a guardrail, not a complete enforcement boundary". — [Codex hooks](https://learn.chatgpt.com/docs/hooks.md), [Changelog](https://learn.chatgpt.com/docs/changelog)
- Subagents: built-ins `default`, `worker`, `explorer`; custom agents are TOML files in `~/.codex/agents/` or `.codex/agents/` (required `name`, `description`, `developer_instructions`; optional `model`, `model_reasoning_effort`, etc.; cannot override sandbox, approval policy, provider or MCP servers); enabled by default; delegated when the user asks (or AGENTS.md/skills say so); `[agents]` settings `max_concurrent_threads_per_session` (alias `max_threads`, default 6 per one search summary of docs), `max_depth`; each thread inspectable (`/subagents`, app panel, IDE panel); results returned as one consolidated summary; `spawn_agents_on_csv` batch fan-out is described by a third-party blog only. — [Subagents docs](https://learn.chatgpt.com/docs/agent-configuration/subagents.md), [search summary](https://developers.openai.com/codex/subagents.md), [Daniel Vaughan blog](https://codex.danielvaughan.com/2026/03/26/codex-cli-subagents-toml-parallelism/)
- Plugins: installable bundle (skills, connectors/apps, tools) distributed through a directory shared by ChatGPT and Codex; manifest file; `/plugins` browses OpenAI Curated, Workspace and Shared-with-me catalogues; marketplace auto-update setting (0.171.0); CLI 0.146/0.147 introduced portable "Agent Plugins" (third-party). — [Glossary](https://learn.chatgpt.com/docs/glossary), [Changelog](https://learn.chatgpt.com/docs/changelog), [DEV write-up](https://dev.to/terminalblog/codex-01460-explained-session-management-agent-plugins-and-thread-forking-for-beginners-302g)
- MCP: servers in config; `/mcp` lists tools and status; 0.172.0/0.173.0: optional stdio servers with cached tool lists start lazily on first call, MCP connections shared by default; per-app-tool approval reviewers; managed allowlist of MCP servers for admins; OAuth discovery. — [Changelog](https://learn.chatgpt.com/docs/changelog), [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- Custom prompts and presets: `/presets` saves and runs reusable prompts or commands; `/skills`; `/apps` inserts `$app-slug`. (Older "custom prompts" feature: not found in 2026 docs; treat as superseded by skills/presets; unverified.) — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- Configuration: layered `config.toml` (`/debug-config` prints layers); named permission profiles pick sandbox settings; `model_reasoning_effort` etc.; `/experimental` toggles features. Named "profiles" in the older `[profiles.x]` sense: not verified in 2026 docs. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [Sandboxing concept](https://learn.chatgpt.com/docs/sandboxing.md)
- TUI extras: status line items configurable (including MCP status lines), keymap editor, Vim composer mode, themes, "pets". — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [Changelog](https://learn.chatgpt.com/docs/changelog)

**Gemini CLI**
- Extensions bundle prompts, MCP servers, custom commands, themes, hooks, subagents and agent skills (policies are also an extension tier in the policy engine); install `gemini extensions install <github-url>`; public gallery at geminicli.com/extensions/browse. — [Extensions](https://geminicli.com/docs/extensions/), [Policy engine](https://geminicli.com/docs/reference/policy-engine/)
- Custom commands: TOML files in `~/.gemini/commands/`, `<project>/.gemini/commands/`, extensions; `/commands reload`. (`!{}` shell and `@{}` file injection syntax is from my background knowledge; the docs page I fetched did not confirm it.) — [Commands](https://geminicli.com/docs/reference/commands/)
- Hooks: `SessionStart`, `SessionEnd`, `BeforeAgent`, `AfterAgent`, `BeforeModel`, `AfterModel`, `BeforeToolSelection` (filters tools offered to the model), `BeforeTool`, `AfterTool`, `PreCompress`, `Notification`; config in settings.json (project > user > system > extensions); command type only; exit 0 + JSON `{"decision":"deny"}` or exit 2 blocks; sanitised env includes `CLAUDE_PROJECT_DIR` alias for compatibility with Claude Code hooks; `/hooks` panel. — [Gemini hooks](https://geminicli.com/docs/hooks/)
- Subagents (marked preview): built-in `codebase_investigator`, `cli_help`, `generalist`, `browser_agent` (disabled by default, Chrome 144+, accessibility-tree driven, `allowedDomains`, form filling always confirmed); custom agents are Markdown files with YAML frontmatter in `.gemini/agents/*.md` (fields `name`, `description`, `kind: local|remote`, `tools` with wildcards, inline `mcpServers`, `model`, `temperature`, `max_turns` 30, `timeout_mins` 10); `@agent_name` forces delegation; separate context windows; subagents cannot call subagents; remote subagents over A2A; policy rules can target a subagent. — [Subagents](https://geminicli.com/docs/core/subagents/)
- MCP: servers in `~/.gemini/settings.json`; `/mcp list|auth|reload|enable|disable|desc|schema`; MCP resource tools. — [README](https://github.com/google-gemini/gemini-cli), [Commands](https://geminicli.com/docs/reference/commands/)
- In Antigravity CLI MCP config moves to `mcp_config.json` and remote servers use `serverUrl` (silent failure risk if `url` is kept). — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)

### Inferences
- Table stakes: MCP, SKILL.md skills, command hooks with JSON stdin and exit-2 blocking, subagents with separate contexts, project-scoped agent definition files. Gemini's hooks even alias `CLAUDE_PROJECT_DIR`, and Codex's hook matcher names (`Bash`, `Edit`, `Write`) mimic Claude Code's, so hook scripts are becoming portable.
- Distinctive: Codex hooks `PermissionRequest` (programmatic approval) and hash-based trust; Codex subagents are surfaced as navigable threads; Gemini `BeforeToolSelection` hook and the `browser_agent` subagent; Gemini extensions include policy bundles.

### Gaps
- Codex plugin manifest format and Gemini `gemini-extension.json` schema not retrieved.
- Codex MCP config syntax page was not fetched (only changelog mentions).

---

## 5. Orchestration (cloud tasks, parallel agents, worktrees, review bots, headless, SDKs, embedding protocols)

### Takeaway
Codex has the broadest orchestration surface: Codex cloud (isolated hosted environments, started from web, mobile, IDE, or GitHub comments), desktop-app worktrees and automations, a GitHub review bot (`@codex review`), `codex exec` and an official GitHub Action, a TypeScript SDK, and a JSON-RPC App Server used by its own IDE extension. Gemini CLI has headless JSON/stream-JSON output, a GitHub Action and ACP; asynchronous cloud work lived in Jules, which is closing.

### Cited Findings
**Codex**
- Cloud: tasks run on OpenAI-managed computers in a published environment (repos, tools, dependencies, access settings); each task has an isolated workspace; tasks can be started from desktop, web or mobile and continued across devices; VM state recoverable up to 7 days; environments became reusable at DevDay 2026. Code Review, Security Review and Linear/GitHub flows still ran on "Codex Cloud (Legacy)" during the transition. — [Using Codex cloud (Help Center)](https://help.openai.com/en/articles/20001545-using-codex-cloud), [What's new](https://learn.chatgpt.com/codex/whats-new), search summary of [GitHub integration](https://developers.openai.com/codex/integrations/github.md)
- GitHub: `@codex review` on a PR posts a standard GitHub review focused on P0/P1 issues; automatic review per repo; review guidance in a `## Code Review Rules` section of AGENTS.md (nested files apply to the files they cover); `@codex security review` (research preview). A comment `@codex <other>` starts a cloud task using the PR as context (per search summary of the docs; the fetched page did not repeat this). — [GitHub integration](https://learn.chatgpt.com/docs/third-party/github.md), [search summary](https://developers.openai.com/codex/integrations/github.md)
- Other integrations listed: GitLab (beta), Slack, Linear. — [Codex docs home](https://learn.chatgpt.com/docs)
- Desktop app: parallel threads across projects, per-chat worktrees (created detached-HEAD under `$CODEX_HOME/worktrees`, uncommitted changes carried over, handoff of chat plus code between Local and Worktree, `.worktreeinclude` copies ignored files like `.env`, keeps 15 most recent managed worktrees, snapshots before deletion), automations (scheduled tasks on dedicated background worktrees), a review pane (scope: uncommitted, branch, last turn; inline comments on diff lines), agent command center. CLI has `/worktree`, `/agents`, `/app` (continue in the desktop app). — [Worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees), [Review pane](https://developers.openai.com/codex/app/review.md) (via search summary), [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- Headless: `codex exec` (resume subcommand, `--skip-git-repo-check`, `CODEX_API_KEY`); `codex review`; `codex exec --remote <ADDR>` runs against an existing app server (0.171.0); official `openai/codex-action` GitHub Action starts a proxy so the API key is not exposed to repo code. Documented CI auto-fix flow: run Codex on failure, save patch artifact, separate job opens the PR. — [Non-interactive mode (search summary)](https://developers.openai.com/codex/noninteractive.md), [Changelog](https://learn.chatgpt.com/docs/changelog), [Codex docs home](https://learn.chatgpt.com/docs)
- App Server: JSON-RPC 2.0 (without the `jsonrpc` field) over stdio (default, JSONL), experimental WebSocket (capability-token or signed-bearer auth) or Unix socket. Primitives: Thread, Turn, Item. Methods: `thread/start|resume|fork|list|read|archive|delete`, `turn/start|steer|interrupt`, `command/exec`, `fs/*`, `model/list`, `config/read`, `skills/list`; streamed `item/*` notifications; server-initiated approval requests (`item/commandExecution/requestApproval`, `item/fileChange/requestApproval`) with decisions `accept`, `acceptForSession`, `decline`, `cancel`; `generate-ts` and `generate-json-schema` produce typed bindings. Powers the VS Code extension; OpenAI recommends the SDK for CI/automation. — [App Server docs](https://learn.chatgpt.com/docs/app-server.md)
- SDK: a TypeScript SDK exists (CODEX_API_KEY auth noted in non-interactive docs); API details not retrieved. — [Non-interactive mode (search summary)](https://developers.openai.com/codex/noninteractive.md)

**Gemini CLI and Google agents**
- Headless: `-p`, non-TTY auto-detection, `--output-format json` (response, stats, error) and `stream-json` (JSONL events: init, message, tool_use, tool_result, error, result); exit codes 0, 1, 42 (input error), 53 (turn limit). — [Headless mode](https://geminicli.com/docs/cli/headless/)
- ACP: `gemini --acp` runs the agent as a JSON-RPC 2.0 server over stdio for IDEs (Zed, JetBrains via the ACP Agent Registry); methods `initialize`, `authenticate`, `newSession`, `loadSession`, `prompt`, `cancel`, `setSessionMode` (approval level), `unstable_setSessionModel`; the agent reads/writes files through the client's file-system proxy; the client can supply an MCP server. v0.73 adds ACP session close. — [ACP mode](https://geminicli.com/docs/cli/acp-mode/), [Releases](https://github.com/google-gemini/gemini-cli/releases)
- GitHub: `/setup-github` sets up GitHub Actions for issue triage and PR review; the README points to `google-github-actions/run-gemini-cli`; Code Assist for GitHub (the PR review app) stopped taking new installs on 2026-06-18. An `a2a-server` package also exists (bearer auth fix in 0.72.0). — [Commands](https://geminicli.com/docs/reference/commands/), [Google blog](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/), [Releases](https://github.com/google-gemini/gemini-cli/releases), [search result](https://github.com/google-gemini/gemini-cli)
- Jules (closing): asynchronous agent on a cloud VM that clones the repo, installs dependencies, proposes a plan you approve before changes; reads AGENTS.md; GitHub integration; 2026 additions: scheduled tasks (launched 2025-12-10; edit/pause/resume 2026-01-26), Planning Critic (secondary agent reviews plans that run without approval; 9.5% fewer task failures per Google), REST API repoless sessions and patch downloads, MCP (Linear, Stitch, Neon, Tinybird, Context7, Supabase; Feb 2), CI Fixer (Feb 19), choose commit authorship; Jules Tools CLI. — [Jules docs](https://jules.google/docs), [Jules changelog](https://jules.google/docs/changelog)
- Antigravity: four surfaces: desktop app (Projects, role-based layouts, local or isolated Git worktree), CLI `agy`, IDE extensions (VS Code, JetBrains, Android Studio, Visual Studio, Zed, Xcode, Eclipse) plus a standalone IDE, and a Python SDK (`google-antigravity`, `LocalAgentConfig`, `agent.chat()`). CLI commands `/plan`, `/grill-me` (agent interviews you first), `/goal` (autonomous until done), `/boost`, `/swarm`, `/teamwork`, `/run-workflow`, `/browser`, `/agents`; modes `auto`, `plan`, `default`, `accept-edits`; `-p` for one-off prompts; `/diff`; Ctrl+R artifact review. — [Antigravity getting started](https://antigravity.google/docs/getting-started)

### Inferences
- The App Server is the one design here directly relevant to an editor that embeds a harness: a thread/turn/item protocol, server-initiated approval requests the client must answer, typed schema generation, and both stdio and socket transports. ACP is the vendor-neutral analogue (Gemini speaks it; Codex does not appear to, in the docs I read).
- The `.worktreeinclude` and handoff designs address a real problem of worktrees (ignored `.env` files and a branch only being checkable in one place).

### Gaps
- Codex "best of N" cloud runs: not found.
- Codex TypeScript SDK API surface not retrieved.
- Whether Codex speaks ACP: not found either way.

---

## 6. Session features (checkpoints/undo, plan and to-do tools, transcripts, model and reasoning switching)

### Takeaway
Gemini CLI has real checkpoint/rewind of both files and conversation (shadow git repo, `/restore`, `/rewind`). Codex does not snapshot files in the CLI (it relies on git, advising Git checkpoints in the IDE docs), but has `/diff`, `/fork`, a plan mode, goals and a worktree snapshot on cleanup.

### Cited Findings
**Codex**
- Plan: `update_plan` tool in the loop; `/plan` switches to a plan mode. — [OpenAI agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/), [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- `/model` selects model and reasoning effort; `/fast` toggles the Fast service tier; subagent model/effort can be set per agent. Models per changelog: GPT-6.2 Sol (default), Astra (hardest tasks), plus Terra, Luna, Sol Ultrafast for Pro tiers. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [Changelog](https://learn.chatgpt.com/docs/changelog), [What's new](https://learn.chatgpt.com/codex/whats-new)
- `/diff` shows git changes including untracked files; `/review` reviews the working tree; `/status` shows model, approval policy, writable roots, token usage; `/usage`; `/export` Markdown; `/undo` is not in the current slash command list I fetched. The IDE doc recommends making Git checkpoints before and after a task to be able to revert. — [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md), [IDE extension](https://learn.chatgpt.com/docs/codex/ide)
- Steering: App Server `turn/steer` adds input to an active turn; follow-ups can be queued; drafts and queued follow-ups survive session switches (0.171.0). — [App Server](https://learn.chatgpt.com/docs/app-server.md), [Changelog](https://learn.chatgpt.com/docs/changelog)
- Transcripts are saved under `~/.codex/sessions`; hooks receive `transcript_path`. — [Auto-review doc](https://learn.chatgpt.com/docs/sandboxing/auto-review.md), [Codex hooks](https://learn.chatgpt.com/docs/hooks.md)

**Gemini CLI**
- Checkpointing (off by default; `general.checkpointing.enabled`): before an approved file-modifying tool runs, commits a snapshot to a shadow git repo at `~/.gemini/history/<project_hash>` (project's own git untouched) and stores conversation and the pending tool call as JSON; `/restore` lists, `/restore <id>` reverts files, restores the conversation, and re-proposes the tool call. — [Checkpointing](https://geminicli.com/docs/cli/checkpointing/)
- `/rewind` (Esc twice) reverts chat and/or files; `/resume` with tagged checkpoints. — [Commands](https://geminicli.com/docs/reference/commands/)
- Plan Mode (preview): read-only; enter with `/plan`, Shift+Tab, `--approval-mode=plan` or `enter_plan_mode`; only `.md` writes in a plans directory (default `~/.gemini/tmp/<project>/<session>/plans/`); research subagents run; the plan is a Markdown file you can edit externally (Ctrl+X) before approving, which exits plan mode and starts implementation. — [Plan mode](https://geminicli.com/docs/cli/plan-mode/)
- To-dos: `write_todos` tool; experimental dependency-aware task tracker. `/stats` shows session/model/tools stats. `/model` sets the model. — [Tools](https://geminicli.com/docs/reference/tools/), [Commands](https://geminicli.com/docs/reference/commands/)

### Inferences
- A shadow-repo checkpoint tied to each mutating tool call (Gemini) is an editor-friendly undo mechanism that does not touch the user's git history; Codex leans on git plus worktrees instead.
- Gemini's plan-as-editable-file (open in your external editor, then approve) maps naturally onto an editor that is itself the external editor.

### Gaps
- Whether Codex has any per-turn file undo in the CLI: `/undo` absent from the list I fetched, but I did not read the complete CLI docs. Unverified.

---

## 7. Editor integration (context sharing and diffs)

### Takeaway
Codex's IDE extension (VS Code, Cursor, Windsurf, VS Code Insiders; Xcode and JetBrains have separate integrations) runs on the App Server and attaches open files and selection to the prompt. Gemini CLI uses a separate companion extension that connects the terminal CLI to the IDE and hijacks diff review into the IDE's native diff view; ACP is the alternative for Zed/JetBrains.

### Cited Findings
- Codex IDE: add open files, selections and recent chats to the composer; shows a summary and a focused diff of changed lines; keep edits and ask follow-ups in the same chat; delegate longer tasks to Codex web from the IDE; CLI `/ide` adds open files/selection context to the next prompt. — [Codex IDE extension](https://learn.chatgpt.com/docs/codex/ide), [Slash commands](https://learn.chatgpt.com/docs/cli/slash-commands.md)
- The App Server is "the interface that Codex uses to power rich clients, such as the Codex VS Code extension". — [App Server](https://learn.chatgpt.com/docs/app-server.md)
- Gemini CLI Companion (VS Code and forks, including Antigravity): shares up to the 10 most recent local files, cursor position and up to 16 KB of selected text; proposed changes open in the IDE's native diff viewer (accept via checkmark, save, command, or "yes" in the CLI; "Allow for this session" auto-accepts and stops showing diffs); `/ide install|enable|disable|status`; CLI cwd must be inside the open workspace; connection via env vars `GEMINI_CLI_IDE_SERVER_PORT` and `GEMINI_CLI_IDE_WORKSPACE_PATH`; the IDE's trust signal takes top priority in folder trust. — [IDE integration](https://geminicli.com/docs/ide-integration/), [Trusted folders](https://geminicli.com/docs/cli/trusted-folders/)
- Antigravity IDE extensions put the agent in a side panel sharing context and customisations across VS Code, JetBrains, Android Studio, Visual Studio, Zed, Xcode and Eclipse. — [Antigravity getting started](https://antigravity.google/docs/getting-started)

### Inferences
- The two designs: Codex = editor extension is a UI client of an engine process over JSON-RPC; Gemini = terminal agent plus a thin extension that reports editor state and takes over diff approval. For Rig, the engine-over-RPC model already matches Codex's; the Gemini detail worth copying is that diff accept/reject happens in the editor's native diff view and editor trust state feeds the agent's trust decision.

### Gaps
- Codex IDE extension approval-mode and worktree details were not on the page fetched.

---

## 8. Antigravity and Jules: distinctive features

### Takeaway
Antigravity's distinctive ideas are agent-first orchestration (Agent Manager / multi-agent desktop app), verifiable "artifacts" (plans, diffs, screenshots, browser recordings) reviewed at milestones, and a browser subagent for UI testing. Jules's was asynchronous cloud execution with plan approval, and it is closing.

### Cited Findings
- Artifacts: structured deliverables (Markdown implementation plans, code diffs, architecture diagrams, images, browser recordings; also walkthroughs and screenshots pages exist) that let you review milestones rather than watch every tool call; inline text feedback on an artifact steers the agent before it edits local files; review policy controls pause points; CLI has a keyboard review panel and notifies when approval is needed; app can open interactive HTML widgets from `/generative_ui`. — [Antigravity artifacts](https://antigravity.google/docs/artifacts)
- Browser: `/browser` hands live UI testing, screenshots and web inspection to a browser subagent (built-in browser on personal accounts or Chrome). — [Antigravity getting started](https://antigravity.google/docs/getting-started)
- Parallel multi-agent: lead agent delegates to subagents (architect, coding, testing, documentation) with their own context windows, models, prompts and tools, shown side by side in the GUI; `.agents/` directory for subagents and skills; import of settings from Cursor, Windsurf, VS Code. (Single secondary source, announcement-based.) — [DEV: Antigravity 2.0 deep dive](https://dev.to/jangwook_kim_e31e7291ad98/google-io-2026-antigravity-20-deep-dive-gemini-cli-is-gone-the-agent-ide-war-has-begun-4hn8)
- Antigravity CLI modes: `auto` (workspace edits and sandboxed commands run without prompts), `plan`, `default`, `accept-edits`; SDK policies use `allow`, `deny`, `ask_user`. — [Antigravity getting started](https://antigravity.google/docs/getting-started)
- Jules: see Q5; distinctive: plan-then-approve gate, Planning Critic, scheduled tasks, CI Fixer, memories, repoless API sessions. — [Jules changelog](https://jules.google/docs/changelog), [Jules docs](https://jules.google/docs)

### Inferences
- "Artifacts" are the main novelty not found in Codex or Gemini CLI: persisted, reviewable intermediate documents with comment-based feedback. Codex's closest analogue is the app's review pane with inline diff comments; Gemini CLI's is the plan Markdown file.

### Gaps
- Agent Manager: I could not retrieve a primary doc page describing it (the docs-fetch described Projects and an agents panel but not an "Agent Manager" by name). The term is used in the original task brief; unverified in 2026 primary docs.
- Antigravity's sandbox/terminal policy details and weekly quota numbers not found.

---

## 9. What users and reviewers say: most valuable features and main weaknesses

### Takeaway
Reviews converge on: Codex = safe defaults, speed, GitHub/CI integration, strong review bot; Gemini CLI = free access and big context (until June 2026), now org-only; Antigravity = promising but closed with tight quotas. Evidence quality is mixed: these are mostly vendor-neutral blogs with conflicting benchmark numbers.

### Cited Findings
- Cross-tool roundup: Claude Code leads on code quality/multi-file depth, Codex on speed and safe defaults, Gemini CLI on free access and context size; many reviewers recommend using more than one tool. Codex weaknesses cited: needs the most manual corrections in one evaluation; edge cases slip; cloud latency. Gemini CLI weaknesses: weaker sandboxing, happy-path bias unless prompted for edge cases, better for read-heavy analysis. — [search summary of 2026 comparisons](https://wetheflywheel.com/en/comparisons/codex-vs-claude-code-vs-gemini-cli/), [daily.dev](https://daily.dev/blog/best-terminal-ai-coding-tools-claude-code-codex-cli-gemini-cli/); treat specific numbers (e.g. a "67% vs 25%" blind preference) as unverified.
- DeployHQ (updated Nov 2026): Codex strengths are safest defaults, a GitHub Action and tiered models; weaknesses: stale configs break after retired `untrusted`/`--full-auto`, heavier models burn plan limits faster. Gemini CLI: auditable open source, multiple sandbox backends, but organisation-focused and sandbox off by default. Antigravity CLI: closed, migration gotchas (MCP config key rename, skills directory move, headless needs cached credentials). — [DeployHQ](https://www.deployhq.com/blog/comparing-claude-code-openai-codex-and-google-gemini-cli-which-ai-coding-assistant-is-right-for-your-deployment-workflow)
- Codex user friction: a forum thread describes the agent first failing inside the sandbox, then asking to escalate, then being auto-approved; a GitHub issue reports read-only commands prompting on native Windows (v0.80.0). OpenAI's answer in docs is auto-review plus narrow `writable_roots` and prefix rules. — [OpenAI community forum](https://community.openai.com/t/how-do-you-guys-work-with-codex-in-auto-approval-mode/1380717), [Auto-review doc](https://learn.chatgpt.com/docs/sandboxing/auto-review.md)
- Antigravity/Gemini backlash: open-source loss, closed `agy`, weekly quota exhaustion, distrust of Google discontinuing products. — [The Register](https://www.theregister.com/ai-ml/2026/05/20/bye-bye-gemini-cli-google-nudges-devs-toward-antigravity/5243605), [DEV deep dive](https://dev.to/jangwook_kim_e31e7291ad98/google-io-2026-antigravity-20-deep-dive-gemini-cli-is-gone-the-agent-ide-war-has-begun-4hn8)
- Jules: Google never published usage figures; TechRadar notes strong competition from Codex, Claude Code and Copilot; Google's export instructions point users to "a CLI coding agent, such as Claude Code". — [TechRadar](https://techradar.com/pro/google-kills-off-jules-its-ai-coding-agent-which-promised-to-do-all-the-jobs-you-didnt-want-to), search result: [fourweekmba](https://fourweekmba.com/ai-google-shuts-jules-exit-guide-points-users-to-claude-code/)

### Inferences
- Features that users value and that look portable into an editor-built harness: sandbox-by-default with a boundary-only approval model; hooks/policies; checkpoint/rewind; AGENTS.md and skills; headless/JSON output and an RPC protocol; plan mode with an editable plan file; subagents with isolated context; review of diffs in the editor.
- Features that look expensive or out of scope for an editor: cloud environments, GitHub review bots, desktop-app worktree management, computer use/browser agents, voice, memories from screen context.

### Gaps
- No Hacker News, Simon Willison, Latent Space or Pragmatic Engineer pieces were retrieved (the search returned none for Codex complaints; I did not run targeted searches for those outlets). Reviewer evidence is therefore thinner than the brief asked for.
- Independent quantification of Codex sandbox friction is absent; only anecdotes.
- Quality benchmarks between harnesses conflict between blogs and are not reproduced here.
