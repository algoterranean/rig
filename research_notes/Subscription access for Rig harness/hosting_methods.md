# Hosting methods for vendor coding agents (state at 2026-12-03)

Scope: how editors and tools host Claude Code, Codex, Gemini CLI and Antigravity CLI so users keep their vendor subscriptions, and what each hosting method gives up. Terms-of-service questions belong to other researchers; where a finding touches billing or login policy it is recorded only because it changes which method is viable.

Method labels used below: (A) terminal hosting of the interactive CLI; (B) ACP; (C) vendor embedding protocol (Codex App Server, Claude Agent SDK / `claude -p` stream-JSON, VS Code AHP).

## 1. ACP in December 2026: version, scope, SDKs, what is unstable

### Takeaway
ACP has a stable v1 and a v2 in Preview (not frozen; no stable date). v1 covers the whole surface the editor cares about (prompt turns, streamed updates, permission requests, client fs/terminal methods, MCP passing, modes, slash commands, load/resume/list, auth methods). v2 is a breaking revision that removes the client `fs/*` and `terminal/*` methods in favour of MCP servers exposed by the client. A Python SDK exists (`agent-client-protocol`), but its v2 support lags.

### Cited Findings
- ACP standardises editor-to-agent communication like LSP; local agents are subprocesses speaking JSON-RPC over stdio; "full support for remote agents is a work in progress". — [ACP introduction](https://agentclientprotocol.com/overview/introduction)
- The docs site carries both "Protocol v1 (stable)" and "Protocol v2 (Preview)"; v2 moved from Draft to Preview. — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt); [ACP v2 preview announcement](https://agentclientprotocol.com/announcements/acp-v2-preview.md)
- v1 agent methods: `initialize`, `authenticate`, `session/new`, `session/prompt` (baseline); optional `session/load` (needs `loadSession`), `logout`, `session/set_mode`; notification `session/cancel`. Client methods: `session/request_permission` (baseline); optional `fs/read_text_file`, `fs/write_text_file`, `terminal/create|output|release|wait_for_exit|kill`, `elicitation/create`; notification `session/update`. — [ACP v1 overview](https://agentclientprotocol.com/protocol/v1/overview.md)
- `session/update` carries message chunks (agent, user, thought), tool calls and updates, plans, available-commands updates, mode changes, user-facing notices, context compactions, subagent sessions. — [ACP v1 overview](https://agentclientprotocol.com/protocol/v1/overview.md)
- `session/new` takes `cwd` and `mcpServers` (stdio required for all agents; HTTP and SSE gated by `mcpCapabilities`), optional `additionalDirectories` and `systemPrompt` when advertised. `session/load` replays full history via `session/update`; `session/resume` reconnects without replay (needs `sessionCapabilities.resume`). — [ACP v1 session setup](https://agentclientprotocol.com/protocol/v1/session-setup.md)
- Session list, session delete, session close, session resume, logout, elicitation, request cancellation, subagent sessions, session usage updates (token/cost), config options (model category, boolean, speed category), additional workspace roots, client-provided system prompts, session compaction and plan operations all have "stabilized" announcements. — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt)
- Still RFD / not stable as of the index: forking sessions, proxy chains, MCP-over-ACP, configurable LLM providers, streamable HTTP/WebSocket transport, end-turn token usage, session status, client-set titles, archive/unarchive, prompt suggestions, agent skills, session cursors, message update details. — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt)
- Authentication: agent lists `authMethods` in `initialize`; default type `agent` means the client calls `authenticate` with the `methodId` and the agent handles login itself; type `terminal` (stabilised; needs `clientCapabilities.auth.terminal`) tells the client to launch the agent program interactively with given `args`/`env`, wait for exit code 0, then reconnect and re-initialize. ACP defines no in-band success signal for terminal login. `logout` is gated by `agentCapabilities.auth.logout`. Behaviour of running sessions after logout is undefined. — [ACP v1 authentication](https://agentclientprotocol.com/protocol/v1/authentication.md)
- v2 Preview changes: `session/prompt` returns a `messageId` and the agent may hold (queue) a prompt instead of rejecting while busy; `state_update` carries a `background` list of running terminals, tool calls and subagents; child (subagent) sessions are baseline and every v2 client must handle them; `replay_complete` and `idempotencyKey` for reconnection; JSON-RPC batches and null ids removed. Claude and Codex adapters serve v2 alongside v1. Remote transports and steering/queueing of prompts are not in the Preview. No date to stable; "not frozen". — [ACP v2 preview announcement](https://agentclientprotocol.com/announcements/acp-v2-preview.md)
- v2 removes `fs/read_text_file`, `fs/write_text_file`, all `terminal/*` methods and the `clientCapabilities.fs` / `terminal` capabilities (revision 2026-11-20, Preview). Rationale given: few non-IDE clients could offer them, IDE support was mixed, agents mostly used their own implementations, agents move to their own sandboxing, and clients needing specialised tools can expose an MCP server to the agent instead. `capabilities.auth.terminal` is kept. — [RFD: v2 client filesystem and terminal capabilities](https://agentclientprotocol.com/rfds/v2/client-filesystem-terminal-capabilities.md)
- The v2 docs index has no Session Modes page (v1 only); modes are a v1 page and v2 leans on session config options. (The index shows this; whether modes are formally removed was not confirmed.) — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt); [ACP v2 preview announcement](https://agentclientprotocol.com/announcements/acp-v2-preview.md)
- SDK pages exist for Kotlin, Java, Python, Rust, TypeScript, plus community and testing pages; Rust and TypeScript SDKs reached 1.0. — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt)
- Python SDK: package `agent-client-protocol` (pip/uv), repo `agentclientprotocol/python-sdk`; Pydantic models, async base classes, JSON-RPC plumbing; supports both agent and client sides; examples include agents, clients and Gemini CLI bridges. The page gives no version or maintainer. — [ACP Python library page](https://agentclientprotocol.com/libraries/python.md)
- On v2: Rust SDK has v2 behind `unstable_protocol_v2`; TypeScript under `@agentclientprotocol/sdk/experimental/v2`; "Kotlin and Python: Both have v2 APIs, but they are not yet on the latest schema." — [ACP v2 preview announcement](https://agentclientprotocol.com/announcements/acp-v2-preview.md)
- ACP governance: a lead maintainer announcement (Sergey Ignatov) and working groups exist; Zed and JetBrains co-built v2. — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt); [AlphaSignal on ACP v2 (secondary)](https://alphasignal.ai/news/zed-and-jetbrains-rebuild-acp-v2-so-coding-agents-never-block-your-work)
- Registry: "ACP Registry is stabilized"; Zed calls it "the primary way to install common External Agents". — [ACP llms.txt index](https://agentclientprotocol.com/llms.txt); [Zed external agents docs](https://zed.dev/docs/ai/external-agents)

### Inferences
- A Python engine can be an ACP client with the official Python SDK, but should treat v1 as the target and expect the SDK to trail the schema; the schema is JSON and the transport is stdio JSON-RPC, so a hand-rolled client is also small.
- Because v2 deletes client `fs/*` and `terminal/*`, a host that relies on them for buffer-aware edits will be building on something being removed. The v2 replacement path for "host-owned tools" is an MCP server the client passes in `session/new`.
- Steering and queued prompts are not in v2 Preview, so they remain adapter extensions (see section 2).

### Gaps
- Exact current v1 minor/protocol version number and the Python SDK's release number were not stated on the fetched pages.
- Whether ACP v2 formally removes session modes was not confirmed.
- Per-method stability labels inside v1 (e.g. whether `session/set_mode`, `fs/*` are called stable) were not shown on the overview page.

## 2. ACP adapters and native support per vendor agent

### Takeaway
Claude and Codex go through adapters under the `agentclientprotocol` GitHub org (`claude-agent-acp`, built on the Claude Agent SDK; `codex-acp`, moved from zed-industries and now on the Codex App Server). Gemini CLI has native `--acp`, but Google moved consumer users to Antigravity CLI, which has an official `agy acp` (protocol v1, stdio). All four use the vendor's own login. Steering, checkpoints, history and token display depend on the agent, not the editor.

### Cited Findings
- ACP agents page: Claude = adapter (`claude-agent-acp`), Codex CLI = adapter (`codex-acp`), Gemini CLI = native (`gemini --acp`), Copilot CLI = native (`copilot --acp --stdio`, public preview); Antigravity is not listed on that page. — [ACP agents](https://agentclientprotocol.com/get-started/agents.md)
- `claude-agent-acp` lives in the `agentclientprotocol` org (Apache-2.0, npm `@agentclientprotocol/claude-agent-acp`). It supports @-mentions, images, tool calls with permission requests, file-change diffs, "following", edit review, TODO lists, nested subagent transcripts, interactive/background terminals, custom slash commands, client MCP servers including MCP-over-ACP, `/mcp` and `/plugin` management, prompt suggestions. "Steering is v1 only." It serves v1 and v2; v2 is Preview. Needs a CLI of 2.1.328+ if `CLAUDE_CODE_EXECUTABLE` is set. — [claude-agent-acp README](https://github.com/agentclientprotocol/claude-agent-acp)
- Claude adapter auth in Zed: run `/login` in a thread and authenticate with an API key or Claude Code login "where supported"; "Claude Agent owns its own authentication and billing"; a Zed-side Anthropic key does not configure it. — [Zed external agents](https://zed.dev/docs/ai/external-agents)
- agent-shell lists Claude login (default), API key, or an OAuth token from `claude setup-token`; for Claude the subscription is used by logging in with the Claude CLI outside Emacs at least once. — [agent-shell README](https://github.com/xenodium/agent-shell)
- `codex-acp`: original repo `zed-industries/codex-acp` is archived and says development moved to `agentclientprotocol/codex-acp` (`@agentclientprotocol/codex-acp`), "built on the new Codex App Server"; the old one wrapped the Codex CLI. Auth: ChatGPT login (paid plan; not available in remote projects), `CODEX_API_KEY`, `OPENAI_API_KEY`. Features: @-mentions, images, tool calls with permissions, following, edit review, TODOs, slash commands `/review`, `/review-branch`, `/review-commit`, `/init`, `/compact`, `/logout`, client MCP servers. — [zed-industries/codex-acp README](https://github.com/zed-industries/codex-acp)
- Gemini CLI via Zed: may prompt for Google login, Vertex AI or another flow; uses `GEMINI_API_KEY`/`GOOGLE_AI_API_KEY` if in the environment, else Zed passes its Google AI provider key. — [Zed external agents](https://zed.dev/docs/ai/external-agents)
- Google announced (2026-05-19) the transition of Gemini CLI to Antigravity CLI. On 2026-06-18 Gemini CLI and Gemini Code Assist IDE extensions stopped serving Google AI Pro/Ultra, free Code Assist for individuals and consumer GitHub users; enterprise Standard/Enterprise licences unchanged; Gemini CLI stays usable with paid Gemini / Gemini Enterprise Agent Platform API keys. No 1:1 feature parity at launch; skills, hooks, subagents and extensions (now "plugins") carried over. The post does not describe Antigravity auth, ACP, or third-party use. — [Google Developers Blog](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- Antigravity CLI ACP: `agy acp` starts an ACP server over stdio (JSON-RPC) for Zed, JetBrains IDEs, Android Studio and Xcode; ACP protocol version 1; resume supported without replaying history; sign in via an interactive `agy` session or `agy acp --login`; credentials are cached and reused; "the agent, its tools, your sign-in, and your settings come from Antigravity CLI". Per a third-party release roundup, v1.5.0 (2026-11-04) added running the CLI as an editor agent over ACP (secondary). — [Antigravity ACP docs](https://antigravity.google/docs/cli/acp.md); [search result summary of the ACP page and release roundup](https://www.havoptic.com/releases/antigravity-cli/2026/11)
- A June 2026 Google forum thread complained of no ACP support in Antigravity CLI; the docs have since changed. — [Google AI forum thread](https://discuss.ai.google.dev/t/ux-issues-and-lack-of-acp-support-in-antigravity-cli/169445)
- Unofficial `agy` ACP bridges exist (PTY-wrapping `agy`); one author asked Google (2026-07-23) whether this is ToS-compliant. A reply dated 2026-09-16 from a forum user (Google affiliation not shown) said local single-user wrapping of the unmodified `agy` under the user's own login is acceptable if tokens are not extracted or forwarded, reading local conversation databases read-only is "permissible" but the schema can change without notice, and Google's own ACP server is "the officially supported path". — [Google AI forum thread](https://discuss.ai.google.dev/t/clarification-request-is-local-ipc-pty-wrapping-of-agy-cli-for-open-standard-editor-bridges-e-g-acp-tos-compliant/175905)
- Zed's page on what depends on the agent: "Restoring threads from history, token usage display, and similar features depend on the agent integration." "Steering is only available for the Zed Agent, since Zed can't detect turn boundaries for external agents." Zed Agent profiles and Skills do not apply to external agents; Zed MCP servers "may be forwarded over ACP"; model, mode, thinking effort and Fast Mode toggles appear when the agent offers them. — [Zed agent panel docs](https://zed.dev/docs/ai/agent-panel.md); [Zed external agents](https://zed.dev/docs/ai/external-agents)
- Steering in practice is an adapter extension: agent-shell says steering "is an ACP extension. Only the Claude and Codex packages implement it; other agents queue prompts instead", and it "is not additive" (an interrupting agent may drop what it was doing). A Block/Goose PR describes both adapters shipping `_session/steering` and advertising `_meta.steering.supported` (search-result summary). — [agent-shell README](https://github.com/xenodium/agent-shell); [block/buzz PR 3007](https://github.com/block/buzz/pull/3007)
- Checkpoints/rewind: an ACP proposal for `session/rewind` behind an `unstable_session_rewind` flag cites Zed issues about missing rewind; this is a proposal, not shipped behaviour (search-result summary). — [agentclientprotocol PR 1214](https://gh.hhj520.top/agentclientprotocol/agent-client-protocol/pull/1214/files)
- Zed rebuilt its Claude integration on ACP v2 because the earlier beta broke when Claude ran subagents or background shell commands (v1 end_turn made output look frozen); secondary write-up only. — [AlphaSignal](https://alphasignal.ai/news/zed-and-jetbrains-rebuild-acp-v2-so-coding-agents-never-block-your-work)

### Inferences
- For all three vendors an ACP client gets the vendor's own login (the host never sees credentials), but only through whatever login methods the adapter advertises; Codex ChatGPT login does not work in remote projects.
- Checkpoints/rewind, native steering and cost display are not reliably available over ACP and need either adapter extensions (`_meta`) or fall back to the vendor's TUI.

### Gaps
- Antigravity ACP feature coverage (permissions, modes, slash commands, MCP passing) and whether it needs a Google AI Pro/Ultra plan: the overview page did not say; the fuller guide at `antigravity.google/docs/ide/extensions/acp` was not fetched.
- claude-agent-acp's exact support for `session/list`/resume in each version and its handling of `/rewind`: not found.
- Antigravity auth and subscription requirements are not stated in Google's transition post.

## 3. Zed: external agents, Terminal Threads, and the Anthropic billing change

### Takeaway
Zed offers two parallel paths: ACP "External Agents" (richer editor integration: edit review, following, permission UI) and Terminal Threads (any CLI in a terminal-backed thread in the Threads Sidebar; only titles, bell notifications and lifecycle are integrated). Zed built Terminal Threads (2026-05-20) partly because Anthropic announced it would bill Agent SDK/ACP use from a separate credit pool; that change was paused on 2026-06-15/16 and, per the latest documentation I found, has not taken effect.

### Cited Findings
- Zed External Agents: Claude Agent, Codex, Gemini CLI, OpenCode, Copilot, Cursor, Pi, Poolside; ACP Registry is the main install path; extension-provided agents are deprecated; each agent owns its login and billing; "Zed does not charge for External Agents"; `dev: open acp logs` for debugging. — [Zed external agents](https://zed.dev/docs/ai/external-agents)
- Terminal Threads: launched 2026-05-20; "+" in the Agent Panel toolbar, choose Terminal; each thread appears in the Threads Sidebar scoped to the project/worktree. Zed's stated reason: "Zed should work with the tools developers already use, not only the ones that speak ACP"; the terminal pane was not built to manage parallel agent sessions. Zed says ACP agents "still offer tighter integration with Zed's editing and review workflows" and ACP remains "the best way to bring external agents into your Zed workflow". — [Zed blog: Terminal Threads](https://zed.dev/blog/terminal-threads)
- What Zed keeps in a Terminal Thread: sidebar entry, title tracking the running process (and CLI-sent titles, e.g. Codex via `tui.terminal_title`), bell-triggered notification/sound (same `agent.notify_when_agent_waiting` and `agent.play_sound_when_agent_done` settings), `agent.terminal_init_command`, keyboard navigation. Setup notes: Claude Code needs `preferredNotifChannel: "terminal_bell"`; Amp `AMP_FORCE_BEL=1`; OpenCode and Pi need a plugin/extension writing a bell. — [Zed terminal threads docs](https://zed.dev/docs/ai/terminal-threads)
- What the CLI keeps: authentication, model/provider, subscriptions, tool config, skills, MCP. Zed Agent profiles, tool permissions, Skills and MCP settings do not apply. Terminal Threads are closed, not archived, and "do not go to Thread History". Notifications depend on the CLI emitting a bell/title; under tmux, bells may not reach the outer terminal. Docs say Terminal Threads are "best suited to tools without ACP integration". — [Zed terminal threads docs](https://zed.dev/docs/ai/terminal-threads)
- Billing: Zed's 2026-05-14 post said Anthropic would split subscription billing from 2026-06-15, with ACP/`claude -p`/Agent SDK usage moved to a monthly Agent SDK credit ($20 Pro, $100 Max 5x, $200 Max 20x); the terminal `claude` CLI would stay on subscription limits. The terminal-threads post said Terminal Threads were "now the only way to keep using Claude Code in Zed with your existing Claude subscription". — [Zed blog: Anthropic subscription changes](https://zed.dev/blog/anthropic-subscription-changes); [Zed blog: Terminal Threads](https://zed.dev/blog/terminal-threads)
- Update banner dated 2026-06-16 on Zed's post: Anthropic said the change "is not taking effect yet"; ACP usage, `claude -p`, the Claude Agent SDK and third-party Agent-SDK apps "continue to work with Claude subscriptions exactly as they did before"; Anthropic will give advance notice. — [Zed blog: Anthropic subscription changes](https://zed.dev/blog/anthropic-subscription-changes); consistent with [AgentConn timeline](https://agentconn.com/blog/anthropic-agent-sdk-credit-walkback-claude-p-saved-2026/)
- Later state: a Koromo guide checked 2026-11-19, summarising Anthropic's help article, says runs signed in with a Claude plan still draw from plan limits ("For now, nothing has changed"), and that from 2026-10-07 Max/Ultra/Team get monthly API credits usable by `claude -p`/Agent SDK only with a linked Console API key; the page does not mention ACP. Startup Fortune corroborates the Oct 7 credits and that SDK/`-p` still count against plan limits. Neither was checked against Anthropic's own page. — [Koromo](https://koromo.io/en/blog/claude-agent-sdk-credit-guide/); [Startup Fortune](https://startupfortune.com/anthropic-quietly-separates-claude-agent-sdk-usage-from-subscription-limits/)
- The claude-agent-acp maintainer said on 2026-05-16 that Zed-via-ACP use counted against the credit; on 2026-06-16 a commenter noted Anthropic's support page said the change was not taking effect; issue closed 2026-09-23. — [claude-agent-acp issue 658](https://github.com/agentclientprotocol/claude-agent-acp/issues/658)
- Anthropic's own Agent SDK page: "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK. Use the API key authentication methods." Branding rules: "Claude Code" may not be used for SDK-built agents ("Claude Agent" is allowed). — [Claude Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Zed discussion #58338 (opened 2026-06-02) asks for Claude Code's terminal IDE integration (lockfile + local WebSocket MCP) in Zed so `claude` in a Terminal Thread sees selection/diagnostics and shows diffs in the editor. Linked PRs #58300 and #63337 were closed; #63337 reportedly "needs prior approval from the Anthropic team" (second-hand); no Zed staff reply visible; extension sandbox blocks the needed capabilities; one commenter reports Terminal Threads cause local edits to clobber each other (parallel threads, one working tree). — [Zed discussion 58338](https://github.com/zed-industries/zed/discussions/58338)

### Inferences
- Zed's own docs treat the terminal path as the safe path for Claude subscriptions and ACP as the richer path; Zed does not yet give terminal sessions diff/selection/diagnostics. That is the gap a new editor could fill by implementing the `ide` lockfile server (section 6).
- The Anthropic SDK-page statement about third-party claude.ai login and the Zed/adapter docs offering Claude login coexist unresolved in the sources; flag to the terms researchers.

### Gaps
- Anthropic's own help-centre page was not fetched; the Nov 2026 billing state is from secondary sources.
- Zed's original ACP v2 Claude-rebuild post was not found (only aggregators).
- Whether Zed's Terminal Threads detect "needs input" beyond bell/title: docs say no; not otherwise verified.

## 4. VS Code: Agent Host and Agent Host Protocol (AHP)

### Takeaway
VS Code runs agents in a separate Agent Host process spoken to over the open, MIT-described AHP (per press), with Copilot, Claude and Codex "harnesses". The Claude harness runs the Claude Agent SDK and bills via a Copilot subscription or an API key; VS Code's docs document no Claude Code subscription login. Codex works through the OpenAI extension or an experimental Agent Host integration (Copilot Pro+ or ChatGPT account). Non-Microsoft clients can implement AHP; reusing the Claude/Codex harness code is not documented.

### Cited Findings
- Agent Host is a separate process (local utility process or standalone server); rollout began with VS Code 1.129 (July 2026); the Aug 2026 blog formalised the architecture. — [VS Code Agent Host blog](https://code.visualstudio.com/blogs/2026/08/26/agent-host-architecture); [Help Net Security](https://www.helpnetsecurity.com/2026/07/16/vs-visual-studio-code-agent-host/)
- AHP: JSON-RPC, immutable state with pure reducers, "the host is the source of truth"; clients subscribe to URI-addressed channels (sessions, chats, terminals, changesets); missed actions or snapshot on reconnect; WebSocket for remote. Servers must implement root, session and chat channels; terminal, MCP, telemetry are optional. Repo `microsoft/agent-host-protocol`; libraries in Rust, TypeScript, Kotlin, Swift, .NET, Go. The article invites others to add AHP support to their editor or agent; no licence stated in the article. — [VS Code Agent Host docs](https://code.visualstudio.com/docs/agents/concepts/agent-host); [GitHub blog on AHP](https://blog.github.com/engineering/building-the-agent-host-protocol-for-sessions-that-continue-across-devices/)
- Claude harness: loads Anthropic's Claude Agent SDK; an adapter maps its sessions, tools, permissions and subagents into AHP; slash commands and hooks carry over; clients can approve tool calls; changes are modelled as generic "changesets". Each harness keeps its own SDK/loop/tools; harnesses do not share a hook schema. — [VS Code Agent Host blog](https://code.visualstudio.com/blogs/2026/08/26/agent-host-architecture); [Agent Host docs](https://code.visualstudio.com/docs/agents/concepts/agent-host)
- Claude harness login/billing per VS Code docs: a GitHub Copilot subscription (usage billed via Copilot) or BYOK (e.g. Claude API key); the page does not mention a Claude Code subscription. Supports Claude project configuration, current workspace or worktree, permission modes. Not available under some enterprise-managed settings. — [VS Code: choose an agent harness](https://code.visualstudio.com/docs/agents/run/agent-harnesses)
- Codex: either the OpenAI Codex extension (auth per extension) or the experimental Agent Host integration, which needs Copilot Pro+ or a ChatGPT account (free account sufficient); the Agents window still requires GitHub sign-in. Local harness deprecated, removed Feb 2027. — [VS Code: choose an agent harness](https://code.visualstudio.com/docs/agents/run/agent-harnesses)
- Client-contributed tools route back to that client, so it must stay connected; supported sessions and actions vary by client. — [Agent Host docs](https://code.visualstudio.com/docs/agents/concepts/agent-host)

### Inferences
- AHP is a viable embedding protocol only if Rig implements its own host or client; there is no documented way to get VS Code's Claude/Codex harnesses outside VS Code, and VS Code itself does not offer the "use my Claude Code subscription" path.
- Because the harnesses use SDKs (Claude Agent SDK) that sit under the same Anthropic login rule as section 3, AHP does not change the subscription position for Claude.

### Gaps
- AHP licence (press says MIT; GitHub blog and VS Code pages state none; repo not fetched).
- Whether VS Code's Claude harness can use a claude.ai login: not documented; not tested.
- Per-feature behaviour (checkpoints, edit review) for Claude/Codex under AHP: not documented.

## 5. JetBrains

### Takeaway
JetBrains AI Assistant has built-in Junie, Claude Agent, Codex and Copilot, plus external ACP agents (no JetBrains subscription needed). Billing follows the chosen auth method; only Codex (ChatGPT login) and Copilot offer provider-account OAuth; Claude Agent offers JetBrains AI, API key or Anthropic Console, not a Claude subscription login per the docs.

### Cited Findings
- Integrated agents (Junie, Claude Agent, Codex, GitHub Copilot) and external ACP agents; four auth methods: JetBrains AI subscription (Junie, Claude Agent, Codex), API key (BYOK), provider account OAuth (Codex ChatGPT login and Copilot), provider-specific (Claude Agent via Anthropic Console). "The selected method handles both request processing and billing." Provider-account activation enables the agent only in AI Chat. ACP agents do not need a JetBrains AI subscription. — [JetBrains AI Assistant: activate/install agents](https://www.jetbrains.com/help/ai-assistant/install-acp-agents.html)
- JetBrains' blog on ACP (Feb 2026) and the ACP Registry integration; Antigravity CLI docs name JetBrains IDEs, Android Studio and Xcode as `agy acp` clients. — [JetBrains blog (JA)](https://blog.jetbrains.com/ja/blog/2026/02/19/acp-agent-client-protocol-jetbrains-ide/); [Antigravity ACP docs](https://antigravity.google/docs/cli/acp.md)
- OpenAI's Codex App Server write-up names JetBrains IDEs and Xcode as third-party clients that wanted an "IDE-grade agent experience". — [OpenAI: Unlocking the Codex harness](https://openai.com/index/unlocking-the-codex-harness/)
- Claude Code also has its own JetBrains plugin using the terminal plus the IDE integration; details not fetched (the VS Code page does not cover JetBrains). — [Claude Code IDE docs](https://code.claude.com/docs/en/ide-integrations)

### Inferences
- JetBrains' built-in Claude Agent route is not a "use my Claude subscription" route; ACP is.

### Gaps
- Claude Code's JetBrains plugin feature set and ACP-in-JetBrains feature coverage were not retrieved.
- JetBrains Air and Central Console details only touched in search snippets.

## 6. Terminal-hosting integrations (method A)

### Takeaway
Terminal hosting keeps the vendor's own TUI, login, model/effort/plan modes, slash commands, skills, checkpoints, steering and subagents untouched. Integration is bolted on through (1) a local IDE server the CLI auto-discovers (Claude Code's `ide` lockfile+WebSocket MCP; Gemini CLI's companion spec), (2) hooks and transcript files for status, and (3) terminal bell/title. Editors get native diff review, selection and diagnostics from (1), notification from (2)/(3), and nothing structured about the conversation.

### Cited Findings
- Claude Code's VS Code extension runs a local MCP server named `ide` that the CLI connects to automatically: opens diffs in VS Code's diff viewer, reads the current selection for @-mentions, runs Jupyter cells; transport `ws://127.0.0.1` on a random port 10000-65535; auth token in `~/.claude/ide/<port>.lock` (0600), sent as `X-Claude-Code-Ide-Authorization`. Tools exposed to the model: `mcp__ide__getDiagnostics` and `mcp__ide__executeCode`. — [Claude Code VS Code docs](https://code.claude.com/docs/en/ide-integrations)
- Diffs: in manual mode a side-by-side diff with accept/reject for the whole file or per change (v2.1.275+); more than 100 changes opens without per-change buttons; if the user edits the proposed content "Claude is told that you modified it". Selection and open file are attached automatically; `@terminal:name` includes terminal output. — [Claude Code VS Code docs](https://code.claude.com/docs/en/ide-integrations)
- In the extension's native panel (not terminal), commands/skills are a subset; CLI-only: `!` bash shortcut; checkpoints exist in both; the `claude` CLI in the integrated terminal gives the full set. — [Claude Code VS Code docs](https://code.claude.com/docs/en/ide-integrations)
- claudecode.nvim (coder/claudecode.nvim, beta): WebSocket server on 127.0.0.1 plus lockfile in `~/.claude/ide/`; protocol "reverse-engineered from the official VS Code extension"; native Neovim diff (accept with `:w`, reject with `:q`; editable before accepting); real-time selection tracking; `:ClaudeCodeSend`/`Add`; terminal providers snacks/native/external/none. Caveats: auto-save plugins can accept diffs before review; a single Esc goes to Claude. — [claudecode.nvim README](https://github.com/coder/claudecode.nvim)
- claude-code-ide.el: Claude Code in vterm/eat/ghostel; per-instance MCP server on 127.0.0.1 with lockfile token; tells Claude the open file and region; diffs open in ediff (editable); Flycheck/Flymake diagnostics readable; exposes Emacs tools (xref, tree-sitter, imenu, project info, custom via `claude-code-ide-make-tool`); "early development"; terminal flicker/resize glitches; parallel instances share one working tree. — [claude-code-ide.el README](https://github.com/manzaltu/claude-code-ide.el)
- Gemini CLI companion spec: discovery file `gemini-ide-server-${PID}-${PORT}.json` under `os.tmpdir()/gemini/ide/` plus `GEMINI_CLI_IDE_SERVER_PORT`; local MCP-over-HTTP server with bearer token; tools `openDiff`/`closeDiff`; notifications `ide/contextUpdate` (open files up to 10, active file, cursor, selection capped 16KB, trust), `ide/diffAccepted` (with user's edits), `ide/diffRejected`. The spec page itself notes Gemini CLI was replaced by Antigravity CLI for unpaid-tier and Google One users on 2026-06-18. — [Gemini CLI IDE companion spec](https://geminicli.com/docs/ide-integration/ide-companion-spec/); [Gemini CLI IDE integration](https://geminicli.com/docs/ide-integration/)
- Claude Code hooks give external tools push-based status: `Notification` (matchers `permission_prompt`, `idle_prompt`, `elicitation_dialog`), `PermissionRequest`, `Stop`, `SessionStart/End`, `SubagentStart/Stop`, `PreToolUse`/`PostToolUse`; every event includes `session_id`, `cwd`, `transcript_path` (written asynchronously, may lag); `Stop` carries `last_assistant_message`. — [Claude Code hooks docs](https://code.claude.com/docs/en/hooks)
- Codex terminal title can show project, status, branch, model, task progress (`tui.terminal_title`); Zed uses it. — [Zed terminal threads docs](https://zed.dev/docs/ai/terminal-threads)
- Agent managers run CLIs in worktrees: Conductor (Mac app; Claude Code, Codex, Cursor, OpenCode; per-task branch, files, terminal, diff and review path; the guide page on subscription auth was not retrieved); Vibe Kanban (company shut down 2026-04-10, still open source Apache-2.0; each agent "must be installed and authenticated on your system"); Claude Squad (tmux plus git worktrees, TUI, AGPL-3.0); Crystal (one source marks deprecated); Emdash (runs CLI agents natively, 22-30+ providers by differing sources); Superset (desktop app, isolated worktrees, persistent terminal sessions, ELv2). — [Conductor docs](https://www.conductor.build/docs/); [Nimbalyst roundup](https://nimbalyst.com/blog/best-agent-management-tools-2026/); [Vibe Kanban docs mirror](https://docsearch.algolia.com/mcp/docs/repo/bloopai/vibe-kanban); [Emdash overview](https://www.morphllm.com/emdash-ai-coding-agent); [Superset vs Emdash](https://superset.sh/compare/superset-vs-emdash)
- Claude Code via ACP is not able to see terminal-only things, and vice versa: `claude` in a Zed terminal gets none of selection/diagnostics/diffs because Zed has no `ide` server. — [Zed discussion 58338](https://github.com/zed-industries/zed/discussions/58338)
- agent-shell (Emacs) is the counterpart on ACP: no terminal emulation; diff buffers with accept/reject, permission buttons, resume/fork, mode/model/effort switching, prompt queueing, steering (Claude and Codex packages only), MCP config, transcripts, devcontainer support. — [agent-shell README](https://github.com/xenodium/agent-shell)

### Inferences
- A terminal host that implements Claude's `ide` server and Gemini's companion spec gets native diff review, selection and diagnostics from two vendors with a few hundred lines each; Codex has no equivalent documented (not found), so Codex terminal hosting gets only bell/title and file-system watching.
- Status detection for Claude is best done by hooks (not parsing screen output); Codex and Antigravity equivalents were not established here. Antigravity states hooks carry over, which suggests a hook route exists but is unverified.
- The `ide` protocol is undocumented by Anthropic (reverse-engineered by claudecode.nvim) and one Zed PR was reportedly closed for lacking Anthropic approval, so it is a stability and policy risk rather than a spec.

### Gaps
- Conductor's agent guide (auth with existing subscriptions, checkpoints, limitations) was not retrieved.
- No Codex IDE-integration protocol for a terminal-run Codex TUI was found; the Codex VS Code extension uses App Server instead.
- Claude Code's JetBrains plugin details, and Antigravity CLI's IDE-companion or hook mechanics, were not retrieved.
- Notification behaviour in Neovim/Emacs plugins beyond what READMEs state was not verified.

## 7. Vendor embedding protocols (method C): Codex App Server, Claude Agent SDK / stream-JSON

### Takeaway
Codex App Server is the richest and most clearly sanctioned embedding path: it is what the VS Code extension, the desktop app, JetBrains and Xcode use, it handles "Sign in with ChatGPT", and it exposes steering, approvals, plan mode, skills, MCP, fork, review. For Claude the Agent SDK/`claude -p` gives the same loop as a library, but Anthropic's docs say third parties may not offer claude.ai login, and billing policy has been in flux.

### Cited Findings
- Codex App Server: bidirectional JSON-RPC (JSONL over stdio; WebSocket is "experimental and unsupported"); used by the VS Code extension, desktop app, web runtime and (planned) the TUI; JetBrains and Xcode are partners; clients exist in Go, Python, TypeScript, Swift, Kotlin; TypeScript/JSON Schema generated per installed version; OpenAI tried MCP first and found it hard for VS Code semantics. — [OpenAI: Unlocking the Codex harness](https://openai.com/index/unlocking-the-codex-harness/); [Codex App Server docs](https://learn.chatgpt.com/docs/app-server.md)
- API surface: `thread/start|resume|fork|list|read|archive|delete|compact/start|revert`, `turn/start` (with `model`, `effort`, `collaborationMode`, `outputSchema`), `turn/steer` (needs `expectedTurnId`), `turn/interrupt`; server requests `item/commandExecution/requestApproval` and `item/fileChange/requestApproval` (accept/acceptForSession/decline/cancel), `item/permissions/requestApproval`, `mcpServer/elicitation/request`; items include `fileChange`, `commandExecution`, `plan`, `reasoning`, `mcpToolCall`, `dynamicToolCall`; `fs/*` incl. `fs/watch`; `model/list` with reasoning efforts; `skills/*`; MCP management; `review/start`; `command/exec`. Experimental (opt-in `experimentalApi`): `process/*`, `dynamicTools` (host-implemented tools), `collaborationMode/list`, `tool/requestUserInput`, `permissions`. `thread/rollback` was removed. — [Codex App Server docs](https://learn.chatgpt.com/docs/app-server.md)
- Sign in with ChatGPT for third parties: a separate OpenAI doc explains configuring app-server with an OAuth access token "authorized for the user's ChatGPT plan" (Responses provider, `ACCESS_TOKEN` env, `clientInfo.name` matching an `agent_name_hint` from a registration flow). Eligibility criteria not stated on the page. — [OpenAI: Codex app-server token sharing](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server)
- Claude Agent SDK (Python/TypeScript) runs the Claude Code binary as a library: built-in tools, hooks, subagents, MCP, permissions, sessions (resume/fork), skills/commands/plugins; `claude -p --output-format json` for other languages. — [Claude Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Auth restriction on that page: no third-party claude.ai login or rate limits "unless previously approved"; use API keys. — [Claude Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Billing state: see section 3 (paused change; Oct 7 API credits; plan limits still apply per secondary sources).

### Inferences
- For Codex, App Server (or codex-acp, which now wraps it) gives the host nearly everything on the feature list; the ChatGPT-token path appears to be an OpenAI-sanctioned program for third-party apps, but eligibility is not shown.
- For Claude, SDK embedding and ACP both run through the Agent SDK path, so they share the same billing/login exposure; only the terminal path is outside it.

### Gaps
- `account/login/start`, rate-limit methods and dynamic-tool details fell in the unread tail of the App Server page.
- Gemini/Antigravity have no documented embedding protocol other than ACP and headless/print mode (not investigated); `agy --print` mentioned only as a forum thread title.

## 8. Multi-vendor wrappers: normalisation and complaints

### Takeaway
Wrappers split into ACP-based (Zed, JetBrains, agent-shell), CLI/PTY-based (Conductor, Superset, Emdash, Claude Squad, Vibe Kanban) and SDK-based. Normalisation is thin: ACP gives a common event model but adapters differ on steering, history and usage; terminal wrappers normalise only the worktree/process lifecycle. Practitioner evidence in sources I could reach is sparse.

### Cited Findings
- ACP normalises via capability negotiation and `_meta` extensions, but Zed says features like history restore and token display "depend on the agent integration", and steering is available only for the Zed Agent. — [Zed agent panel docs](https://zed.dev/docs/ai/agent-panel.md)
- agent-shell supports 25 agents behind one buffer UI and notes that steering is implemented only by the Claude/Codex adapters, other agents queue; some agents need recent CLI versions; container mode is experimental. — [agent-shell README](https://github.com/xenodium/agent-shell)
- Terminal wrappers rely on each agent being "installed and authenticated on your system" (Vibe Kanban), or invoke CLIs natively so new models appear without wrapper updates (Emdash, third-party writeup). — [Vibe Kanban docs mirror](https://docsearch.algolia.com/mcp/docs/repo/bloopai/vibe-kanban); [Emdash overview](https://www.morphllm.com/emdash-ai-coding-agent)
- Complaints found: Zed's earlier Claude beta broke with subagents and background shell tasks (secondary); Terminal Threads' parallel sessions clobber each other's local edits in a shared tree (Zed discussion); claude-code-ide.el flicker and resize glitches in terminal emulators; claudecode.nvim Esc/auto-save pitfalls; Gemini CLI silently falling back to Flash quota despite Pro (one GitHub issue, via a comparison article); Antigravity ACP bridging confusion over ToS. — [AlphaSignal](https://alphasignal.ai/news/zed-and-jetbrains-rebuild-acp-v2-so-coding-agents-never-block-your-work); [Zed discussion 58338](https://github.com/zed-industries/zed/discussions/58338); [claude-code-ide.el README](https://github.com/manzaltu/claude-code-ide.el); [claudecode.nvim README](https://github.com/coder/claudecode.nvim); [CodeAnt comparison](https://codeant.ai/blogs/claude-code-cli-vs-codex-cli-vs-gemini-cli-best-ai-cli-tool-for-developers-in-2025); [Google AI forum thread](https://discuss.ai.google.dev/t/clarification-request-is-local-ipc-pty-wrapping-of-agy-cli-for-open-standard-editor-bridges-e-g-acp-tos-compliant/175905)
- Community complaint that Anthropic's change would make Anthropic's own clients "gatekeepers" of subscription usage and limit what ACP clients can offer. — [claude-agent-acp issue 658](https://github.com/agentclientprotocol/claude-agent-acp/issues/658)

### Inferences
- Wrapper normalisation works at the lifecycle level (start/stop/notify/diff) more reliably than at the semantic level.

### Gaps
- No systematic user-complaint corpus (Hacker News, Reddit) for late-2026 multi-vendor wrappers was reachable; Conductor, Superset and Emdash internals (PTY vs SDK) not verified.

## 9. Reliability reports: what practitioners say, and what breaks

### Takeaway
I found no authoritative 2026 comparison of reliability across all three vendors. The evidence points to: terminal hosting is the most robust against vendor policy and CLI changes (the vendor's own binary and login), ACP is the most uniform but depends on adapters tracking CLI/SDK updates and on vendor billing rules, and App Server is stable for Codex. Treat the ranking as inference.

### Cited Findings
- Zed, a practitioner, advised that terminal `claude` keeps subscription limits when Anthropic was about to change SDK billing; later reversed (paused). — [Zed blog: Anthropic subscription changes](https://zed.dev/blog/anthropic-subscription-changes)
- Zed documented startup/registration failures for the Claude agent (issues #50807, #41011; no detail fetched). — [Zed issue 50807](https://github.com/zed-industries/zed/issues/50807)
- claude-agent-acp fails sessions if `CLAUDE_CODE_EXECUTABLE` points at a CLI older than 2.1.328 and needs libgcc/libstdc++ on Alpine, showing CLI-version coupling. — [claude-agent-acp README](https://github.com/agentclientprotocol/claude-agent-acp)
- Antigravity's local conversation DB schema "can change across releases without notice". — [Google AI forum thread](https://discuss.ai.google.dev/t/clarification-request-is-local-ipc-pty-wrapping-of-agy-cli-for-open-standard-editor-bridges-e-g-acp-tos-compliant/175905)
- Gemini consumer access ended 2026-06-18; Gemini CLI remained for API-key and enterprise users only. — [Google Developers Blog](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- Claude Code hook `transcript_path` may lag the in-memory conversation; hooks, not transcripts, are the supported push signal. — [Claude Code hooks docs](https://code.claude.com/docs/en/hooks)
- VS Code docs: Claude/Codex harnesses unavailable under some enterprise settings; Codex Agent Host integration is experimental. — [VS Code: choose an agent harness](https://code.visualstudio.com/docs/agents/run/agent-harnesses)

### Inferences
- Most frequent breakage is policy/billing (Anthropic SDK credit saga, Gemini consumer cutoff) rather than protocol: only hosting that runs the vendor's own interactive binary was unaffected throughout 2026.
- Next most frequent: adapter/CLI version coupling and agent-specific extensions (steering, usage, rewind) missing from ACP.

### Gaps
- No direct late-2026 practitioner survey, HN thread or blog on "which method is most reliable" was found; claims here are inferred from vendor docs, issue trackers and Zed's posts.

## 10. Feature matrix: what the host can do per method (synthesis)

### Takeaway
Rows are the features in the brief. "Y" = documented in a source above; "Ext" = possible via a vendor/adapter extension or only some agents; "N" = not available; "?" = not established. This table is the writer's synthesis from sections 1-9, not a cited finding itself.

### Cited Findings
- (Sources for each cell are in sections 1-8; this section introduces no new facts.)

### Inferences
| Feature | A. Terminal + IDE server/hooks | B. ACP (v1, via adapters/`agy acp`) | C. Codex App Server | C. Claude Agent SDK / stream-JSON | C. VS Code AHP |
|---|---|---|---|---|---|
| Native conversation view | N (TUI inside terminal; only hook/transcript-derived status) | Y | Y | Y | Y |
| Streaming | N for the host to render (TUI draws it) | Y (`session/update` chunks) | Y (`item/agentMessage/delta`) | Y | Y |
| Tool calls shown | N (hook events could show a log for Claude) | Y (tool_call updates) | Y (items) | Y | Y |
| Host answers approvals in its UI | Partial for file edits via `ide` diff/openDiff; shell approvals stay in TUI | Y (`session/request_permission`) | Y (requestApproval requests) | Y (permission callback) | Y |
| Host applies/previews edits via its buffers | Y for Claude/Gemini diffs (agent still writes the file after accept); no unsaved-buffer handoff | Partial: v1 `fs/write_text_file` and diff content; being removed in v2 | Experimental/partial (`fileChange` items; `fs/*` on server, not on client) | Callback-based, SDK-dependent | Y (changesets), agent-specific |
| Per-hunk review | Y for Claude (per-change buttons, <=100 changes) via `ide` diff; Gemini diff is whole-file | Host-built over diff content; agent has already or not yet written depending on permission | Host-built | Host-built | Host-built |
| Checkpoints and rewind | Y inside the TUI only (vendor feature) | N standard (proposal only) | `thread/rollback` removed; `thread/revert` exists | SDK file checkpointing (not verified here) | ? |
| Steering / queued messages | Y inside TUI | Ext (adapter `_session/steering`; v2 queues prompts) | Y (`turn/steer`) | ? | ? |
| Session list and resume | Via vendor `--resume` in TUI; host cannot list structurally | Y (`session/list`, `load`, `resume` stable) | Y (`thread/list`, `resume`, `fork`) | Y (sessions resume/fork) | Y |
| Editor context (selection, open files, diagnostics) | Y (Claude `ide`, Gemini companion) | Host puts it in prompt content or MCP | Host puts it in input | Host puts it in prompt | Host/client |
| Host-provided tools | Via MCP in `ide` server (Claude: `getDiagnostics`, `executeCode`) | MCP servers in `session/new`; v1 `fs`/`terminal`; v2 MCP-only | `dynamicTools` (experimental), MCP | MCP, in-process tools | Client-contributed tools |
| Plan mode / mode switching | Y in TUI | Y (v1 modes; config options) | Y (`collaborationMode`, experimental list) | Y (permission modes) | Y |
| Model and effort choice | Y in TUI | Y (config options, model category) | Y (`model/list`, `effort`) | Y | Y |
| Cost and limit display | TUI only | Ext (usage updates stabilised; adapter-dependent) | Rate-limit methods not seen | Result messages; plan limits not exposed (not verified) | ? |
| Slash commands and skills | Y (all, in TUI) | Y (`available_commands`; adapters subset) | Y (`skills/*`) | Y | Y |
| Subagents | Y in TUI; Claude hooks expose events | Y (subagent sessions stable; v2 baseline) | `collabToolCall` items | Y | Y |
| Login inside the editor | N (user runs CLI login; works) | Y via `authenticate` / terminal auth type | Y (ChatGPT flow via app-server; Zed codex-acp ChatGPT login) | Anthropic restricts third-party claude.ai login | Copilot/BYOK only for Claude |

### Gaps
- Cells marked "?" or "not verified" were not covered by any fetched source. In particular Claude SDK checkpoint/rewind and cost display, AHP checkpoints, and Antigravity-specific cells need targeted follow-up.
