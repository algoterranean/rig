# Anthropic / Claude: ways a third-party editor can use a user's Claude subscription (state at 2026-12-03)

Conventions. "A:" marks text that Anthropic itself publishes (docs, help centre, legal pages). "3P:" marks reporting by third parties. Fetched pages were read on 2026-12-03; the help-centre and docs pages that show a date were dated 30 October 2026, and their text may have changed since. Several fetches went through a summarising fetch tool, so quotes that are marked "verbatim" were returned inside quotation marks by the tool, and the rest are paraphrases.

Short answer for the writer. The one path that Anthropic's current written rules plainly allow is: the editor launches the user's own, unmodified `claude` binary, and the user signs in to it with their own subscription. Everything else (editor-held OAuth tokens, the editor doing the login, "Claude.ai login" in the editor's own UI) is prohibited in writing and was enforced. The Agent SDK and `claude -p` sit in a grey zone: Anthropic's docs tell developers of products to use API keys, but the help centre says that a person who is signed in with a plan still draws on plan limits when they use the SDK or `claude -p`. The 15 June 2026 change that would have moved them to a separate credit was paused on 15/16 June 2026 and, as of 30 October 2026, had not taken effect.

---

## 1. Terms, and the January to April 2026 enforcement

### Takeaway
Anthropic's Claude Code legal page says OAuth credentials are "intended exclusively" for ordinary use of Claude Code and Anthropic's own apps. It says that third-party developers may not offer Claude.ai login or route requests through Free, Pro, Max or Ultra credentials for their users, and may not collect or intermediate those credentials. It carves out one thing: an end user signing in to the unmodified Claude Code binary with their own plan, even where a platform hosts that binary. Enforcement ran in three steps: a technical block on 9 January 2026, a terms clarification in mid-February 2026, and a billing cut-off of subscription limits for named third-party harnesses on 4 April 2026.

### Cited Findings
- A: Claude Code is licensed under the Commercial Terms for Team, Enterprise and API users, and under the Consumer Terms for Free, Pro, Max and Ultra users — [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, verbatim: "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, verbatim: "**OAuth authentication** is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, verbatim: "**Developers** building products or services that interact with Claude's capabilities, including those using the Agent SDK, should use API key authentication through Claude Console or a supported cloud provider. Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens — sign-in to a Claude account must complete through Anthropic's own flow." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, verbatim, the carve-out: "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription, including where a platform hosts Claude Code as described under *Can customers offer Claude Code in their products?* above." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, verbatim: "Anthropic reserves the right to take measures to enforce these restrictions and may do so without prior notice." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, the section "Can customers offer Claude Code in their products?": products that preinstall or run Claude Code need the Commercial Terms and must meet two conditions. Verbatim: "The Claude Code binary must not be modified. Claude Code must be installed and run as published by Anthropic, and customers may not remove, disable, or restrict any authentication method built into it (including methods that permit signing in with a Claude account or the user's own API key)." And: "Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf. Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or 3P inference provider credential (Amazon Bedrock, Google Cloud's Agent Platform, Microsoft Foundry). That usage is billed directly to the end user under their own agreement with Anthropic..." — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, naming: a product may say in plain text that it runs Claude Code, but may not use "Claude Code" or Anthropic names or logos as part of its own product or feature name or in a way that suggests endorsement — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, Agent SDK overview, verbatim: "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK. Use the API key authentication methods described in the Quickstart instead." — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- A, Agent SDK branding: allowed names are "Claude Agent" (preferred for dropdowns), "Claude" inside a menu labelled "Agents", or "{YourAgentName} Powered by Claude". Not permitted: "Claude Code" or "Claude Code Agent", and Claude Code-branded ASCII art or visuals. Use of the SDK is governed by the Commercial Terms — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- A, Consumer Terms (effective 8 Oct 2025), section 3 item 7, quoted by the fetch tool: "Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it," you may not "access the Services through automated or non-human means, whether through a bot, script, or otherwise." The page text fetched did not itself mention OAuth tokens or Claude Code; those rules live on the Claude Code legal page — [Consumer Terms](https://www.anthropic.com/legal/consumer-terms)
- 3P, 9 January 2026: Anthropic "tightened safeguards against spoofing the Claude Code harness" (words of Thariq Shihipar, Anthropic). Harnesses such as OpenCode sent request headers that made Anthropic's servers think the traffic came from the Claude Code CLI. Some accounts were banned by abuse filters and Anthropic said it was reversing those. OpenCode launched a $200 a month "OpenCode Black" tier in response (reported). Separately, xAI's use of Claude through Cursor was cut off under the Commercial Terms' rule on building competing models. VentureBeat did not say whether the January safeguard was server-side; other secondary sources say it was — [VentureBeat, 9 Jan 2026](https://venturebeat.com/technology/anthropic-cracks-down-on-unauthorized-claude-usage-by-third-party-harnesses)
- 3P, The Register, 20 Feb 2026: Section 3.7 of the Consumer Terms (the "automated or non-human means" clause) has read the same since 2024. In the week of 16 February 2026 Anthropic revised its legal and compliance page. The Register quotes the new wording as: "Using OAuth tokens obtained through Claude Free, Pro, or Max accounts in any other product, tool, or service" is "not permitted and constitutes a violation of the Consumer Terms of Service", and says the wording named the Agent SDK as an excluded product. It also quotes Shihipar in January: "Third-party harnesses using Claude subscriptions create problems for users and are prohibited by our Terms of Service", and that they "generate unusual traffic patterns without any of the usual telemetry that the Claude Code harness provides." OpenCode merged a commit on 19 February 2026 removing support for Claude Pro and Max account keys, citing "anthropic legal requests" — [The Register](https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access)
- 3P, single-source and unverified: a search summary reported that Anthropic sent a legal demand to OpenCode in March 2026 to remove its OAuth integration. Only one blog source supports it; I did not open it. The Register's "anthropic legal requests" commit message above is the verified fragment.
- 3P, 4 April 2026: from noon Pacific, Pro and Max subscribers "no longer" could "use your Claude subscription limits for third-party harnesses including OpenClaw"; such use moved to "a pay-as-you-go option billed separately from your subscription" (extra usage). The email said the policy "applies to all third-party harnesses and will be rolled out to more shortly". Boris Cherny (Anthropic, Claude Code) said subscriptions "weren't built for the usage patterns of these third-party tools" and called the change "more about engineering constraints". Anthropic gave a one-time credit equal to a month's subscription, redeemable by 17 April — [TechCrunch, 4 Apr 2026](https://techcrunch.com/2026/04/04/anthropic-says-claude-code-subscribers-will-need-to-pay-extra-for-openclaw-support/) (quotes as relayed by the fetch tool); the credit and bundle discounts also appear in [InfoWorld](https://www.infoworld.com/article/4154435/anthropic-cuts-openclaw-access-from-claude-subscriptions-offers-credits-to-ease-transition.html) via a search summary.
- 3P, 13 May 2026: VentureBeat described an Anthropic announcement (through @ClaudeDevs on X) as reversing the April policy by giving paid subscribers a separate monthly "Agent SDK" credit that also covers external agents such as OpenClaw. See section 2 — [VentureBeat, 13 May 2026](https://venturebeat.com/ai/anthropic-reinstates-openclaw-and-third-party-agent-usage-on-claude-subscriptions-with-a-catch/)

### Inferences
- The present rule, read as a whole: an editor may not hold, store, relay or exchange the user's subscription OAuth tokens, and may not present its own "Sign in with Claude" screen. It may start the unmodified `claude` binary and let the binary run its own login. The legal page says this in its last sentence of the "Authentication and credential use" section.
- The words "including those using the Agent SDK" in the developer sentence put the Agent SDK inside the "use API keys" instruction. Yet the help centre (section 2) says SDK use under a plan login still draws on plan limits. The two texts do not fit together, and I found no Anthropic page that reconciles them. For a product that is not itself the user's login (the user logs in to the binary on their own machine), the second sentence of the carve-out is the closest support, but it speaks only of the "Claude Code binary", not of the SDK.
- The enforcement history shows that Anthropic detects the traffic of programs that are not Claude Code by client headers and telemetry. A path that runs the real binary is invisible to that detection by construction; a path that re-implements the client is the one that was blocked.

### Gaps
- I did not find a statement from Anthropic that a Claude Code *host* (an editor that drives the SDK or `claude -p` with the user's plan login) is explicitly allowed or forbidden. The Zed and ACP route (section 5) is the nearest real-world case, and Anthropic's June pause did not change its status in writing.
- I could not read the full text of the February 2026 terms revision as it was first published (The Register's quote is the best source). The current legal page wording differs and is longer.
- The OpenCode legal-demand claim for March 2026 is single-sourced and unverified.

---

## 2. Agent SDK and `claude -p` under a subscription, and the 15 June 2026 change

### Takeaway
Anthropic announced on or about 13 May 2026 that, from 15 June 2026, `claude -p`, the Agent SDK, Claude Code GitHub Actions and third-party Agent SDK apps would stop drawing on plan limits and would draw on a separate monthly credit billed at API rates. It was paused: on 15/16 June Anthropic said no separate credit exists to claim and that subscription limits are unchanged. Anthropic's help article, dated 30 October 2026, still says that SDK, `claude -p` and third-party app use signed in with a plan "still draw from subscription limits". Zed's claim that terminal Claude Code was "the only way" is therefore not true as of December 2026 and was not true after 16 June 2026.

### Cited Findings
- A: Help-centre article "Use the Agent SDK with your Claude plan" (article 15036540), page dated 30 Oct 2026. The fetch tool, which summarises, reported these dated notes: (1) "June 15, 2026 update: The previously announced changes to Agent SDK usage are paused. For now, Agent SDK, `claude -p`, and third-party app usage still draw from subscription limits." (2) "October 7, 2026 update: Max, Ultra, and Team plans include monthly API credits", which cover the Claude API, Managed Agents, and the Agent SDK and `claude -p` when used with an API key from a linked Console organization; "if you're signed in with your Claude plan, the Agent SDK and `claude -p` still draw from your subscription limits." Quote marks reproduced only where the tool returned them. The article no longer lists per-plan Agent SDK credit amounts or the exhaustion behaviour — [Anthropic help centre 15036540](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- 3P (original announcement), 13 May 2026: monthly "Agent SDK" credit, "billed at API rates". Amounts: Pro $20, Max 5x $100, Max 20x $200, Team Premium $100 per seat, Enterprise Premium $200 per seat. Credits "don't roll over" and expire at month end. Once used up, programmatic use stops unless "extra usage" billing is on. "Interactive use, such as chatting in a browser or using Claude Code in a terminal, still draws on regular subscription limits." Counted as programmatic: `claude -p`, GitHub Actions, third-party tools such as OpenClaw, the Agent SDK. Lydia Hallie (Anthropic): "you don't pay extra. It's the same subscription, same price per month." — [VentureBeat, 13 May 2026](https://venturebeat.com/ai/anthropic-reinstates-openclaw-and-third-party-agent-usage-on-claude-subscriptions-with-a-catch/); the same list of counted uses appears in [The Decoder](https://the-decoder.com/claude-subscriptions-get-separate-budgets-for-programmatic-use-billed-at-full-api-prices/); the same amounts appear in Zed's post below. The original Anthropic text (the @ClaudeDevs post and the earlier version of article 15036540) was not retrievable; the amounts come from VentureBeat and Zed.
- 3P, Zed, 14 May 2026, "What Anthropic's New Claude Billing Means for Zed Users": from 15 June third-party agent and SDK usage, including ACP and `claude -p`, would draw from the new credit ($20, $100, $200); after it ran out, usage bills at API rates if extra usage is on, otherwise requests stop until the credit resets. Zed said running the official `claude` CLI in a terminal "uses your subscription's limits, not the new credit". Update dated 16 June 2026: Anthropic told subscribers the change "is not taking effect yet"; ACP, `claude -p`, the Agent SDK and third-party SDK apps "continue to work with subscriptions as before"; "There is no separate Agent SDK credit to claim, and subscription limits are unchanged"; Anthropic is revising the plan and will give advance notice — [Zed blog](https://zed.dev/blog/anthropic-subscription-changes) (quotes via fetch tool)
- 3P, Zed, 20 May 2026, "Terminal Threads Are Live in Zed": calls terminal threads "now the only way to keep using Claude Code in Zed with your existing Claude subscription", and cites an estimate of "15-30x more for heavy usage" for ACP under the credit. This was written before the pause. The page does not say that the post was later corrected — [Zed blog](https://zed.dev/blog/terminal-threads) (via fetch tool)
- A (platform docs): The separate October 2026 programme "API credits for Max, Ultra, and Team plans" gives Max $100, Ultra $200 and Team $20 per Standard seat and $100 per Premium seat (pooled, capped at $500) each billing cycle, to a linked Console organisation. It covers the Claude API, Claude Managed Agents, the Claude Agent SDK and the Console playground. It does not cover Claude Code or extra usage in the Claude apps. No rollover. It does not change plan usage limits. Pro and Enterprise are not eligible. When exhausted, API requests stop; "Usage is never charged to your Claude plan." — [Claude Platform docs](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers). These credits are API-key spend, not subscription use. They are a different thing from the paused June credit.
- A: `claude -p` runs like the SDK: "The Agent SDK gives you the same tools, agent loop, and context management that power Claude Code... To run Claude Code in non-interactive mode, pass `-p`". The CLI reference describes `claude -p "query"` as "Query via SDK, then exit" — [headless docs](https://code.claude.com/docs/en/headless), [CLI reference](https://code.claude.com/docs/en/cli-reference)
- A: `--bare` mode "never reads OAuth credentials or the system keychain"; it needs `ANTHROPIC_API_KEY` or `apiKeyHelper`. `CLAUDE_CODE_OAUTH_TOKEN` is also not read in bare mode. The docs say `--bare` "will become the default for `-p` in a future release". Plan for this: an editor that spawns `claude -p` on a plan login must not pass `--bare` today, and might one day need to opt out of it — [headless docs](https://code.claude.com/docs/en/headless), [authentication](https://code.claude.com/docs/en/authentication)
- A: In `-p` mode, if `ANTHROPIC_API_KEY` is set "the key is always used when present" (no approval prompt as in interactive mode). An editor that spawns `claude` must strip `ANTHROPIC_API_KEY` from the child's environment, or its user will be billed per token without a prompt — [authentication](https://code.claude.com/docs/en/authentication)

### Inferences
- December 2026 status: SDK and `claude -p` on a plan login draw on the plan's 5-hour and weekly limits, with no separate pool, per Anthropic's own article dated 30 October 2026. Anthropic has said it will give advance notice before changing this, so it can change; the June plan shows that a change can be announced about a month ahead.
- If the paused plan returns, the figures to expect are those of May: $20 / $100 / $200 a month at API rates, which is small next to the weekly allowance of a heavy agent user.
- The paused change distinguished by *what runs*: interactive Claude Code vs programmatic (`-p`, SDK, Actions, third-party SDK apps). It did not distinguish by whose UI shows it. So a pseudo-terminal path (section 3) would have stayed on plan limits and a stream-json path (section 4) would have moved.

### Gaps
- Anthropic's own May 2026 announcement text and the original per-plan table are not retrievable now (the article was overwritten). Amounts rest on VentureBeat and Zed. Ultra's and Enterprise standard-seat amounts for the paused credit are not reported anywhere I found.
- Not found: any Anthropic definition of "Agent SDK usage" beyond the VentureBeat list; and how Anthropic would tell an SDK-spawned `claude` from an interactive one (probably an entrypoint flag, unverified).
- A VentureBeat summary said the original plan sat in an "Anthropic reinstates" article; I did not find out whether Anthropic ever re-enabled subscription use for third-party harnesses such as OpenClaw outside the SDK-credit design. Treat the OpenClaw status after June as unknown.

---

## 3. Interactive `claude` in a pseudo-terminal, and what the editor can do around it

### Takeaway
Running the real interactive `claude` CLI in the editor's own terminal panel is ordinary interactive use; Anthropic's help article says terminal and supported-IDE use share one pool, and that Cursor and other VS Code forks are supported. The editor can add much around the process: the IDE protocol (a local WebSocket MCP server found by a lockfile, documented only in part and reverse-engineered by others), hooks (command and HTTP handlers that can block or ask on tool calls), the status line (JSON with plan usage), `--settings`, `--plugin-dir`, `--mcp-config`, JSONL transcripts, and `--resume`.

### Cited Findings
**Billing and limits**
- A: "IDE usage counts toward the same usage limits shared across Claude and Claude Code." Pro and Max have "a five-hour session limit and a weekly limit"; Ultra has a weekly limit and "verified Ultra accounts don't have a five-hour session limit"; Max and Ultra also have "a separate weekly limit for Fable." "All activity in both tools counts against the same limits." Supported IDEs named: "Cursor and other VS Code forks" and JetBrains — [Using Claude Code with your Pro or Max plan](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan) (page dated 30 Oct 2026; read through a summarising tool)
- A: The help article page uses the term "usage credits" for extra usage. Extra usage "billed through Claude Code use standard API rates... distinct from Pro/Max/Ultra plan pricing"; auto-reload is managed in the Console. If `ANTHROPIC_API_KEY` is set, Claude Code "will use this API key... instead of your Claude subscription"; `/login` switches back — same article
- A: A "wrap-up allowance" lets a response finish when the 5-hour limit is hit mid-response; "small and capped", counts toward the weekly limit; Pro once per weekly period, Max each five-hour limit; rolling out gradually — same article
- A: "Resume this conversation?" dialog on Pro, Max and Ultra warns of the share of the 5-hour limit that a long resumed conversation would use after a cache expiry — [sessions docs](https://code.claude.com/docs/en/sessions)
- A, promotion: a help article is titled "Claude Code May-July 2026 weekly limits promotion"; a search snippet says weekly Claude Code limits were 50% higher from 13 May to 31 August 2026 and that 5-hour limits were not affected. A third-party guide says a boost ended 13 September 2026; that is unverified — [help article 15910845](https://support.claude.com/en/articles/15910845-claude-code-may-july-2026-weekly-limits-promotion) (snippet only; not opened)
- 3P: reports in 2026 that Anthropic doubled 5-hour limits for Pro, Max, Team and seat-based Enterprise plans and removed a peak-hours reduction for Pro and Max in May 2026 (search summary only; unverified).
- I found no Anthropic text that gives the numeric size of the 5-hour or weekly limit for any plan in December 2026. The plan multipliers reported are Max at 5x or 20x of Pro's per-session usage (the Max tiers) and a pricing-page summary reports weekly allowance of 5x (Max) and 10x (Ultra) relative to Pro (3P summary of the pricing page, unverified).

**Does an editor's terminal count as "ordinary use"?**
- A: "Editors that can't install the extension: install the CLI and run `claude` in the editor's integrated terminal instead. The CLI works in any terminal." — [IDE integrations](https://code.claude.com/docs/en/ide-integrations)
- A: The CLI "can connect to the extension from the integrated terminal or an external terminal" for diff viewing and diagnostic sharing; inside an external terminal run `/ide`. Supported hosts named in the docs are VS Code, Cursor and other VS Code forks (Devin Desktop and Kiro are named); JetBrains is named in the help centre — [IDE integrations](https://code.claude.com/docs/en/ide-integrations)
- 3P: Zed's Terminal Threads run the CLI in a managed terminal; Zed says it uses the plan's limits; Zed's sidebar titles follow the running process and Zed notifies when a process needs attention — [Zed Terminal Threads](https://zed.dev/blog/terminal-threads)

**The IDE protocol**
- A (partial documentation): "When the extension is active, it runs a local MCP server that the CLI connects to automatically." The server is named `ide` and hidden from `/mcp`. It binds to 127.0.0.1 on a random port in 10000-65535 (not configurable), unencrypted `ws://`, and a fresh random token is written for each activation to a lock file `~/.claude/ide/<port>.lock` (mode 0600 in a 0700 directory; `$CLAUDE_CONFIG_DIR/ide/` if that variable is set). The CLI must send the token in the `X-Claude-Code-Ide-Authorization` header. Through it the CLI "opens diffs in VS Code's native diff viewer", "reads your current selection for @-mentions" and runs notebook cells. Model-visible tools: `mcp__ide__getDiagnostics` (read-only) and `mcp__ide__executeCode` (Jupyter, confirmed by a Quick Pick). The chat panel uses a separate built-in server `claude-vscode` (hook names `mcp__claude-vscode__getDiagnostics`) — [IDE integrations](https://code.claude.com/docs/en/ide-integrations). The docs page does not give the message schema, the lockfile fields, or the environment variables (the fetch covered the first 100,000 of 110,591 characters).
- A: `--ide` "Automatically connect to IDE on startup if exactly one valid IDE is available"; in `--bare` interactive sessions "Claude Code also skips the automatic IDE connection unless you pass `--ide`" — [CLI reference](https://code.claude.com/docs/en/cli-reference), [headless](https://code.claude.com/docs/en/headless)
- 3P, reverse-engineered, `coder/claudecode.nvim` PROTOCOL.md: lock file `~/.claude/ide/[port].lock` holds `pid`, `workspaceFolders`, `ideName`, `transport` ("ws") and `authToken` (32 lowercase hex characters). The IDE sets `CLAUDE_CODE_SSE_PORT` (the WebSocket port) and `ENABLE_IDE_INTEGRATION="true"` in the environment of the terminal it starts `claude` in; Claude uses the port to find the lock file. Header `x-claude-code-ide-authorization`. JSON-RPC 2.0 over WebSocket "based on MCP spec 2025-03-26". Twelve tools in the VS Code extension: `openFile`, `openDiff` (blocking; returns `FILE_SAVED` or `DIFF_REJECTED`), `getCurrentSelection`, `getLatestSelection`, `getOpenEditors`, `getWorkspaceFolders`, `getDiagnostics`, `checkDocumentDirty`, `saveDocument`, `close_tab`, `closeAllDiffTabs`, `executeCode`. Notifications from IDE to Claude: `selection_changed` (text, path, range) and `at_mentioned` (path, 0-based line range). The page says it is "based on reverse-engineering the VS Code extension" and contains no Anthropic endorsement — [claudecode.nvim PROTOCOL.md](https://github.com/coder/claudecode.nvim/blob/main/PROTOCOL.md) (via fetch tool)
- 3P: Emacs has `manzaltu/claude-code-ide.el` (MCP-based bidirectional integration, ediff diffs, flymake and flycheck diagnostics, project.el) and simpler terminal wrappers such as `stevemolitor/claude-code.el` — [claude-code-ide.el](https://github.com/manzaltu/claude-code-ide.el) (search summary only; protocol detail not verified)
- A: Zed does not use this protocol. Its first-party route is the ACP adapter (section 5).
- A: I found no Anthropic statement that invites, forbids or acknowledges third-party implementations of the `ide` protocol. The docs say only that the VS Code and JetBrains integrations exist and that other editors run the CLI in a terminal.

**Hooks**
- A: 34 events, including `SessionStart`, `SessionEnd`, `UserPromptSubmit`, `Stop`, `StopFailure`, `PreToolUse`, `PermissionRequest`, `PermissionDenied`, `PostToolUse`, `PostToolUseFailure`, `SubagentStart/Stop`, `TaskCreated/Completed`, `PreCompact/PostCompact`, `PreModelSwitch/PostModelSwitch`, `Elicitation`, `ConfigChange`, `CwdChanged`, `FileChanged`, `WorktreeCreate`, `Notification` (matchers such as `permission_prompt` and `idle_prompt`), `MessageDisplay`. Five handler types: `command` (JSON on stdin), `http` (POST of the JSON), `mcp_tool`, `prompt`, `agent` (experimental). Common input fields: `session_id`, `prompt_id`, `transcript_path`, `cwd`, `permission_mode`, `hook_event_name` — [hooks reference](https://code.claude.com/docs/en/hooks) (first 100,000 of about 300,000 characters read; some details come from the summary)
- A: `PreToolUse` can return `permissionDecision` of `allow`, `deny`, `ask` or `defer`, plus `updatedInput`; exit code 2 blocks. The summary stated "A hook can deny but can't approve silently" for exit 0 with no decision. `PermissionRequest` returns `hookSpecificOutput.decision.behavior` (`allow` or `deny`). The `terminalSequence` output field (OSC 0/1/2/9/99/777 or BEL) is honoured in interactive sessions only — [hooks reference](https://code.claude.com/docs/en/hooks)
- A: With `--settings`, hooks pass for the session ("Values you set here override the same keys in your `settings.json` files"; the file may be up to 2 MiB; "most lists merge"). So an editor can inject an HTTP hook that posts every event to a local port, with no change to the user's own files — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- A: In `-p` mode, `--bare` skips hooks given by `--settings`.

**Other surfaces**
- A, status line: the configured command gets JSON on stdin with `session_id`, `transcript_path`, model, context-window figures, cost and, for claude.ai Pro, Max and Ultra subscribers, `rate_limits.five_hour.used_percentage`, `rate_limits.seven_day.used_percentage` and each window's `resets_at`; `rate_limits` appears only after the first API response — [status line docs](https://code.claude.com/docs/en/statusline) (from the saved page text). This is the only documented way for a host to show the user's remaining plan limits.
- A, sessions: transcripts are JSONL at `~/.claude/projects/<project>/<session-id>.jsonl`; "The entry format is internal to Claude Code and changes between versions, so scripts that parse these files directly can break on any release." Retention is 30 days by default (`cleanupPeriodDays`). `CLAUDE_CONFIG_DIR` and `CLAUDE_CODE_PROJECT_DIR_NAME` let a host that embeds Claude Code place the data. `claude --resume <id | name | path-to-.jsonl>` and `--session-id <uuid>` exist. `claude -p` and SDK sessions are hidden from the picker but can be resumed by ID — [sessions docs](https://code.claude.com/docs/en/sessions)
- A, `--plugin-dir` (directory or zip, session only), `--mcp-config` (servers from files or strings) — [CLI reference](https://code.claude.com/docs/en/cli-reference). The hooks docs say that plugins can carry hooks and MCP servers (the hooks page links a plugin `hooks.json`).
- A, Remote Control: connects claude.ai/code or the Claude apps to a local Claude Code session. "Subscription: available on Pro, Max, Ultra, Team, and Enterprise plans. API keys are not supported." A token from `claude setup-token` "can't establish Remote Control sessions". Start with `claude --remote-control` or `claude remote-control` — [Remote Control](https://code.claude.com/docs/en/remote-control), [authentication](https://code.claude.com/docs/en/authentication). It is a Claude-app feature for the user, not an integration point for a host editor.
- A, `claude auth status --text` (v2.1.318 or later) prints when a claude.ai login ends; hosts can warn users before expiry — [authentication](https://code.claude.com/docs/en/authentication)

### Inferences
- The pseudo-terminal route is the lowest-risk one. It uses the unmodified binary with a login that the CLI itself performs, which is exactly the carve-out in the legal page, and the limits are the plain interactive ones.
- What the editor does not control in this route: it sees terminal bytes, not structured messages. To get structure it must add side channels: an HTTP hook (events, tool calls, approvals via `PermissionRequest` and `PreToolUse`), the `ide` WebSocket server (diff review through `openDiff`, selection and open-file context), the status line command (plan usage), and the transcript file (undocumented format; read at your own risk). These side channels are all documented except the exact `ide` handshake, which comes from reverse engineering.
- Because `PreToolUse` and `PermissionRequest` hooks can allow or deny, an editor can build its own approval UI in interactive mode. It cannot turn the TUI's own prompt into a native widget; the user would see both unless the editor's hook answers first.
- The `ide` protocol is exposed by every editor that implements the lockfile; the VS Code extension is the reference. As it is undocumented in full, any change in a Claude Code release can break a third-party implementation without notice. The plugin and hook surfaces are documented and have version notes, so they are the safer contract.

### Gaps
- No Anthropic statement on third-party `ide` servers. No data on the `ide` protocol in the current release beyond the 3P reverse-engineering (which may be older than the 2.1.3xx CLI).
- No official numeric weekly or 5-hour limits per plan in December 2026 (see above).
- I did not read the Emacs package source, so the Emacs protocol claims are from search summaries.
- The second half of the hooks page (about 200,000 characters) was not read, including the `-p` specifics and HTTP-hook details.

---

## 4. Stream-JSON, `--permission-prompt-tool`, `canUseTool`

### Takeaway
These give a host a complete, structured, bidirectional control channel: every assistant message, tool call, and result in as JSON lines; user turns in as JSON lines; and each permission request routed to the host. All of it is Agent SDK / `claude -p` usage by Anthropic's own definition ("Query via SDK"). On a plan login it draws on plan limits today (section 2), and it is the category that the paused June change would have moved to a separate API-rate credit. It is also the category that the legal page tells product developers to run on API keys.

### Cited Findings
- A: `--input-format` (`text`, `stream-json`) and `--output-format` (`text`, `json`, `stream-json`) for print mode; `--include-partial-messages` (needs `--print` and `stream-json`) emits token deltas; `--replay-user-messages` re-emits user messages for acknowledgement; `--include-hook-events` adds hook lifecycle events to the stream — [CLI reference](https://code.claude.com/docs/en/cli-reference)
- A: `stream-json` gives "newline-delimited JSON for real-time streaming"; `--output-format stream-json --verbose --include-partial-messages` streams tokens; the `system/init` event carries the model, tools, MCP servers, plugins and a `capabilities` array for feature detection; `system/api_retry` events carry error categories including `authentication_failed`, `rate_limit`, `billing_error`; subagent messages carry `parent_tool_use_id` — [headless docs](https://code.claude.com/docs/en/headless)
- A: `--permission-prompt-tool` "Specify an MCP tool to handle permission prompts in non-interactive mode" (name `mcp__<server>__<tool>`; the server must be one the run loads). `--permission-prompts` defaults to `host`: "Claude Code sends them to the Agent SDK host or the `--permission-prompt-tool` tool"; `none` denies. In manual mode in `-p`, "a call that needs approval is denied unless something approves it, such as a `PermissionRequest` hook or a `--permission-prompt-tool`" — [CLI reference](https://code.claude.com/docs/en/cli-reference), [headless](https://code.claude.com/docs/en/headless)
- A: SDK `canUseTool` fires "whenever Claude needs user input" and "pauses execution until you return a response". The host may: approve, approve with a modified `updatedInput`, approve and persist a suggested rule (`updatedPermissions`), reject with a message, or redirect through streaming input. It also receives `AskUserQuestion` calls (questions with 2-4 options) and returns answers. The callback "can stay pending indefinitely"; a `PreToolUse` `defer` decision lets the process exit and resume. An earlier step (deny rules, permission mode, allow rules) can decide before the callback runs — [SDK user input](https://code.claude.com/docs/en/agent-sdk/user-input)
- A: Tool input shapes are visible to the host, for example `Edit`: `file_path`, `old_string`, `new_string`; `Write`: `file_path`, `content`. That is enough to render a diff before approval — [SDK user input](https://code.claude.com/docs/en/agent-sdk/user-input)
- A: Streaming input permits interrupts and follow-up messages mid-run; `interrupt()` exists; SIGINT ends a turn — [SDK user input](https://code.claude.com/docs/en/agent-sdk/user-input), [headless](https://code.claude.com/docs/en/headless)
- A: Sessions: `--resume`, `--continue`, `--session-id`, `--fork-session`; resume restores history, model and (for terminal resumes) permission mode; MCP servers, plugins, `--settings` and tool flags must be passed again — [sessions docs](https://code.claude.com/docs/en/sessions)
- A: The SDK "is a library that runs the Claude Code binary" and supports hooks, subagents, MCP, permissions, sessions, plugins — [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview). So the SDK is a wrapper over the same `claude` process that an editor could also spawn itself.
- A: The cost figure printed by `--output-format json` (`total_cost_usd`) is a "client-side estimate" and can differ from the bill — [headless docs](https://code.claude.com/docs/en/headless)

### Inferences
- For billing, "SDK or `claude -p`" is decided by how the process is started, not by who wrote the host. An editor that launches `claude -p --input-format stream-json` itself and an editor that uses the SDK package are in the same category.
- This path gives the best editor UX (native approvals, native diffs from `Edit` input, structured tool cards, resume), at the cost of being in the category Anthropic has twice tried to meter.
- Some interactive features are not available in `-p` (`/login`, terminal UI commands), so login must happen elsewhere: the user runs `claude auth login` or `/login` in a terminal first. The editor does not touch credentials, which stays inside the carve-out.

### Gaps
- No Anthropic statement says whether a host that spawns the *unmodified* `claude -p` with a user's own login is a "third-party app built on the Agent SDK" for the purposes of the legal page. Practically, the 4 April 2026 cut-off targeted harnesses that sent subscription tokens from their own code; no source says that spawning the real binary was blocked.

---

## 5. The Agent Client Protocol adapter for Claude (Zed)

### Takeaway
Zed's adapter (`zed-industries/claude-agent-acp`, formerly named `claude-code-acp`) is built on the official Claude Agent SDK and runs the `claude` CLI underneath, so its billing is the Agent SDK category in section 2: plan limits today, and the category that the paused June change would have moved to a credit. Zed states that "Claude Agent owns its own authentication and billing."

### Cited Findings
- A (README, via fetch tool): the adapter is "built on the official Claude Agent SDK" to "implement an ACP agent", and it runs the `claude` CLI; standalone builds bundle the CLI, or `CLAUDE_CODE_EXECUTABLE` points to the user's own install, which must be Claude Code 2.1.328 or newer for sessions with MCP servers or settings. Apache-2.0. The README says nothing about subscriptions or billing. Features: @-mentions, images, slash commands, tool calls with permission requests, file-change diffs and edit review, TODO lists, nested subagent transcripts, terminals, client MCP servers, `/mcp` and `/plugin` — [claude-agent-acp](https://github.com/zed-industries/claude-agent-acp)
- A (Zed docs, via fetch tool): "Claude Agent owns its own authentication and billing"; run `/login` in a thread to choose an API key or sign in "with Claude Code where supported"; "Zed doesn't charge for External Agents. Billing, terms, retention, and data handling are between you and the agent provider." Zed's own API key setting is not used for it — [Zed external agents](https://zed.dev/docs/ai/external-agents)
- 3P: Zed's blog posts name ACP under the paused credit scheme (section 2). After the 16 June update, ACP "continue[s] to work with subscriptions as before" — [Zed blog](https://zed.dev/blog/anthropic-subscription-changes)
- 3P: ACP registry went live on 28 January 2026 and JetBrains joined ACP in October 2025 — [Zed blog index](https://zed.dev/blog) (titles and dates only)

### Inferences
- The adapter shows that an editor can offer structured Claude, with edit review, over a spawned `claude` using the user's own login. It is not the "terminal" path, so the Zed June warning applied to it and may apply again.
- Whether Anthropic regards Zed (a third party hosting the SDK with a plan login) as acceptable is not stated anywhere; Anthropic told subscribers that ACP use continues to work with subscriptions. That is a statement about billing, not a licence.

### Gaps
- The previous adapter name (`claude-code-acp`) and renaming date were not confirmed from the repository history.
- Whether the adapter's login flow runs through the unmodified CLI is not stated in the README; the Zed docs say "Claude Code where supported".

---

## 6. `claude setup-token` and `CLAUDE_CODE_OAUTH_TOKEN`

### Takeaway
`claude setup-token` mints a one-year OAuth token for the user's own subscription, for CI and scripts where a browser login is impossible. It is a credential of the user for their own use of the Claude Code binary. Anthropic's terms forbid a product from collecting, storing or intermediating such credentials, so an editor should not ask users to paste one into the editor's own storage or settings and then use it itself.

### Cited Findings
- A, verbatim: "For CI pipelines, scripts, or other environments where interactive browser login isn't available, generate a one-year OAuth token with `claude setup-token`". The command "does not save the token anywhere"; set it as `CLAUDE_CODE_OAUTH_TOKEN`. "This token authenticates with your Claude subscription and requires a Pro, Max, Ultra, Team, or Enterprise plan. It can't establish Remote Control sessions or fetch claude.ai connectors. MCP servers you configure locally still work." Bare mode does not read it — [authentication](https://code.claude.com/docs/en/authentication)
- A: Precedence of credentials: cloud provider variables, then `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY`, `apiKeyHelper`, then `CLAUDE_CODE_OAUTH_TOKEN`, then Anthropic profiles, then `/login` subscription credentials (default) — [authentication](https://code.claude.com/docs/en/authentication)
- A: Credentials are stored in the macOS Keychain (fallback `~/.claude/.credentials.json`, 0600), `~/.claude/.credentials.json` on Linux, and `%USERPROFILE%\.claude\.credentials.json` on Windows; `CLAUDE_CONFIG_DIR` relocates them — [authentication](https://code.claude.com/docs/en/authentication)
- A: "Developers may not collect, store, or intermediate Claude.ai credentials or session tokens" — [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A, GitHub Actions and CI use `claude setup-token` in Anthropic's own docs, so the token is legitimate for the user's own scripts (the authentication page above).

### Inferences
- A host that reads the user's keychain entry or `.credentials.json` to call the API itself is the precise behaviour that was blocked in January 2026. A host that only passes `CLAUDE_CODE_OAUTH_TOKEN` through to the child `claude` process is closer to the carve-out, but it would then handle the token, which the "collect, store, or intermediate" sentence forbids. The conservative design lets the CLI keep its own credentials and gives the editor nothing to store.
- `setup-token` tokens cannot start Remote Control, so they are a poor basis for a general editor login.

### Gaps
- No Anthropic statement on whether a host may relay a user-pasted `setup-token` to the child CLI.

---

## 7. Subscription limits in late 2026

### Takeaway
Plans have a rolling 5-hour limit and a weekly limit, shared by claude.ai and Claude Code, and by the IDE and terminal surfaces alike. Extra usage is billed at API rates. The only IDE-versus-terminal difference I found is that Anthropic treats them as one pool. Exact numbers are not published in the sources I could open.

### Cited Findings
- A: see section 3: 5-hour and weekly limits for Pro and Max; weekly only for Ultra (verified accounts); a separate weekly limit on "Fable" for Max and Ultra; one shared pool for Claude and Claude Code; IDE use counts the same; wrap-up allowance; extra usage ("usage credits") at API rates — [help article 11145838](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan)
- A: Plans eligible for Claude Code on a login: Pro, Max, Ultra, Team, Enterprise — [authentication](https://code.claude.com/docs/en/authentication)
- A: Status line `rate_limits` fields give the live percentage used and reset time for the 5-hour and 7-day windows (Pro, Max and Ultra only) — [status line docs](https://code.claude.com/docs/en/statusline)
- A: A May to July 2026 weekly-limit promotion existed (snippet: 50% higher weekly Claude Code limit from 13 May to 31 August 2026) — [help article 15910845](https://support.claude.com/en/articles/15910845-claude-code-may-july-2026-weekly-limits-promotion) (snippet only)
- A: Max, Ultra and Team monthly API credits ($100, $200, $20 or $100 a seat) "can't be used in Claude Code or the Claude apps", and "Credits don't change your usage limits in Claude or Claude Code" — [help article 11145838](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan), [platform docs](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)
- 3P: Pro is described as about 10 to 40 Claude Code prompts per five hours in an older help text, now stale (search summary) — not usable.

### Inferences
- An editor that wants to avoid surprising users should show the status line `rate_limits` data, and should tell users when its path is the Agent SDK category (in case the June plan returns).

### Gaps
- Numeric limits per plan for December 2026: not found in any source I could open. The 2025 figures are stale.
- Whether the 50% weekly promotion ended or was made permanent: unverified.

---

## 8. Enterprise and cloud routes that are not ordinary API billing

### Takeaway
Team and Enterprise seats include Claude Code under the same OAuth path as individual plans, so the interactive-CLI route works for them. Cloud-provider routes (Bedrock, Google Cloud's Agent Platform (Vertex), Microsoft Foundry) and a self-hosted "Claude apps gateway" are supported by Claude Code itself and bill the customer's cloud account, not a Claude plan.

### Cited Findings
- A: "Claude for Teams and Claude for Enterprise provide the best experience for organizations using Claude Code. Team members get access to both Claude Code and Claude on the web with centralized billing and team management." Members "install Claude Code and log in with their claude.ai accounts" — [authentication](https://code.claude.com/docs/en/authentication)
- A: Cloud providers: set `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY` before `claude`; they sit highest in the credential order. The Commercial Terms apply, "whether you're using the Claude API directly (1P) or accessing it through Amazon Bedrock or Google Cloud's Agent Platform (3P)" — [authentication](https://code.claude.com/docs/en/authentication), [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- A: A self-hosted "Claude apps gateway" (`claude gateway --config gateway.yaml`) signs developers in with corporate SSO and routes to Bedrock, Agent Platform or Foundry; managed settings can require it (`forceLoginMethod: "gateway"`) — [authentication](https://code.claude.com/docs/en/authentication), [CLI reference](https://code.claude.com/docs/en/cli-reference)
- A: Admin controls: `forceLoginMethod`, `forceLoginOrgUUID`, `allowedProviders` (v2.1.285 or later) in managed settings. With `forceLoginOrgUUID` set, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `apiKeyHelper` are blocked at start-up — [authentication](https://code.claude.com/docs/en/authentication)
- A: Team Standard seats receive $20 and Premium $100 of API credits a month (pooled, capped at $500), for the API and Agent SDK on API keys in a linked Console org, not for Claude Code. Enterprise is not eligible for these credits — [platform docs](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers). VentureBeat's May report of "Enterprise (Premium): $200 per seat" for the paused credit does not match the October programme.
- A: A Console login without an API key is possible ("Anthropic profile", `user_oauth`), in v2.1.242 or later; it is billed to the Console organisation — [authentication](https://code.claude.com/docs/en/authentication)
- A: Team and Enterprise owners must turn on Remote Control for their organisation — [Remote Control](https://code.claude.com/docs/en/remote-control)

### Inferences
- For an editor that targets organisations, the interactive-CLI path needs no extra work: the CLI honours managed settings, SSO and cloud-provider variables. An editor that spawns the CLI should pass the parent environment through, since an organisation may set the provider by environment variable.

### Gaps
- No Anthropic text on whether Team or Enterprise seat terms differ for third-party hosts; the Commercial Terms apply to those users per the legal page, and I did not read them in full.

---

## 9. Ranking: safest to riskiest for subscription compatibility

1. **Interactive `claude` in the editor's terminal panel (pty), with side channels: hooks over `--settings`, the `ide` server, status line, transcripts.** Safest. Real binary, CLI-owned login, plain interactive limits, named by Anthropic as the way for editors without an extension. Sources: [IDE integrations](https://code.claude.com/docs/en/ide-integrations), [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance), [Zed terminal threads](https://zed.dev/blog/terminal-threads). Cost: structure comes from side channels, the `ide` handshake is undocumented, transcript format is internal. What the editor controls: events, tool calls and approvals via hooks; diffs and context through the `ide` server; the user sees Anthropic's TUI.
2. **Spawning the user's installed `claude` with `-p` and `stream-json` in and out, `--permission-prompt-tool` or hooks for approvals; no credential handling by the editor.** Best editor UX (own message list, tool cards, approvals, diffs from `Edit` input, resume). Unmodified binary, user's own login, and as of 30 October 2026 Anthropic's help centre says it draws on plan limits. Risk: it is the "Agent SDK / `claude -p`" category that Anthropic announced on 13 May 2026 to meter separately at API rates ($20 / $100 / $200 a month), paused 15/16 June 2026 with a promise of notice; the legal page also tells product developers to use API keys. Do not pass `--bare`; strip `ANTHROPIC_API_KEY` from the child environment.
3. **Agent SDK package (Python or TypeScript) driving the user's login via the bundled or installed binary, or the ACP adapter built on it.** Same billing category as 2, with more official tooling (`canUseTool`, hooks, sessions). Same risk as 2 plus the Agent SDK overview sentence that third parties may not "offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK", so the editor must never offer a login screen of its own. Zed ships this and Anthropic confirmed to subscribers that ACP continues to work with subscriptions, but that is a billing statement, not a licence.
4. **Passing a user's `claude setup-token` token (`CLAUDE_CODE_OAUTH_TOKEN`) through to the child CLI.** The editor would store or relay a credential, which "collect, store, or intermediate" prohibits; the token is built for the user's own CI. Avoid, or ask the user to set it in their own shell.
5. **Reading the user's keychain or `.credentials.json` token, or doing the OAuth flow in the editor, and calling the API directly (the OpenCode pattern).** Prohibited in writing, blocked technically on 9 January 2026, clarified on the legal page in February 2026, with named harnesses cut off from plan limits on 4 April 2026. Not usable.

Not on the list because they are not subscription use: API key (Console) billing; Bedrock, Agent Platform and Foundry credentials; the October 2026 monthly API credits (they do not cover Claude Code and are API-key spend).

Hybrid worth stating: paths 1 and 2 can be offered together. A terminal pane gives the safe default; a structured pane over `-p stream-json` can be offered with a notice that it is Agent SDK usage on the plan and may be metered separately if Anthropic revives the June plan.

---

## Source list (all fetched 2026-12-03)

Anthropic:
- https://code.claude.com/docs/en/legal-and-compliance
- https://code.claude.com/docs/en/authentication
- https://code.claude.com/docs/en/headless
- https://code.claude.com/docs/en/cli-reference
- https://code.claude.com/docs/en/ide-integrations
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/sessions
- https://code.claude.com/docs/en/statusline
- https://code.claude.com/docs/en/remote-control
- https://code.claude.com/docs/en/agent-sdk/overview
- https://code.claude.com/docs/en/agent-sdk/user-input
- https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan
- https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers
- https://www.anthropic.com/legal/consumer-terms

Third parties:
- https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access
- https://venturebeat.com/technology/anthropic-cracks-down-on-unauthorized-claude-usage-by-third-party-harnesses
- https://venturebeat.com/ai/anthropic-reinstates-openclaw-and-third-party-agent-usage-on-claude-subscriptions-with-a-catch/
- https://techcrunch.com/2026/04/04/anthropic-says-claude-code-subscribers-will-need-to-pay-extra-for-openclaw-support/
- https://the-decoder.com/claude-subscriptions-get-separate-budgets-for-programmatic-use-billed-at-full-api-prices/
- https://zed.dev/blog/anthropic-subscription-changes
- https://zed.dev/blog/terminal-threads
- https://zed.dev/docs/ai/external-agents
- https://github.com/zed-industries/claude-agent-acp
- https://github.com/coder/claudecode.nvim/blob/main/PROTOCOL.md
- https://github.com/manzaltu/claude-code-ide.el (search summary only)

Not retrievable: thenewstack.io pages (HTTP 403); the original May 2026 Anthropic announcement and the original text of the February 2026 terms revision.
