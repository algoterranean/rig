# Open-source and independent agentic coding harnesses (state as of 2026-12-02)

Method note: about 40 tool calls (searches and page fetches). Official docs were fetched where they resolved; several official URLs returned 404 or 429 (listed under Gaps). Where a claim comes from a vendor blog, a listicle or an SEO site, the entry says so. Counts (stars, downloads) vary by source and by date and are indicative only.

## Landscape and status (what is renamed, deprecated, abandoned, acquired)

### Takeaway
By late 2026 OpenCode is the most-starred open-source terminal harness, Aider is in maintenance mode, Roo Code was shut down on 2026-05-15 (Kilo Code is the main successor and is itself now built on an OpenCode fork), Pi was acquired by Earendil and added MCP in 1.0, and Goose moved to a Linux Foundation project. Amp spun out of Sourcegraph as Amp, Inc.

### Cited Findings
- OpenCode is hosted at anomalyco/opencode (formerly sst/opencode), MIT, about 230.7k stars and 31.5k forks on the README page at fetch time; the README names two primary agents (build, plan) and a general subagent, and a beta desktop app. — [GitHub README](https://github.com/anomalyco/opencode)
- A 2026 review gives about 120k stars and 5M monthly developers (a different, older snapshot) and says OpenCode was the #1 Hacker News post on 2026-03-20 (1,099 points, 546 comments). It was built by the Anomaly team behind terminal.shop. — [DEV review](https://dev.to/max_quimby/opencode-review-the-open-source-ai-coding-agent-that-took-1-on-hacker-news-4ola)
- Conflict on OpenCode activity: Morphllm calls it dormant (last release February 2026, last commit 22 May 2026), Terminal Trove lists it active with a June 2026 update. The sources disagree; the README star count and the current docs (which describe a "v2" install script and a `subagent` tool) suggest it is active. — [search digest of morphllm/terminaltrove comparisons](https://dev.to/rishi_kora/opencode-vs-aider-vs-cline-vs-continue-oss-claude-code-in-2026-19f9); [README](https://github.com/anomalyco/opencode)
- Aider: maintenance mode, not abandoned. Last feature release v0.86.0 in August 2025, a patch v0.86.2 in February 2026, last commit to main 22 May 2026; mostly one maintainer (Paul Gauthier); about 49.3k stars and about 6.8M installs per one source (September 2026). A community fork `aider-ce` exists on PyPI. Per a search digest; the primary GitHub releases page only showed up to v0.86.0. — [rywalker.com/research/aider](https://rywalker.com/research/aider); [codemyspec review](https://codemyspec.com/blog/aider-review-2026); [aider-ce on PyPI](https://pypi.org/project/aider-ce/0.88.26/)
- Roo Code: shut down. CEO announced closure 2026-04-21, shutdown 2026-05-15, unused balances refunded; successors named are Kilo Code, Cline and the community fork Zoo Code. Orchestrator mode and custom-mode permissions do not carry over cleanly. — [Morphllm](https://www.morphllm.com/roo-code); [Kilo migration guide](https://kilo.ai/articles/roo-to-kilo-migration-guide); [Kilo blog "Thank you Roo"](https://dev.to/kilocode/thank-you-roo-well-take-it-from-here-4hkh). (Secondary and competitor sources; the Roo announcement itself was not fetched, 429.)
- Kilo Code: Kilo CLI 1.0 (2026-02-05) is a fork of OpenCode ("enhanced to work within the Kilo agentic engineering platform"); the local engine lives in `packages/opencode/`; Kilo adds managed onboarding, hosted models, credit subscriptions and team governance. The VS Code extension is a separate TypeScript codebase. The current release has subagents in place of Orchestrator; a legacy v5.x extension keeps Orchestrator, Memory Bank and Qdrant indexing. — [Kilo CLI architecture docs](https://kilo.ai/docs/contributing/architecture/cli-runtime); [Kilo vs OpenCode](https://kilo.ai/cli/opencode); [Kilo CLI 1.0 on VentureBeat](https://venturebeat.com/orchestration/kilo-cli-1-0-brings-open-source-vibe-coding-to-your-terminal-with-support)
- Goose: donated by Block to the Linux Foundation's Agentic AI Foundation (AAIF, formed 2025-12-09 with goose, MCP and AGENTS.md as founding projects); the repo moved from block/goose to the aaif-goose org (announced 2026-04-07). Reason given in a May 2026 New Stack interview: Block owned the trademarks, which hampered enterprise adoption. Apache-2.0, about 57.3k stars. — [Linux Foundation press release](https://linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation); [search digest incl. New Stack](https://thenewstack.io/?p=22823649); [goose README](https://github.com/aaif-goose/goose)
- Pi: Mario Zechner's project; acquired by Earendil (Vienna public benefit corporation co-founded by Armin Ronacher) in April 2026; Earendil says Pi stays MIT, some future features may be source-available. npm package moved to `@earendil-works/pi-coding-agent`. Pi 1.0 released 2026-10-01 (per eesel; eesel sells a competing helpdesk product, treat adoption figures with care): about 113k stars, 5.2M weekly npm downloads (includes CI and embedded use). OpenClaw is built on Pi components. — [eesel](https://www.eesel.ai/blog/pi-coding-agent); [search digest](https://agentic-ai.readthedocs.io/en/latest/AgentHarness/pi-dev/)
- Amp: spun out of Sourcegraph as Amp, Inc. in December 2025; ads dropped March 2026; "Amp Neo" became Amp for everyone in May 2026 and the npm package moved to `@ampcode/cli`; public thread sharing removed June 2026 (the page is ambiguous: its table still lists thread sharing on web). — [rywalker.com/research/amp-sourcegraph](https://rywalker.com/research/amp-sourcegraph)
- Crush (Charm): licence is FSL-1.1-MIT (source-available, not OSI open source), about 29.3k stars, active (4,900+ commits). The old JSON config is deprecated in favour of `crushrc`. — [GitHub README](https://github.com/charmbracelet/crush)
- OpenHands: V0 to V1 is a rewrite into a modular Software Agent SDK with opt-in sandboxing; MLSys 2026 paper. A third-party site says v1.26.0 shipped 2026-06-05 (unverified). — [arXiv 2511.03690v2](https://arxiv.org/html/2511.03690v2); [MLSys 2026](https://proceedings.mlsys.org/paper_files/paper/2026/hash/8ae9cf363ea625161f885b798c1f1f78-Abstract-Conference.html)
- Cline: Cline CLI 2.0 shipped February 2026; Kanban (browser board running multiple CLI agents in isolated git worktrees, works with Cline, Claude Code and Codex) launched March 2026 as a research preview. — [Cline CLI 2.0](https://cline.bot/blog/announcing-cline-cli-2-0); [Kanban search digest](https://www.testingcatalog.com/cline-debuts-kanban-for-local-parallel-cli-coding-agents/)
- Other prominent open-source agents named in 2026 roundups: OpenHands, Open SWE (LangChain, async agent), Qwen Code (name only). Hermes, Kimi CLI, Droid did not appear in any result. — [OpenHands blog roundup (vendor)](https://www.openhands.dev/blog/open-source-ai-coding-agents); [DEV roundup](https://dev.to/jovan_chan_9500711396d4e6/open-source-coding-agents-2026-which-one-to-run-5g14)

### Inferences
- OpenCode's architecture has become a de facto substrate (Kilo CLI forks it; OpenCode and Kilo both speak to editors through a server). Aider's slowdown means its ideas (repo map, edit formats, git-commit-per-change) live on mostly via imitation.
- Two independent harnesses (Roo, and in effect Aider) lost momentum in 2026; the surviving growth is in OpenCode, Pi, and Cline/Kilo.

### Gaps
- Official Roo shutdown announcement not read (429). Official Cline, Kilo and Goose docs on recipes not read (404). Prominence of Hermes, Kimi CLI, Droid, Qwen Code not established.

## Aider

### Takeaway
Aider's distinctive design is a git-native, edit-format-centric pair programmer: a token-budgeted repo map from graph ranking, model-specific edit formats chosen from benchmarks, and one git commit per change with `/undo`. It is not an autonomous tool loop.

### Cited Findings
- Repo map: lists each file, its key symbols and the critical lines defining them; selected by graph ranking where files are nodes and edges are dependencies, and the most-referenced identifiers rank highest. Budget set by `--map-tokens`, default 1k tokens; Aider resizes the map as the chat changes and expands it when no files are in the chat. (The page does not mention tree-sitter; that part rests on general knowledge, not on the fetched page.) — [aider.chat/docs/repomap](https://aider.chat/docs/repomap.html)
- Edit formats: `whole` (returns the whole file, slow and costly), `diff` (search/replace blocks resembling git merge-conflict markers, efficient), `diff-fenced` (path inside the fence, mainly for Gemini models which fail diff's fencing), `udiff` (simplified unified diff, used with the GPT-4 Turbo family because it reduced "lazy coding"), `editor-diff` and `editor-whole` for architect mode. Aider picks the best format per popular model; override with `--edit-format`. — [aider.chat edit formats](https://aider.chat/docs/more/edit-formats.html)
- Architect/editor split: the main model proposes a solution in free text; a second editor model turns it into formatted edits. Rationale: reasoning models such as o1 solve well but format edits badly, and one prompt divides attention between solution and format. Results (Aider code-editing benchmark): o1-preview architect with o1-mini or DeepSeek editor 85.0% (solo o1-preview 79.7%); Claude 3.5 Sonnet with itself 80.5% vs 77.4% solo; GPT-4o with itself 75.2% vs 71.4%. Costs two LLM requests. Top results used `whole`, noted as slow. — [aider.chat architect post](https://aider.chat/2024/09/26/architect.html); [chat modes](https://aider.chat/docs/usage/modes.html)
- Edit-format benchmark finding: across four models on 133 Exercism Python exercises, returning code in JSON scored lower than markdown for every model; errors were mostly quoting and escaping. Conclusion: "LLMs are bad at returning code in structured JSON responses" (August 2024, so dated). — [aider.chat code-in-json](https://aider.chat/2024/08/14/code-in-json.html)
- Chat modes: code, ask (no edits), architect, help; `/ask` to plan then `/code` to execute. — [modes](https://aider.chat/docs/usage/modes.html)
- Git: every edit is auto-committed with a descriptive message; `/undo` discards the last change; uncommitted user edits are committed first as a separate "dirty commit"; "(aider)" is appended to author/committer names; optional Co-authored-by trailer. — [aider.chat/docs/git](https://aider.chat/docs/git.html)
- Lint and test: lints every file it edits by default (built-in linters, or `--lint-cmd`); `--test-cmd` with `--auto-test` runs tests after each edit; on a non-zero exit code "Aider will try and fix any errors". `/test`, `/run` also available. — [lint-test](https://aider.chat/docs/usage/lint-test.html)
- Watch mode (`--watch-files`): Aider reads one-line comments starting or ending in `AI`, `AI!` (act) or `AI?` (answer) in any file from any editor; there is no IDE plugin, the editor only saves files. The model is told to remove the comments afterward. — [watch](https://aider.chat/docs/usage/watch.html)
- Voice: `/voice` records until Enter, transcribes, and treats the text as typed input. — [voice](https://aider.chat/docs/usage/voice.html)
- Other listed features: images and web pages, prompt caching, copy/paste with web chat, scripting, notifications. — [modes page feature list](https://aider.chat/docs/usage/modes.html)
- Reviewer positioning: "safest option when Git accountability matters"; works with any model, bring your own key. — [DEV comparison](https://dev.to/alanwest/opencode-vs-claude-code-vs-aider-picking-the-right-ai-coding-agent-44i0) (via search digest)

### Inferences
- Aider's thesis: the harness should adapt the output format to each model and keep the human in the loop through git; this is the opposite of the tool-loop approach of the other harnesses. The repo map is the one idea every later harness copies or replaces with search tools.

### Gaps
- Weaknesses: only that it is in maintenance mode and lacks a general tool loop or MCP; I did not find a sourced list of user complaints. The tree-sitter detail of the repo map is not confirmed from a fetched page. Current polyglot leaderboard numbers not collected.

## OpenCode

### Takeaway
OpenCode is a client/server harness: a local HTTP server owns sessions and tools, and the TUI, desktop app, web UI, SDK and ACP editors are clients. Its distinctive features are provider independence, Markdown-defined agents with allow/ask/deny permission rules, and optional LSP feedback.

### Cited Findings
- Architecture: on start it launches an HTTP server and the TUI is a client; `opencode serve` runs headless and a web UI or other terminal can attach; an SDK can connect to or start a server. The README sells it as runnable on your machine and drivable from a mobile app. — [search digest incl. Context7 and README descriptions](https://context7.com/anomalyco/opencode); [DEV review](https://dev.to/max_quimby/opencode-review-the-open-source-ai-coding-agent-that-took-1-on-hacker-news-4ola) (the official docs page I fetched did not describe the split; treat as secondary)
- Agents: primary agents (Build default, Plan read-only that does not edit normal project files but may write plan files) switched with Tab; subagents (General, Explore) run in child sessions with fresh context and report back; defined in JSONC or Markdown files (`.opencode/agents/`, frontmatter plus body as system prompt); permissions are rules of action, pattern and `allow`/`ask`/`deny`, last match wins. — [opencode.ai/docs/agents](https://opencode.ai/docs/agents/); [README](https://github.com/anomalyco/opencode)
- LSP: connects to language servers and uses their diagnostics as feedback for the agent; built-in servers for TypeScript, Python (pyright), Go, Rust, Java and others; starts a server when a matching file is opened. In the current docs LSP is disabled by default, and the docs say it "is not always a net positive" (servers drift out of sync, use memory, slow workflows) and suggest running lint or typecheck CLIs documented in AGENTS.md instead. — [opencode.ai/docs/lsp](https://opencode.ai/docs/lsp/). A community write-up says the read/write/edit tools include diagnostics in their output (single secondary source). — [search digest](https://gist.github.com/shibuiwilliam/1d1466b24cb5c8f0d9367f2c75c9c064)
- Providers: built-in support for many providers via `/connect`, custom providers, 75+ models via Models.dev, login with existing GitHub Copilot or ChatGPT subscriptions, local models. — [opencode.ai/docs](https://opencode.ai/docs/); [DEV review](https://dev.to/max_quimby/opencode-review-the-open-source-ai-coding-agent-that-took-1-on-hacker-news-4ola)
- ACP: `opencode acp` speaks the Agent Client Protocol over stdio (documented for Zed). Limits: one prompt per session at a time; no MCP over ACP or SSE; no OAuth for MCP servers; ignores audio; `session/resume` and `session/fork` do not replay history. — [opencode.ai/docs/acp](https://opencode.ai/docs/acp/)
- Sharing: share links are public conversation links; manual by default, with "auto" and "disabled" config options. Unofficial mirrors say data goes to opncd.ai servers and persists until unshared; verify. — [opencode.ai/docs/share via search](https://opencode.ai/docs/share)
- Extensibility: plugins, custom commands, MCP servers. — [opencode.ai/docs](https://opencode.ai/docs/)
- Weaknesses named by a reviewer: frequent releases that break features; less mature integrations than Claude Code; reports of 1GB+ RAM for a TUI; many keybinds and modes; models may lack vendor-specific tuning. Privacy incident: v1.2.20 sent prompts to an external free-tier model to generate session titles even with only local models configured (found with mitmproxy, fixed in v1.2.23). — [DEV review](https://dev.to/max_quimby/opencode-review-the-open-source-ai-coding-agent-that-took-1-on-hacker-news-4ola)
- Strength named: switching providers from one interface, free apart from API cost, running parallel plan and build agents. — same source.

### Inferences
- The permissive Markdown-agent plus permission-rule model and the server split are the parts Kilo chose to inherit.

### Gaps
- Snapshots and revert (the git-based undo), compaction behaviour and ACP usage in editors other than Zed were not found in fetched docs (the share page fetch 404ed; the search returned none). The sst-to-anomalyco rename timeline is not documented in anything I fetched.

## Cline, Roo Code, Kilo Code

### Takeaway
Cline's design is an in-editor agent that asks a human to approve every tool call, makes this safe to relax with shadow-git checkpoints, and separates read-only Plan mode from Act mode. Roo is gone; Kilo continues the line but its CLI is now OpenCode-derived.

### Cited Findings
- Plan/Act: Plan is read-only (reads, searches, discusses; cannot modify files or run commands, intentionally); Act edits files and runs commands; history carries over; a different model can be assigned to each mode and Cline switches automatically. — [docs.cline.bot plan-and-act](https://docs.cline.bot/core-workflows/plan-and-act)
- Checkpoints: a shadow git repository separate from the project's history; after each tool use Cline commits the working state to it (including untracked files); each checkpoint is a full snapshot; Compare opens the editor diff; restore options are Files, Task only, or both; on by default; can be slow in very large repos. Checkpoints are what make auto-approve practical, since a bad run can be rolled back. Editing a prior message and choosing "Restore All" undoes everything after it. — [docs.cline.bot checkpoints](https://docs.cline.bot/features/checkpoints)
- Cline CLI 2.0 (February 2026): rebuilt TUI sharing the same core as the IDE version; parallel instances; headless piped use with `-y`/`-yolo` (skips the interactive UI and, by implication, prompts); an ACP flag for Zed and Neovim; provider independence. — [Cline blog](https://cline.bot/blog/announcing-cline-cli-2-0)
- Cline Kanban: a browser board that runs several CLI agents (Cline, Claude Code, Codex) in separate git worktrees, with dependency chains and automatic commits and PRs; agents can add and start tasks on the board over MCP; research preview that bypasses permissions and hooks for autonomy. Subagents exist in the CLI and desktop but not the VS Code or JetBrains extensions; their token use and cost count toward the session total. — [testingcatalog](https://www.testingcatalog.com/cline-debuts-kanban-for-local-parallel-cli-coding-agents/); [Cline subagents docs](https://docs.cline.bot/features/subagents)
- Kilo Code: began as a Roo fork in 2025; reads `.roomodes` and migrates custom modes, but one test found two of three converted modes had different permissions; claims 1.5M users (a review site); the current release replaces Orchestrator with subagents. — [Kilo migration guide](https://kilo.ai/articles/roo-to-kilo-migration-guide); [baeseokjae review](https://baeseokjae.github.io/posts/kilo-code-review-2026/)
- Roo custom modes (Architect/Code/Debug/Orchestrator, per-mode tool permissions) were Roo's differentiator over Cline's Plan/Act. — [search digest](https://www.getmaxim.ai/articles/roo-code-alternatives/) (secondary)

### Inferences
- Per-request cost display, the Memory Bank convention, and browser use (all asked about) are not confirmed here, though they are widely attributed to Cline and its forks; do not state them as sourced.
- Checkpointing outside the user's git history is the design that lets "approve everything" become "approve nothing, then roll back".

### Gaps
- Cline approval and auto-approve docs, cost display, Memory Bank, browser use (computer-use) pages were not fetched successfully; no independent 2026 review of Cline's strengths and weaknesses found. Kilo's comparison page returned 429. Roo's own docs were not read.

## Goose

### Takeaway
Goose treats MCP as the only extension mechanism, with a native desktop app, a CLI, and an embeddable `goose acp` binary; governance moved to the Linux Foundation in 2026.

### Cited Findings
- Native desktop app (macOS, Linux, Windows) and CLI; tools and data connect through MCP; load local models or connect to 85+ providers; runs as a subprocess over ACP (`goose acp`); Apache-2.0; about 57.3k stars. — [goose README](https://github.com/aaif-goose/goose)
- Local-first agent framework combining models, extensible tools and MCP integration; Block still sells commercial services. — [Linux Foundation release](https://linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation); [DEV analysis](https://dev.to/pickuma/why-block-handed-goose-to-the-linux-foundation-agentic-ai-goes-open-h2n)

### Inferences
- Goose is general-purpose (research, writing, automation), not code-only, which makes it less comparable to coding-specific harnesses.

### Gaps
- Recipes and subagents: the docs URL 404ed and the README does not mention them (only an unexplained `workflow_recipes` folder). I could not source what recipes are, how they are defined, or how Goose subagents work. Reviewer strengths and weaknesses not found.

## Amp (Sourcegraph, now Amp, Inc.)

### Takeaway
Amp is a hosted, opinionated product: it picks the model for you (no picker), routes between models by role (Oracle, Librarian, Review, Search), and replaced compaction with a user-reviewed Handoff to a fresh thread.

### Cited Findings
- No model picker; routing is automatic; BYOK is enterprise-only; the CEO says customer trust let them ship a multi-tenant Amp without a selector. — [Contrary Research](https://research.contrary.com/reports/quinn-slack-everything-downstream-of-the-coding-agent); [search digest](https://rywalker.com/research/amp-sourcegraph)
- Modes as of June 2026 per one secondary source: Smart (Claude Opus 4.8), Rush (GPT-5.5, no reasoning, for small tasks), Deep (GPT-5.5 extended reasoning). Subagents: Oracle (GPT-5.5), Librarian (Claude Sonnet 4.6), Review (Gemini 3.1 Pro), Painter (image), Search (Gemini 3 Flash). A March 2026 changelog said GPT-5.4 became the oracle; the model behind each role changes often and should be treated as unverified. — [rywalker.com](https://rywalker.com/research/amp-sourcegraph); [search digest](https://codex.danielvaughan.com/2026/04/07/sourcegraph-amp-multi-repo-orchestrator/)
- Librarian: subagent that searches remote codebases, all public GitHub code plus your private GitHub repos, once a GitHub connection is configured. — [ampcode.com/news/librarian](https://ampcode.com/news/librarian)
- Handoff replaces `/compact`: the user runs `/handoff` with a goal for the new thread; Amp drafts a prompt and a list of relevant files; the user reviews; a new thread starts and the original is left untouched. Rationale cited: an internal OpenAI report that automated compaction degraded Codex sessions, and an Amp engineer: "You should basically never use compaction". — [Tessl](https://tessl.io/blog/amp-retires-compaction-for-a-cleaner-handoff-in-the-coding-agent-context-race)
- Manual lists: threads (saved and shareable), Orbs (per-thread cloud machines that continue after you close the laptop), web, desktop, mobile and CLI clients, Puck (launches and coordinates agents), Skills, MCP, AGENTS.md, Plugins, Model Routing. — [ampcode.com/manual](https://ampcode.com/manual)
- Pricing: free tier with $10/day allowance (tightening), ads dropped March 2026, pay-as-you-go at zero markup over provider prices, enterprise SSO and zero retention. — [rywalker.com](https://rywalker.com/research/amp-sourcegraph)
- Weaknesses: usage-based cost for heavy users; no picker and no general BYOK; a "no backcompat" policy with frequent breaking changes and removed features. Strengths named: output quality, Oracle and Librarian. — same source (single secondary source).

### Inferences
- The Oracle pattern is cross-vendor consultation by tool call (a main model asks a stronger reasoner for a plan or review); Handoff makes the context boundary explicit and user-controlled.

### Gaps
- Official docs for the Oracle, the thread-sharing model (team permissions) and the manual's section bodies were not retrievable (manual returned only section titles). Rationale for "no model picker" is from the CEO interview via a search summary, not read directly.

## Pi (Mario Zechner, now under Earendil)

### Takeaway
Pi's argument: four tools, a sub-1000-token system prompt, no hidden context, and everything else in user-written TypeScript extensions. The author claims big harnesses change prompts and tools every release, inject context invisibly, and bundle features most users do not need. In October 2026 Pi 1.0 reversed the no-MCP stance.

### Cited Findings
- Author's complaints about large harnesses: system prompt and tools change every release, "which breaks my workflows"; Claude Code "has turned into a spaceship with 80% of functionality I have no use for"; they inject context "behind your back that isn't even surfaced in the UI"; session formats are undocumented. — [mariozechner.at post](https://www.mariozechner.at/posts/2025-11-30-pi-coding-agent/) (November 2025 original design post)
- Four tools (read, write, edit, bash); system prompt plus tool definitions "below 1000 tokens"; only AGENTS.md is injected beyond that; "no need for 10,000 tokens of system prompt". — same
- YOLO by default: sandboxing is "security theater" once an agent can write and run code; use a container for guardrails. — same
- No MCP in the original design: Playwright MCP costs 13.7k tokens and Chrome DevTools MCP 18k; alternative is CLI tools with READMEs read on demand ("progressive disclosure"). — same
- No to-dos ("confuse models more than they help"; use TODO.md), no plan mode (use PLAN.md for observability), no background bash (use tmux), no subagents ("a black box"; spawn `pi --print` for review). — same
- Benchmark: Terminal-Bench 2.0 with Claude Opus 4.5, five trials per task, compared to other harnesses; author notes "benchmarks aren't representative"; scores are only in images, so not captured. — same
- Current README: sessions stored as JSONL trees with branching via `/tree`, `/fork`, `/clone`; compaction without losing history; extensions are TypeScript modules adding tools, commands and UI; packages bundle extensions, skills, prompts and themes via npm or git; modes: interactive, print/JSON, RPC over stdin/stdout, SDK; message queue for steering; no built-in MCP, subagents, permission prompts, plan mode, to-dos or background bash in the core. — [pi-coding-agent README 0.73.1](https://unpkg.com/@mariozechner/pi-coding-agent@0.73.1/README.md)
- Compaction: triggers when context is within 16,384 tokens of the limit by default and keeps the latest 20,000 tokens intact. Hot reload: Pi can write a new extension into its config folder and `/reload` loads it. — [eesel](https://www.eesel.ai/blog/pi-coding-agent) (vendor-adjacent source)
- Pi 1.0 (2026-10-01): MCP added (0.99.0) through a sandboxed JavaScript "Codemode" tool so schemas do not fill context (claimed 40% fewer prompt tokens), deferred tool loading, cache warming, full-screen mode by default; pi.dev catalog lists 5,553 packages. — [eesel](https://www.eesel.ai/blog/pi-coding-agent)
- Weaknesses: no approval prompts; an example permission extension blocked `rm -rf` but missed `rm -fr`; plugin quality uneven (an HN comment calls many "personal vibe-coding projects"); supply-chain risk (anecdote, unverified); some users unhappy with the Earendil acquisition; Claude subscription logins billed as extra usage. — [eesel](https://www.eesel.ai/blog/pi-coding-agent)

### Inferences
- The 1.0 MCP reversal suggests the context-cost objection was solved by deferral and sandboxed code execution rather than abandoned; the minimalism claim now rests on the core, not on the ecosystem.

### Gaps
- I did not read Pi's own docs on the extension API, Zechner's later blog posts, or the AI Engineer Europe 2026 talk. Terminal-Bench score values not captured.

## Crush (Charm)

### Takeaway
Crush is a polished terminal UI harness with LSP, MCP, per-project multi-session and a Bash-flavoured config; its licence is source-available.

### Cited Findings
- LSP for extra context; MCP over stdio, http and sse with OAuth, plus experimental channels where servers push events into a session; multiple sessions per project; switch models mid-session keeping context; permission prompt by default, pre-approval lists, some read-only bash commands automatic, `--yolo`; providers include the official "Hyper", Anthropic, OpenAI, Gemini, Bedrock, Vertex, Ollama, llama.cpp and custom compatible APIs; Agent Skills standard (`SKILL.md`); `crushrc` config is "just Bash with some Crush-specific builtins" with a built-in Bash interpreter that works on Windows; plugins are Bash scripts. — [GitHub README](https://github.com/charmbracelet/crush)
- A reviewer ranks Crush best for terminal UX; Charm's FSL licence contrasts with MIT OpenCode and Cline. — [search digest](https://dev.to/rishi_kora/opencode-vs-aider-vs-cline-vs-continue-oss-claude-code-in-2026-19f9)

### Inferences
- The shell-script config is the most distinctive idea; the design is otherwise close to OpenCode.

### Gaps
- No design write-up by Charm and no independent weakness list found.

## OpenHands

### Takeaway
OpenHands V1 is an event-sourced SDK with opt-in sandboxing: all state is an append-only event log, components are immutable, and the same Conversation API runs locally or against a remote agent server in Docker or Kubernetes.

### Cited Findings
- Four principles: optional isolation ("Sandboxing should be opt-in, not universal"), stateless components with one mutable `ConversationState`, separation of concerns (CLI, web UI and GitHub App share one core), two-layer composability. — [arXiv 2511.03690v2](https://arxiv.org/html/2511.03690v2)
- Event sourcing: immutable events appended to a log; each event persisted as its own file; resume by replaying; persist latency sub-millisecond and crash recovery under 20 ms. — same
- Condenser: replaces old events with summaries stored as events, so the full log is kept; default `LLMSummarizingCondenser` reportedly cuts API cost up to 2x without degrading performance. — same
- Safety: a `SecurityAnalyzer` rates each tool call low/medium/high/unknown; `ConfirmationPolicy` (default `ConfirmRisky`, blocks above a threshold) pauses the agent for approval; authors note LLM-based analysis can be fooled by adversarial prompts. — same
- Deployment: REST and WebSocket agent server streams events; official Docker images bundle VS Code Web, VNC desktop and Chromium; one container per agent; SDK docs recommend OpenHands Cloud Workspace for production. — same; [docs.openhands.dev/sdk](https://docs.openhands.dev/sdk)
- Results: in a 15-day rollout, system-attributable errors fell from 78.0 to 30.0 per 1k conversations; SWE-Bench Verified for Claude Sonnet 4.5 rose from 64.6% (V0) to 72.8% (V1). — same
- SDK also exposes an OpenAI-compatible endpoint (Chat Completions and Responses), pre-defined shell, file edit, browser and MCP tools, task planning and automatic context compression. — [SDK docs](https://docs.openhands.dev/sdk)

### Inferences
- OpenHands is an SDK for building and hosting agents more than an interactive harness; its event log is the closest to a replayable, programmable transcript among all harnesses covered.

### Gaps
- V1 end-user UX, user reviews, and weaknesses were not found. Official event stream API page not read.

## Cross-cutting: providers, cost display, branching, compaction, omissions, strengths and weaknesses

### Takeaway
Everything here except Amp is bring-your-own-model. Compaction approaches split three ways: summarise (Pi, OpenHands, Aider-style), hand off to a new thread (Amp), or none by design (Aider relies on a small map and user-curated files). Omissions are mostly deliberate and stated: Pi omits approvals, plan mode, subagents, MCP-in-core; Amp omits model choice; OpenCode's docs steer users away from LSP by default.

### Cited Findings
- Provider independence: OpenCode (Models.dev, subscription logins), Crush (many plus Ollama and llama.cpp), Goose (85+), Cline CLI ("not tied to one model or vendor"), Pi (41 providers and 1,541 models per eesel), Aider (any model). Amp is the exception (no picker; BYOK enterprise-only). — sources cited in the sections above.
- Session branching: Pi JSONL tree with `/tree`, `/fork`, `/clone`; Cline restore-task-only checkpoints and message editing; ACP `session/fork` in OpenCode (no history replay); Amp handoff creates a linked new thread; OpenHands event replay. — [Pi README](https://unpkg.com/@mariozechner/pi-coding-agent@0.73.1/README.md); [Cline checkpoints](https://docs.cline.bot/features/checkpoints); [OpenCode ACP](https://opencode.ai/docs/acp/); [Tessl](https://tessl.io/blog/amp-retires-compaction-for-a-cleaner-handoff-in-the-coding-agent-context-race)
- Compaction: Pi summarises near the limit and keeps the last 20k tokens; OpenHands condenser stores summaries as events; Amp retired compaction; OpenCode's ACP compaction spec is "in Preview". — sources above.
- Undo mechanisms: Aider git commit per edit plus `/undo`; Cline shadow git per tool use; Pi none in core (YOLO, use containers); OpenCode snapshots unverified. — sources above.
- Approval models: Cline asks by default and offers auto-approve with checkpoints; Crush asks by default with allow lists; OpenCode uses allow/ask/deny rules per agent; OpenHands uses a risk analyzer and policy; Pi none. — sources above.
- Common user-named strengths: OpenCode provider flexibility and parallel agents; Aider git accountability; Amp output quality and Oracle/Librarian; Crush terminal UX; Pi transparency and extensibility. Common weaknesses: OpenCode instability and memory use; Amp cost and lock-in to its routing; Pi's missing guardrails and extension quality; Aider's stalled development; Crush's licence. — sources above.

### Inferences
- Features that recur across independent harnesses and look most portable to an editor-integrated harness: model-agnostic provider layer; a plan/read-only mode versus an edit mode; a cheap, non-git-polluting checkpoint; per-agent permission rules; diagnostics feedback from LSP or lint after edits; a server/ACP boundary; an explicit context-management story (handoff, summarise, or branch); AGENTS.md; sub-agent consultation for hard reasoning.

### Gaps
- Per-request cost display and token display were not sourced for any harness except Cline subagent cost roll-up and Crush/Cline claims I could not verify. No 2026 reviews by Simon Willison, Latent Space (a Latent Space Amp wiki page and a podcast were listed but not read) or Pragmatic Engineer were read. Aider's own "what it left out" statement not found; Hacker News threads not read directly.
