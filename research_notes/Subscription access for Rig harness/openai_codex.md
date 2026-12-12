# OpenAI Codex under a ChatGPT subscription: integration paths for a third-party editor (state of 2026-12-03)

Method note. Research ran 2026-12-03. Primary sources were read through WebFetch, which returns a model-written digest of each page, not raw text. Quotes below are the ones the digest returned as quoted. Treat them as near-verbatim, and re-check the decisive ones against the live page before putting them in a contract or UI string. Two pages could not be read (thenewstack.io returned 403; the changelog was only partly readable), so some items rest on search-engine summaries and are marked. Docs have moved: developers.openai.com/codex/* now 308-redirects to learn.chatgpt.com/docs/* (confirmed for /codex/app-server, /codex/auth, /codex/sdk.md, /codex/hooks.md). Both hosts still serve OpenAI's Codex docs.

Naming caution. The usage-limit page lists models called "GPT-6.2 Astra", "GPT-6.2 Sol", "GPT-6 Luna" and so on. I report them as the page gave them and did not verify them elsewhere.

---

## 1. Terms: what OpenAI says about ChatGPT-plan credentials in third-party tools

### Takeaway
By late 2026 this is no longer only a tolerated grey area. OpenAI runs a documented program, "Sign in with ChatGPT" with "ChatGPT plan usage", in which a third-party app gets its own OAuth client and uses the user's plan allowance, with user-set caps. Open-source and locally hosted tools may join through developer docs, and paid or remotely hosted apps must go through an interest form. A host that is a proprietary or commercial editor needs OpenAI's approval for the plan-usage route. Separately, running the unmodified `codex` binary (or `codex app-server`) with the user's own `codex login` is the documented first-party product and needs no approval. I found no OpenAI text that bans third-party harnesses, and no single OpenAI policy page that names OpenCode, Cline or Zed as permitted.

### Cited Findings
**The program (OpenAI's own pages)**
- The help-center article "Using your ChatGPT plan in other apps and sites" says "Go, Plus, Pro, and Business subscribers can choose to use their plan in participating commercial apps and sites" (the digest shortened the sentence; the page adds "that support this feature"). Enterprise and Edu are not mentioned in the digest of that article. — [help.openai.com/en/articles/20001542](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
- Same article, how usage is counted: "eligible AI requests use the included ChatGPT Work and Codex allowance or applicable credits available under your plan." Sharing the plan gives the app no access to conversations or memories, and no API key is shared. — same URL
- Same article, caps: "An app limit is a cap - not a separate pool of usage." Users set weekly app limits under Settings > Usage > App limits. "The app can reach its limit while you still have ChatGPT usage remaining." — same URL
- Same article, credits: use of credits after the included allowance is an opt-in that is "off by default", and "An app must have its usage limit set to 100% to be able to use credits after included usage runs out." — same URL
- Same article, Business: admins allow plan usage per app under Tenant settings > External access and set a workspace sharing limit under Usage limits > ChatGPT plan; "Permission to sign in and permission to use your plan are separate." — same URL
- Same article, scope warning: "Some capabilities available in ChatGPT or through the OpenAI API may not be available" when using the plan in another app; apps may charge separately ("Their subscriptions and charges are separate from your ChatGPT plan and credits."). "Supported open-source tools remain available to all ChatGPT users." — same URL
- Partner directory (undated page, partial listing): apps with plan usage are Amp Code, Conductor, Dactyl, Devin (not on Business plans), Hermes Agent, Hyperagent, Kilo Code, Lovable (coming soon), Notion, Vercel, Vorflux, Warp. Open-source integrations listed: OpenClaw, OpenCode, Pi, T3. Cline and Zed did not appear on this page. "Connecting an app does not add a new allowance, and the app may have its own fees." The page says eligible Go, Plus, Pro and Business subscribers can use their plan. — [learn.chatgpt.com/docs/sign-in-with-chatgpt](https://learn.chatgpt.com/docs/sign-in-with-chatgpt)
- Developer docs, availability: "These docs explain ChatGPT plan usage for open-source and locally hosted apps." For paid or remotely hosted apps, "complete the interest form" instead. — [developers.openai.com/siwc/token-sharing-open-source](https://developers.openai.com/siwc/token-sharing-open-source)
- Developer docs, quickstart: "Sign in with ChatGPT is currently available to selected commercial partners through a limited trial. ChatGPT plan usage is available to all open-source partners and selected private clients." Eligible users are Plus and Pro per the quickstart (the help article also lists Go and Business; the two pages disagree, so check the live pages). — [developers.openai.com/siwc/quickstart.md](https://developers.openai.com/siwc/quickstart.md)
- Request-a-client-ID page: Sign in with ChatGPT is "currently offered to a select group of commercial partners"; the route in is the interest form at openai.com/form/sign-in-with-chatgpt-interest. — [developers.openai.com/siwc/request-client-id](https://developers.openai.com/siwc/request-client-id)
- Search-engine summary of The New Stack (page itself returned 403 to me, so unverified): OpenAI named 16 launch partners for ChatGPT plan usage; usage draws from "ChatGPT Work and Codex usage"; users can cap each app's weekly usage; included usage stops at the limit instead of falling back to the third party's billing; the article is dated 2026-09-29. — [thenewstack.io/sign-in-with-chatgpt](https://thenewstack.io/sign-in-with-chatgpt/)

**Statements by OpenAI staff and programs (not contract terms)**
- The Register, 2026-02-20: "OpenAI's Thibault Sottiaux pointedly endorsed the use of Codex subscriptions in third-party harnesses." This is a secondary report; I did not find the original post text. — [theregister.com](https://theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access)
- Manifest blog (vendor, opinion, 2026-07-01) reports that Sottiaux said "a few weeks" earlier that ChatGPT accounts can be used in third-party harnesses, and that about 5% of Codex production traffic is on the Pi harness and another 5% on OpenCode. It links the post at x.com/thsottiaux/status/2058071172361998482 (not fetched). It also quotes OpenAI's Codex for Open Source page: "Developers should code in the tools they prefer, whether that's Codex, OpenCode, Cline, pi, OpenClaw, or something else." The blog's own reading is that OpenAI's terms neither permit nor prohibit subscription use in non-OpenAI tools, that this is tolerance and not a commitment, and that the terms reserve a right to terminate access for risk or harm. That reading is the blog's opinion. — [manifest.build](https://manifest.build/blog/chatgpt-plus-tokens-third-party-harnesses/)
- Zed's blog, 2026-05-15, thanks OpenAI for continuing "to support subscription-based access for third-party tools" (the digest's words; not an approval statement). — [zed.dev/blog/chatgpt-subscription-in-zed](https://zed.dev/blog/chatgpt-subscription-in-zed)

**Cline and OpenCode (third-party reporting)**
- Cline's docs: choose the "OpenAI Codex" provider and "Click Sign in with OpenAI and complete browser OAuth"; "Available models depend on your OpenAI plan." The page makes no statement about what OpenAI permits and has no dates. — [docs.cline.bot/provider-config/openai-codex.md](https://docs.cline.bot/provider-config/openai-codex.md)
- A Cline blog post "introducing openai codex oauth" is reported (search summary, not fetched) as dated 2026-01-22. — [cline.bot/blog/introducing-openai-codex-oauth](https://cline.bot/blog/introducing-openai-codex-oauth)
- OpenCode added Codex authentication in v1.1.11 in January 2026 (search-engine summary of secondary sources, not verified against OpenCode's changelog). — [blog.devgenius.io](https://blog.devgenius.io/jump-ship-in-minutes-codex-oauth-now-works-in-opencode-d2708c32f571)
- An earlier community route existed: unofficial plugins that reuse the Codex CLI's OAuth flow inside OpenCode (e.g. github.com/numman-ali/opencode-openai-codex-auth). I did not verify how they authenticate. — [github.com/numman-ali/opencode-openai-codex-auth](https://github.com/numman-ali/opencode-openai-codex-auth)
- A generated explainer from October 2026 says that before the program, OpenAI provided "no public API for third-party clients to use subscription logins". The page says it is 100% AI generated; weight it lightly. — [yage.ai](https://yage.ai/share/chatgpt-subscription-oauth-en-20261013.md)

### Inferences
- Two tiers of permission now exist. (a) Running OpenAI's own binary, logged in by the user: documented product behaviour, no partner approval. (b) Using the plan through your own OAuth client: needs registration; open-source or local apps may self-serve via the docs, commercial or remote apps need approval from OpenAI.
- Rig is described as a desktop editor. If it is open source it may qualify for the open-source route. If it is closed or commercial it would need the interest form. I could not find the open-source eligibility criteria (license, public repo), because the request-client-id and registration sub-pages did not give them.
- Staff endorsements (Sottiaux, Altman) are not contractual. The documented program is the firmer footing.

### Gaps
- I did not read OpenAI's Terms of Use or Service Terms text directly, so I cannot quote what they say about automated or third-party access.
- I did not read the original Sottiaux or Altman posts, or any dated OpenAI announcement for the plan-usage program. The date 2026-09-29 comes only from a search summary of The New Stack.
- Open-source eligibility criteria and the content of "Registration and sign-in" and "Token reference" pages were not obtained.
- Whether Enterprise and Edu seats can use plan usage in third-party apps: the help article digest names Go, Plus, Pro and Business only. Unverified for Enterprise/Edu.
- The existence of any later restriction (Nov to Dec 2026) was not found. The visible part of the changelog (Nov 20 to Dec 2) has no plan-usage entries, but I could read only about the first half of it.

---

## 2. The Codex App Server (`codex app-server`)

### Takeaway
The App Server is OpenAI's declared first-class integration surface: a bidirectional JSON-RPC protocol (thread, turn, item) with server-initiated approval requests, built-in login flows, and a rate-limit read. stdio is the default and the supported transport. WebSocket is "experimental and unsupported". The host must implement item rendering, approval responses and an auth UX; editor context goes in through `turn/start` input items. A host can also supply its own ChatGPT tokens, an experimental mode that matches the plan-usage program.

### Cited Findings
**Role and stability**
- OpenAI engineering post, 2026-02-04 (Celia Chen): the App Server is "a client-friendly, bidirectional JSON-RPC" API and "a long-lived process that hosts the Codex core threads". It began as an unofficial way to reuse the harness in the VS Code extension and "was not initially designed as a stable API". It is now "the first-class integration method we maintain moving forward". The JSON-RPC surface "is designed to be backward compatible". — [openai.com/index/unlocking-the-codex-harness](https://openai.com/index/unlocking-the-codex-harness/)
- Same post: clients exist in Go, Python, TypeScript, Swift and Kotlin; named clients are the Codex desktop app, TUI/CLI, Codex Web, the VS Code extension, JetBrains IDEs and Xcode. Clients can pin a tested binary (VS Code, desktop app) or point to a newer server binary (Xcode). — same URL
- Docs: "Codex app-server is the interface Codex uses to power rich clients (for example, the Codex VS Code extension)." "Some app-server methods and fields are intentionally gated behind `experimentalApi` capability"; clients opt in during `initialize`. — [learn.chatgpt.com/docs/app-server](https://learn.chatgpt.com/docs/app-server)
- Docs say to use the Codex SDK instead for automation or CI, and that `clientInfo.name` identifies your client "for the OpenAI Compliance Logs Platform". — same URL
- A third-party blog says the docs call the App Server experimental and "isn't supported for production workloads" (source: developersdigest.tech, I could not match that phrase in the OpenAI pages I read; it may refer to the WebSocket transport). Unverified. — [developersdigest.tech](https://www.developersdigest.tech/blog/codex-mcp-server-removed)

**Transports**
- stdio (default): newline-delimited JSON. The engineering post calls it "JSON-RPC lite" (no `"jsonrpc":"2.0"` field). — docs and post above
- WebSocket (`--listen ws://IP:PORT`), one JSON-RPC message per text frame: "WebSocket transport is experimental and unsupported." "Non-loopback WebSocket listeners currently allow unauthenticated connections by default during rollout." Auth options are a capability token or signed bearer token in the handshake. — [learn.chatgpt.com/docs/app-server](https://learn.chatgpt.com/docs/app-server)
- Unix socket (`--listen unix://` or `unix://PATH`): WebSocket over the HTTP Upgrade handshake. `off` exposes no local transport. — same URL
- When the queue is full the server rejects new requests with JSON-RPC error `-32001`; retry with backoff and jitter. — same URL
- `codex --remote` lets the TUI connect to a remote app server, and Codex CLI 0.171.0 (2026-11-20) added `codex exec --remote <ADDR>` to run or resume noninteractive sessions on an existing app server. — [docs](https://learn.chatgpt.com/docs/app-server), [changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

**Schemas**
- `codex app-server generate-ts --out ./schemas` and `codex app-server generate-json-schema --out ./schemas`. "Each output is specific to the Codex version you ran, so the generated artifacts match that version exactly". — [docs](https://learn.chatgpt.com/docs/app-server)

**Protocol shape**
- Thread: "A conversation between a user and the Codex agent." Turn: "A single user request and the agent work that follows." Item: "A unit of input or output" (message, command run, file change, tool call). Lifecycle: initialize once per connection, `initialize` then `initialized`, start or resume a thread, `turn/start`, read streamed notifications, wait for `turn/completed`. Items emit `item/started`, optional `item/*/delta`, `item/completed`. — docs and post above
- Thread methods named in the docs: `thread/start`, `thread/resume` ("To continue a stored session, call `thread/resume` with the `thread.id` you recorded earlier."), `thread/list` (for a history UI), `thread/fork`, `thread/read`, `thread/items/list`. `thread/rollback` "has been removed and returns an unknown-method error." — [docs](https://learn.chatgpt.com/docs/app-server.md)
- `turn/start` can override model, effort, `cwd`, sandbox policy, summary and `approvalPolicy` per turn. Input item types: `text`, `image` (url), `localImage` (path); examples also use `skill` and `mention` items. — same URL

**Approvals and diffs (what the host must handle)**
- `item/commandExecution/requestApproval`: fields include `itemId`, `threadId`, `turnId`, optional `reason`, `command`, `cwd`. Decisions: `accept`, `acceptForSession`, `decline`, `cancel`, or an `acceptWithExecpolicyAmendment` object. — [docs](https://learn.chatgpt.com/docs/app-server.md)
- `item/fileChange/requestApproval`: optional `reason` and `grantRoot`; decisions `accept`, `acceptForSession`, `decline`, `cancel`. — same URL
- `item/permissions/requestApproval`: asks the client to grant "a subset of network or filesystem permissions". `tool/requestUserInput` (experimental) asks the user short questions for a tool call. — [docs](https://learn.chatgpt.com/docs/app-server)
- `fileChange` item: `id`, `changes` (each with `path`, `kind`, `diff`), `status` of `completed`, `failed` or `declined`. `turn/diff/updated`: `threadId`, `turnId`, `diff`, "the latest aggregated unified diff across every file change in the turn." — [docs](https://learn.chatgpt.com/docs/app-server.md)
- Server requests pause the turn until the client replies. — post above

**Login and account**
- `account/login/start` types: `apiKey`, `chatgpt`, `chatgptDeviceCode`; experimental: `chatgptAuthTokens` (also `amazonBedrock`, `amazonBedrockAccessKeys`). Browser flow: "Start with `type: "chatgpt"`", result gives `loginId` and `authUrl` (the host opens it). Device flow: result gives `loginId`, `verificationUrl`, `userCode`; "Show `verificationUrl` and `userCode` to the user; the frontend owns the UX." Wait for `account/login/completed` and `account/updated`. — [docs](https://learn.chatgpt.com/docs/app-server.md)
- `chatgptAuthTokens` is "intended for host apps that already own the user's ChatGPT auth lifecycle." It needs `capabilities.experimentalApi = true`. The host supplies `accessToken`, `chatgptAccountId`, optional `chatgptPlanType`. The server may send the request `account/chatgptAuthTokens/refresh` after a 401; the host replies with fresh tokens ("Requests time out after about 10 seconds."). — same URL
- `account/read` returns account and plan details and can refresh tokens. `account/updated` fires when auth mode changes, with `authMode` and `planType`. — same URL
- Device-code login is labeled beta and needs enabling in ChatGPT security settings or workspace permissions. — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)

**Rate-limit state**
- `account/rateLimits/read` returns `rateLimits` (legacy single bucket with `limitId`, `limitName`, `primary`, `secondary`, `rateLimitReachedType`) and `rateLimitsByLimitId` (multi-bucket, keyed by metered `limit_id`, e.g. `codex`). Each window has `usedPercent`, `windowDurationMins`, `resetsAt` (Unix seconds). `rateLimitResetCredits` has `availableCount` and a `credits` array. `account/rateLimits/updated` is pushed "whenever a user's ChatGPT rate limits change." — [docs](https://learn.chatgpt.com/docs/app-server.md)

**Host-supplied context**
- There is no editor-context channel in the protocol beyond `turn/start` input items (`text`, `image`, `localImage`, `skill`, `mention`), per-turn `cwd`, and MCP servers the host configures. The docs I read describe no "open files / selection" request. Hosts supply context by writing it into the input items (inference, see Inferences). — [docs](https://learn.chatgpt.com/docs/app-server.md)
- App-server also exposes `initialize` capabilities such as `requestAttestation`, which opts into a server-initiated `attestation/generate` request. Not explained further. — [docs](https://learn.chatgpt.com/docs/app-server)

**Clients built on it**
- Per OpenAI: VS Code extension, desktop app, TUI (planned refactor), Codex Web, JetBrains, Xcode ([post](https://openai.com/index/unlocking-the-codex-harness/)). OpenHands has a docs page for LLM subscriptions (search hit, not read). OpenClaw has a "codex harness" plugin page (search hit, not read). — [docs.openclaw.ai/plugins/codex-harness.md](https://docs.openclaw.ai/plugins/codex-harness.md), [docs.openhands.dev](https://docs.openhands.dev/sdk/guides/llm-subscriptions.md)

### Inferences
- To show diffs and approvals in Rig's own UI, the host must: spawn `codex app-server` over stdio; send `initialize`/`initialized`; handle `item/*` and `turn/diff/updated` notifications; answer the three `requestApproval` server requests; render `fileChange.changes[].diff` (unified diffs) in its diff view; and own the login UX (`authUrl` or device code).
- The host cannot ask Codex to open a buffer or return an editor selection through the protocol I read. To give Codex the open file and selection, Rig would put them in the prompt text or a `mention` item, or expose them as an MCP server that the app-server loads.
- Because schemas are version-specific, Rig should pin a Codex binary or regenerate bindings per version.

### Gaps
- The WebSocket and Unix-socket auth details, the full experimental method list, and the `mention` item field shape were not read in full.
- The exact statement on production readiness (the third-party "not supported for production workloads") is unconfirmed against OpenAI pages.
- I did not read the openai/codex GitHub README for the app server (a fetch of it returned only an excerpt), so the repository's own protocol docs were not compared with the website docs.

---

## 3. Codex SDK (TypeScript, Python) and `codex exec`

### Takeaway
Both SDKs drive a local Codex process. The TypeScript SDK is for server-side Node use; the Python SDK controls the local app server over JSON-RPC and is "available as a stable release". The SDK pages say nothing about billing, and OpenAI's pricing page says usage under ChatGPT sign-in counts against the plan, while API-key use bills at API rates. I found no evidence that the SDK or `exec` draws on a separate subscription allowance.

### Cited Findings
- TypeScript: "The TypeScript library lets your application start, continue, and resume local Codex threads." "Use the library server-side; it requires Node.js 18 or later." Install `npm install @openai/codex-sdk`. `run()` continues a thread; a past thread can be resumed by thread ID; `threadSource` tags threads. — [learn.chatgpt.com/docs/codex-sdk.md](https://learn.chatgpt.com/docs/codex-sdk.md)
- Python: "The Python SDK controls the local Codex app-server over JSON-RPC. It requires Python 3.10 or later." `pip install openai-codex`; "Published SDK builds include a pinned Codex CLI runtime dependency." Clients `Codex` and `AsyncCodex` with `thread_start`, `thread_resume`, `thread_fork`. "The Python SDK is available as a stable release." — same URL
- The SDK page says nothing about its authentication or billing; it says custom clients on the app server handle authentication. — same URL
- PyPI search snippet (not opened): `openai-codex` shows `codex.login_chatgpt()` returning an auth URL, a device-code variant and an API-key login. — [pypi.org/project/openai-codex](https://pypi.org/project/openai-codex/)
- Auth page: "Use API key authentication for programmatic Codex CLI workflows, such as CI/CD jobs." "API keys are still the recommended default for automation." A CI guide covers carrying a refreshed `auth.json` between jobs. Enterprise/admin option: Codex access tokens for "trusted, non-interactive Codex local workflows" (`codex login --with-access-token`, `CODEX_ACCESS_TOKEN`). — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)
- Billing: "API-key sessions use separate API pricing, not your ChatGPT allowance." "Local messages and cloud chats share your plan's usage allowance." "Cloud tasks may use more of your allowance than local messages." The page gives no separate CLI vs IDE limits. — [learn.chatgpt.com/docs/pricing](https://learn.chatgpt.com/docs/pricing)
- The engineering post lists `codex exec` as the non-interactive route and the TypeScript SDK as having "fewer languages, smaller surface" than the app server. — [post](https://openai.com/index/unlocking-the-codex-harness/)
- `codex exec --remote <ADDR>` (0.171.0, 2026-11-20) starts or resumes noninteractive sessions on an existing app server. — [changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

### Inferences
- With ChatGPT login present in `CODEX_HOME`, the SDKs and `exec` use the same cached login and the same plan allowance as the CLI. This follows from them spawning the Codex runtime, but no page states it for the SDK or exec.
- OpenAI steers automation to API keys. Subscription-authenticated scripted use is allowed technically (the auth page documents copying `auth.json`) but is not the recommended default.

### Gaps
- The `codex exec` docs page returned 404 at the URL I tried, so its `--json` event schema, `resume` subcommand and exact auth text were not read.
- No source states whether the SDK's use is metered differently from interactive use.
- Whether OpenAI limits scripted ChatGPT-login usage (for example, an automation policy) was not found.

---

## 4. Codex as an MCP server, and Codex over ACP

### Takeaway
`codex mcp-server` no longer exists: it was deprecated 2026-08-24 and removed in Codex CLI 0.154.0 (September 2026), per one third-party report that quotes the changelog. For editor integration, OpenAI points to the app server. Codex over the Agent Client Protocol works through the `codex-acp` adapter, which uses the Codex login (ChatGPT or API key) and is how Zed and other ACP clients run Codex.

### Cited Findings
**MCP server**
- Developers Digest: `codex mcp-server` and the `codex-mcp-server` binary were deprecated on 2026-08-24 and removed in 0.154.0 (PR #42993 merged 2026-09-05, published 2026-09-09); the changelog says they "have been removed after their deprecation on August 24, 2026." There is no official replacement for exposing Codex as MCP tools. — [developersdigest.tech](https://www.developersdigest.tech/blog/codex-mcp-server-removed)
- I could not find the removal entry in the part of OpenAI's changelog I could read (Nov 20 to Dec 2 only), but a search result from the changelog confirms that "The deprecated codex mcp-server entry point is no longer available." (German-locale snippet.) — [learn.chatgpt.com/de-DE/docs/changelog](https://learn.chatgpt.com/de-DE/docs/changelog)
- Client-side MCP still works: `codex mcp add|list|get|remove|login|logout` and `[mcp_servers.<name>]` in `~/.codex/config.toml`. The CLI and IDE extension share MCP config. — developersdigest page and [developers.openai.com/codex/mcp](https://developers.openai.com/codex/mcp)
- In 0.172.0 and 0.173.0 "Codex shares MCP connections by default" and optional stdio MCP servers start on first use. — [changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)
- The engineering post earlier (2026-02-04) described the MCP route as having "limited session semantics". — [post](https://openai.com/index/unlocking-the-codex-harness/)

**ACP**
- Zed docs: Codex runs "as an ACP-integrated External Agent" installed from the ACP Registry. "Codex owns its own authentication and billing." Codex "may support ChatGPT login, Codex API keys, OpenAI API keys, or Codex-native configuration". An OpenAI key set up for Zed's own agent "does not automatically configure Codex." "Zed does not charge for External Agents." Zed-configured MCP servers "may be forwarded to External Agents over ACP." — [zed.dev/docs/ai/external-agents](https://zed.dev/docs/ai/external-agents)
- Zed blog, 2026-05-15: sign in with a ChatGPT account for Zed's built-in agent ("the same usage they get in Codex"), and the `codex-acp` adapter brings Codex into Zed, JetBrains or other ACP clients. — [zed.dev/blog/chatgpt-subscription-in-zed](https://zed.dev/blog/chatgpt-subscription-in-zed)
- Adapter (search snippets, repository not opened): `zed-industries/codex-acp`, run over stdio and built on codex-rs; the AUR package lists `agentclientprotocol/codex-acp` upstream; npm names `@agentclientprotocol/codex-acp` and older `@zed-industries/codex-acp`. A DeepWiki page says its `authenticate` step uses codex-login for ChatGPT subscription login and validates API keys; a fork lists ChatGPT subscription (which "doesn't work in remote projects"), `CODEX_API_KEY` and `OPENAI_API_KEY`. Unverified against the upstream README. — [github.com/zed-industries/codex-acp](https://deepwiki.com/zed-industries/codex-acp), [fork](https://github.com/sagemathinc/codex-acp)
- Zed's launch post says prompts and code sent through codex-acp to OpenAI do not touch Zed's servers. — [zed.dev/blog/codex-is-live-in-zed](https://zed.dev/blog/codex-is-live-in-zed)

### Inferences
- ACP is a client-side protocol, so Rig would need to implement an ACP client to use `codex-acp`. ACP gives streamed messages, tool calls, permission requests and diffs in a generic form, but fewer Codex-specific features than the app server (for example no thread fork or rate-limit read, unless the adapter adds them). I did not verify the feature mapping.
- Using `codex-acp` rests on the user's Codex login, so it is covered by the same terms as the first-party binary.

### Gaps
- OpenAI's own changelog entries for the August deprecation and September removal were not read directly.
- The current `codex-acp` README (features, auth methods, limits, whether it is now maintained under the agentclientprotocol organisation) was not read.
- Whether Codex has native ACP support (no adapter) in late 2026 was not found.

---

## 5. The Codex IDE extension protocol

### Takeaway
The VS Code extension is an app-server client. OpenAI publishes no separate "IDE protocol" for third-party editors. The extension's context features (open files, selection, diffs) are UI features of the extension, which sit on the app server; a third-party editor can offer the same by building its own client on the same app-server protocol.

### Cited Findings
- The IDE page says the composer can reference "open files, selected code, and recent chats directly from the composer", that you can "Read the summary, inspect a focused diff, and follow up in the same chat", and that "VS Code and compatible editors use the Codex extension; Xcode and JetBrains IDEs provide their own integrations." Named editors: VS Code, Cursor, Windsurf, VS Code Insiders, Xcode, JetBrains. The page does not mention an API for third-party editors. — [learn.chatgpt.com/docs/ide.md](https://learn.chatgpt.com/docs/ide.md)
- App-server docs: it "is the interface Codex uses to power rich clients (for example, the Codex VS Code extension)". — [docs](https://learn.chatgpt.com/docs/app-server)
- The extension and the CLI share one cached login; "Logging out of either one means you must sign in again the next time you start either one." — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)
- IDE extension: "Profiles are not currently supported in the Codex IDE extension." (search snippet of the MCP docs). — [developers.openai.com/codex/mcp](https://developers.openai.com/codex/mcp)

### Inferences
- A third-party editor can offer equivalent context only by building it itself: collect the open file and selection, then pass them as `turn/start` input items or prompt text. No OpenAI-defined schema for "editor context" was found.

### Gaps
- The extension's exact message flow (how selection reaches the app server) is not documented in the pages I read. The openai/codex source or VS Code extension code would show it; I did not read it.
- No statement on whether a third-party editor may share the extension's login store, other than the shared `CODEX_HOME` login described in the auth doc.

---

## 6. Interactive Codex CLI in the editor's terminal panel

### Takeaway
Running `codex` in a pty is the least integrated and least risky path. The user logs in with the real CLI. Around it the editor can use hooks (a rich event set), editor-supplied MCP servers, session files on disk, and `codex resume`. It cannot get structured approvals or diffs except through hooks and files.

### Cited Findings
- Hooks, events (all with JSON on stdin; common fields `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `model`): `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreCompact`, `PostCompact`, `UserPromptSubmit`, `SubagentStop`, `Stop`, `PreModelRequest`, `PostModelRequest`, `Interrupt`, `SessionStart`, `SubagentStart`, `SessionEnd`. — [learn.chatgpt.com/docs/hooks.md](https://learn.chatgpt.com/docs/hooks.md)
- Hook control: `PreToolUse` can deny a call, add context, or rewrite input with `updatedInput`; `PermissionRequest` can "Allow or deny an approval request. If no matching hook decides, the normal prompt appears."; `UserPromptSubmit` can block or add context; `Stop` can keep Codex going; `PostToolUse` carries `tool_response`; `PostModelRequest` carries `token_usage`. — same URL
- Hook configuration: `/etc/codex/hooks.json`, `$CODEX_HOME/hooks.json`, trusted-project `.codex/hooks.json`, inline `[hooks]` in `config.toml`, plugins, or `requirements.toml`. "Hooks are enabled by default." "Non-managed hooks must be reviewed and trusted with `/hooks` before they run." The page does not state stability. — same URL
- 0.173.0 (2026-12-02): a failed synchronous `PreToolUse` check now stops the tool from running. — [changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)
- `notify` (legacy): third-party docs.rs text describes two events (`agent-turn-complete`, `approval-requested`) and JSON passed as the last CLI argument, not stdin. Unverified, and the hooks page does not mention `notify`. Config docs warn that `notify` and `model_provider` in a project-scoped config trigger a warning and belong in user-level config (search snippet of config-advanced). — [docs.rs mi6-core](https://docs.rs/mi6-core/0.2.2/src/mi6_core/framework/codex.rs.html), [developers.openai.com/codex/config-advanced](https://developers.openai.com/codex/config-advanced)
- MCP: servers are added with `codex mcp add` or `config.toml`, user-level or project `.codex/config.toml` in trusted projects. — [developers.openai.com/codex/mcp](https://developers.openai.com/codex/mcp)
- Rollout files: the app-server docs mention "the rollout file's modified time" (thread `updatedAt`), which shows that stored sessions are rollout files. The path `~/.codex/sessions` and the file format were not confirmed in a source I read. — [docs](https://learn.chatgpt.com/docs/app-server.md)
- `CODEX_HOME` defaults to `~/.codex`. — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)
- `codex resume`: not confirmed in the pages I read (app-server `thread/resume` is, SDKs resume by thread ID).

### Inferences
- With hooks plus an editor-run MCP server, Rig could show tool calls, react to approval requests (via `PermissionRequest`), and read the transcript path. That is a lot of observation but weaker than app-server because Rig cannot render the diff from the hook payload without reading the file.
- This path leaves Codex's own TUI, auth and billing untouched, so it has the least terms risk.

### Gaps
- `~/.codex/sessions` layout, `codex resume` flags and the current `notify` documentation were not verified.
- Whether hook payloads include the edit diff for `apply_patch` (via `tool_input`) was not read.

---

## 7. Credentials: storage, and whether a host may reuse the token

### Takeaway
OpenAI documents `~/.codex/auth.json` (or the OS keyring) and says to treat it like a password. OpenAI does not say a third-party app may read that file and call the backend itself. The sanctioned way to use the plan from your own code is the registered OAuth client of the plan-usage program (your own tokens, the public Responses API, `https://api.openai.com/v1`). I did not find OpenAI wording on the reuse of Codex CLI's own OAuth client or token, and the 2026 community plugins that do this are not endorsed in any page I read.

### Cited Findings
- Storage setting `cli_auth_credentials_store`: `file | keyring | auto | ephemeral`. "`file` stores credentials in `auth.json` under `CODEX_HOME`" (default `~/.codex`); `keyring` uses the OS store; `auto` prefers the OS store; `ephemeral` keeps credentials in memory only. "Codex caches login details locally in a plaintext file at `~/.codex/auth.json`". Treat it "like a password: it contains access tokens." The page states no default. — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)
- "For ChatGPT sessions, Codex 'refreshes tokens automatically during use before they expire.'" Copying `auth.json` to another machine reuses the login (the documented headless fallback). "Don't commit it, paste it into tickets, or share it in chat." — same URL
- The plan-usage program, local/open-source flow: after the OAuth exchange the host reads `access_token` and starts the app server with it in an environment variable and these overrides: `model_provider="openai_chatgpt_plan"`, `base_url="https://api.openai.com/v1"`, `env_key="ACCESS_TOKEN"`, `wire_api="responses"`, `requires_openai_auth=false`, `supports_websockets=false`. "Codex sends the token as `Authorization: Bearer <access_token>` to `/v1/responses`. No separate Codex sign-in is required." Renewal: obtain a new token, restart app-server with the new `ACCESS_TOKEN`, then `thread/resume`. The page "recommends that your app read its own token file". — [developers.openai.com/siwc/token-sharing-open-source/codex-app-server](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server)
- Registration details: the OAuth client is bound to the user and workspace chosen at registration. The host must choose and persist an opaque `ext_agent_host_id` (formats `urn:ietf:params:oauth:jwk-thumbprint:…`, `urn:uuid:…`, `did:key:…`); "A host ID is not an authentication credential." `clientInfo.name` should match the `agent_name_hint` sent at registration. — [developers.openai.com/siwc/token-sharing-open-source](https://developers.openai.com/siwc/token-sharing-open-source) and the codex-app-server page above
- Preview limitations of this route: the Responses requests must set `store: false` and `stream: true`; many Responses parameters and hosted tools (image generation, file search, Code Interpreter, native computer use, hosted MCP/connectors, `tool_search`) are unsupported; "Your app is responsible for refreshing the OAuth token"; local thread history and `thread/resume` work. — [developers.openai.com/siwc/token-sharing-open-source/preview-limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
- App-server alternative: a host that owns ChatGPT tokens can hand them to the app server with `chatgptAuthTokens` (experimental), as in the Findings of section 2. — [docs](https://learn.chatgpt.com/docs/app-server.md)
- Custom providers: `requires_openai_auth = true` makes Codex use its OpenAI authentication against a custom provider, "useful for LLM proxy servers." — [learn.chatgpt.com/docs/auth](https://learn.chatgpt.com/docs/auth)
- The Cline and OpenCode integrations use their own browser OAuth sign-in ("Sign in with OpenAI") and call the model backend themselves. Whether they use a registered client from the program or the Codex CLI's client ID was not established. — [Cline docs](https://docs.cline.bot/provider-config/openai-codex.md)
- The Manifest blog says that the terms reserve the right to terminate access for risk or harm to OpenAI (blog's reading; terms not read by me). — [manifest.build](https://manifest.build/blog/chatgpt-plus-tokens-third-party-harnesses/)

### Inferences
- Reading `~/.codex/auth.json` and calling the backend directly from Rig is undocumented. No OpenAI page I read allows it and the auth page only describes the file's use by Codex itself and by the user's copying. Treat it as unsanctioned until OpenAI says otherwise.
- The two sanctioned patterns are: (1) let the real `codex` binary own the login, and Rig only drives it; (2) register a client in the plan-usage program and pass Rig's own token to the app server.

### Gaps
- No OpenAI statement was found on whether a host may use the Codex CLI's own OAuth client ID.
- The "Registration and sign-in" and "Token reference" pages (endpoints, scopes, client lifetimes) were not read.
- The default credential store on each OS was not stated on the page.

---

## 8. Subscription limits in late 2026

### Takeaway
The plan allowance is shared across local and cloud use (cloud tasks cost more), and ChatGPT-plan use from third-party apps draws on the same allowance, with optional per-app weekly caps. API-key use is billed separately at API rates. Plus has a five-hour window and weekly limits may apply; Pro has no five-hour limit but weekly limits may apply.

### Cited Findings
- "These estimates are not fixed message limits." Plus ($20/month): local messages per 5 hours, by model, include GPT-6.2 Astra 6-50, GPT-6.2 Sol 17-180, GPT-6.1 Terra 35-285, GPT-6 Luna 350-3,000. "Weekly limits may also apply." Credits can extend usage. — [learn.chatgpt.com/docs/pricing](https://learn.chatgpt.com/docs/pricing)
- Pro ($100, $200 or $500/month): "Pro plans currently have no five-hour limit." Weekly limits may still apply. — same URL
- Business ($20/user/month billed annually, $25 monthly): Standard Business uses the same five-hour estimates as Plus; credits extend usage. — same URL
- "Enterprise/Edu users with flexible pricing have no fixed rate limits." "Enterprise and Edu plans without flexible pricing have the same per-seat usage limits as Plus for most features." — same URL
- Free and Go: no five-hour or weekly figures published; the page lists only "GPT-6 Luna at Standard speed in the desktop app, subject to rollout." — same URL
- "Local messages and cloud chats share your plan's usage allowance." "Cloud tasks may use more of your allowance than local messages." Only reviews run through GitHub count as Code Review usage; local reviews count toward general limits. No separate CLI vs IDE limit. — same URL
- "API-key sessions use separate API pricing, not your ChatGPT allowance." — same URL
- Ultrafast overages on GPT-6.2 Astra/Sol cost 3x the standard rate through 2027-02-28 and 6x from 2027-03-01 (purchased credits or eligible Enterprise pay-as-you-go). — same URL
- Third-party plan usage counts toward the "ChatGPT Work and Codex" allowance (see section 1). "Connecting an app does not add a new allowance." — [help article](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites), [partners page](https://learn.chatgpt.com/docs/sign-in-with-chatgpt)
- Rate limits are readable in the app server and in the CLI statusline: 0.171.0 (2026-11-20) "Expose Codex rate limits in statusline state"; 0.172.0 (2026-11-24) identifies which API spend limit was reached. — [changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

### Inferences
- No source I read says that the app server, SDK, `exec` or CLI draws on separate subscription pools; the documented split is only ChatGPT sign-in (plan allowance) versus API key (API billing), plus cloud tasks drawing more per task.
- A Rig user on Plus will hit a five-hour window quickly under agent loops; Rig should surface `account/rateLimits/read` data. Credits are the overflow route and are opt-in.

### Gaps
- Weekly limit figures per plan are not published in the digest I read.
- Whether "Codex" and "ChatGPT Work" are one pool or two inside the "ChatGPT Work and Codex" allowance was not clarified.
- The pricing page's plan names, prices and model names were seen through a digest only and may not be exact.

---

## 9. Ranking of paths, safest to riskiest for subscription compatibility

### Takeaway
Ranking, safest first: (1) real `codex` CLI in a pty; (2) `codex app-server` over stdio using the user's own `codex login`; (3) Codex SDKs and `codex exec`, which use the same login but are steered to API keys for automation; (4) `codex-acp` adapter, same login but with weaker features and an adapter outside OpenAI's own docs; (5) own OAuth client registered in OpenAI's plan-usage program, driving the app server or the Responses API; (6) host-supplied `chatgptAuthTokens` or direct use of the cached login; (7) reading `auth.json` or reusing the Codex CLI's OAuth client to call the backend directly.

### Cited Findings
Each ranking step rests on the cited findings in sections 1 to 8. The decisive ones:
- OpenAI's docs: "Sign in with ChatGPT for subscription access" in the CLI, IDE and desktop app ([auth](https://learn.chatgpt.com/docs/auth)); the app server is "the first-class integration method we maintain moving forward" ([post](https://openai.com/index/unlocking-the-codex-harness/)).
- OpenAI program: ChatGPT plan usage is open to open-source partners and selected commercial partners ([quickstart](https://developers.openai.com/siwc/quickstart.md)).
- OpenAI steers automation to API keys ([auth](https://learn.chatgpt.com/docs/auth)).
- `chatgptAuthTokens` is experimental ([docs](https://learn.chatgpt.com/docs/app-server.md)).
- Staff endorsement of third-party harnesses is reported, not contractual ([The Register](https://theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access), [Manifest](https://manifest.build/blog/chatgpt-plus-tokens-third-party-harnesses/)).

### Inferences
Reasons and what each path gives Rig:

| Rank | Path | Terms position | Control |
|---|---|---|---|
| 1 | `codex` CLI in the terminal panel | OpenAI's own product, user logs in; no approval needed | Hooks, editor MCP server, files; no structured diff or approval UI |
| 2 | `codex app-server` over stdio, user's own `codex login` (host starts `account/login/start` `chatgpt` or device code, or user logged in beforehand) | Same binary and same login; documented as the integration surface; no approval step documented | Full: streamed items, tool calls, approvals, diffs, `thread/resume`, rate limits. Experimental fields gated |
| 3 | Codex SDK (TS, Python) and `codex exec` | Same login; OpenAI says API keys are "the recommended default for automation" | Streams and resume, but a smaller surface than app-server |
| 4 | `codex-acp` (ACP) | Same login, the adapter is a Zed-maintained or ACP-organisation project; Zed lists Codex as an external agent | Generic ACP features only (unverified mapping) |
| 5 | Own registered OAuth client, plan-usage program, app server with `model_provider="openai_chatgpt_plan"` | Explicit program; open-source and local apps self-serve, commercial and remote apps need interest-form approval; "limited trial", "preview" | App server's full surface but Rig must refresh tokens, and the Responses route lacks hosted tools |
| 6 | `chatgptAuthTokens` (host supplies tokens to app server) | Experimental; "host apps that already own the user's ChatGPT auth lifecycle" | Same, with token refresh requests to Rig |
| 7 | Read `~/.codex/auth.json` or reuse Codex CLI's client ID and call the backend directly | No OpenAI text allows it; the auth page treats the file as a password; reported community plugins do this | Total, but unsupported; risk of revocation or breakage |

- Step 5 is placed after 1-4 because it is approval-gated for commercial apps and in preview, not because it is forbidden; if Rig qualifies for the open-source route it becomes the cleanest way for Rig to own the sign-in UX in the app. If Rig wants the in-app sign-in without a registered client, step 2 (host starts `chatgpt` login) already gives it with OpenAI's own binary.
- Recommended shape for Rig, from these findings: path 2 as the main integration, path 1 as a fallback in the terminal panel, and path 5 as a later option if the project qualifies.

### Gaps
- OpenAI's Terms of Use text and any private partner terms were not read, so the ranking is based on documentation and public statements, not on legal text.
- The ranking of step 4 versus 3 depends on the unverified adapter README.
- Any change after about 2026-12-02 (the latest changelog entry read) is not covered.
