# Modalities beyond typed text for directing and hearing back from AI agents (as of 2026-12-03)

Method note. About 30 tool calls: web searches plus fetches of primary pages. "Primary" below means I fetched the vendor or paper page itself. "Search-summary" means the claim comes from a search result summary and I did not open the page; treat it as unverified until checked. Dates are publication dates where I found them. Products move fast: every vendor feature here "may have changed since" the date given.

## 1. Input by pointing and marking (element pickers, annotation, review comments)

### Takeaway
Pointing at a running UI element or a diff line and attaching a comment is now a shipping feature in several tools (Cursor Design Mode, PR review comments to Copilot's agent). The vendor claim is that this carries more context than prose; I found no independent, measured study that compares deictic input ("this", "here") against described input for coding agents. Closest measured evidence is from adjacent fields (VR coreference, direct manipulation of LLM text, visualization authoring).

### Cited Findings
Vendor claims and documentation:
- Cursor blog, 2026-06-05 (Nilsson, Huang, Lu): Design Mode in the Cursor browser and Agents Window lets users click an element, select several elements and describe a joint change, draw over a frozen frame of the page (circle, box, mark regions, including on animated pages), or describe the change by voice. On selection Cursor attaches identity data (XPath, component, attributes, computed styles, props) plus a screenshot. Vendor claims: visual instructions "carry more context than a text prompt alone", shorter loop from spotting a UI issue to fixing it, hot reload as edits finish, several edits can be queued while agents work. The post gives no benchmarks or adoption numbers. — [Cursor blog: design mode](https://cursor.com/blog/design-mode)
- Design Mode documentation (details): click element opens a note; Shift adds elements to the same note; arrow keys move the highlight to parent or child; drag to box an area; markup tools Draw, Ellipse, Rectangle, Arrow; double-click to edit text in place (text edits wait for Send); CSS inspector for one element; Dictate button once a note has content; the agent receives tag, id, classes, attributes, selector path, first 200 characters of text, size and position, six computed styles, React/Vue/Svelte component names, and a screenshot cropped to the element or area; "Batch edits" mode collects notes as numbered pins and sends them together; Cmd/Ctrl+Shift+D toggles. CAUTION on provenance: fetching cursor.com/docs/agent/design-mode returned a 308 redirect to docs.grok.com and the page presents the feature as a "Grok Build" feature (Annotate requires "Grok Build 3.24.18"), with no dates. I could not tell who publishes that page or how it relates to Cursor. Treat the shortcut and field details as unverified for Cursor itself. — [docs page reached by redirect](https://docs.grok.com/build/agents-window/agent/design-mode)
- Cursor December 2025 announcement of a "browser visual editor" with sidebar style controls (sliders, palettes, design tokens) — search-summary only, not opened: [Cursor blog: browser visual editor](https://cursor.com/blog/browser-visual-editor)
- A forum thread reports Select Element existed in the Editor view browser while Design Mode was only in the Agent view; and that Select Element stops working when the browser is opened in a separate window (EPAM review). Date unclear; may have changed. — search-summary of [Cursor forum](https://forum.cursor.com/t/design-mode-in-classic-not-agent-view/164806) and [EPAM review](https://www.epam.com/insights/ai/blogs/composer-ide-browser-tool-review)
- GitHub Copilot coding agent: review comments on the agent's pull request are instructions. Mention @copilot in a PR comment or review and the agent pushes commits to the PR branch and re-requests review. GitHub recommends batching review comments instead of submitting singly. Plain notes without the mention are not treated as commands (changelog 2025-08-05). Only users with write access can steer it. The agent cannot approve or merge its own PR. Paid plans only. — search-summary of [GitHub docs: review Copilot PRs](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/review-copilot-prs) and [GitHub changelog 2025-08-05](https://github.blog/changelog/2025-08-05-copilot-coding-agent-improved-pull-request-review-experience)
- tldraw Make Real (2023-11-18): marking up a generated result with notes and drawings and resubmitting it as the next prompt worked; the canvas acts as a "conversation space". — [tldraw blog](https://tldraw.dev/blog/make-real-the-story-so-far)

Measured results (adjacent evidence):
- DirectGPT (CHI 2024, Masson, Malacria, Casiez, Vogel): a direct-manipulation layer over ChatGPT. Participants were 50% faster, used 50% fewer prompts and 72% shorter prompts than baseline ChatGPT for editing text, code and vector images. N not stated on the abstract page. Lab study of editing tasks, not agentic coding. — [arXiv 2310.03691](https://arxiv.org/abs/2310.03691)
- VisPilot (arXiv 2504.13700, published in IEEE TVCG vol 32 no 9, Sept 2026; Wen et al.): text-only vs multimodal (text, sketch, direct manipulation) prompting for visualization authoring. Abstract: multimodal helps convey spatial constraints, local references and design preferences, at "comparable task efficiency". A search summary reports higher task accuracy and more satisfying experience without a significant efficiency difference; N and numbers not confirmed on the page I opened. — [arXiv abs](https://arxiv.org/abs/2504.13700)
- Speech plus pointing in VR (Chen, Grubert, Kristensson, arXiv 2410.21091, N=24): LLM-assisted speech-and-pointing kept its advantage over a baseline even when targets were hard to name. Completion-time numbers not confirmed. — search-summary of [arXiv 2410.21091](https://arxiv.org/abs/2410.21091v1)
- VR coreference (arXiv 2509.08689): adding gaze and pointing cues to speech transcripts raised GPT coreference accuracy by 26.5% over speech-only. Not a coding setting. — search-summary of [arXiv 2509.08689](https://arxiv.org/html/2509.08689v1)
- A 2026 egocentric video benchmark (arXiv 2603.12533) found multimodal LLMs often fail when the referent is shown only by a pointing gesture. — search-summary of [arXiv 2603.12533](https://arxiv.org/pdf/2603.12533v1)

### Inferences
- Element pickers work because they convert a vague deictic act into machine-readable identity (selector, component name, source mapping) plus a visual crop. The gain is likely mostly from grounding to code, not from the pointing gesture itself.
- There is no direct evidence on speed or accuracy of "this/here" versus textual description for coding agents. A design discussion should treat the vendor claim as untested, and could run its own small within-subject study.
- Review comments on diffs as instructions are the lowest-risk pointing channel because the anchor (file, line) is already exact. Batching and the explicit mention (to separate notes from commands) are design choices worth copying.

### Gaps
- No independent measurement of element-picker features. No dated user reports I could fetch beyond forum snippets.
- Could not confirm who publishes the docs.grok.com page or whether Cursor's own docs differ.
- Did not find evidence for a Figma-style comment pin used as an agent instruction in a shipped coding tool (design tools such as Figma Make were not searched).

## 2. Input by sketch and diagram

### Takeaway
Sketch-to-UI is demonstrated and popular (tldraw Make Real, 2023) but the evidence is demos and small studies; the main documented weakness is ambiguity of marks. I found no official successor to Make Real.

### Cited Findings
- Make Real (tldraw, 2023-11-18): a drawn UI on a canvas is sent to GPT-4 with Vision, the generated site appears as an iframe on the canvas, and marked-up results can be resubmitted. Problem: iframe content exports as empty rectangles, so the team had to send the previous HTML back with the image. Launch overloaded the API rate limit. — [tldraw blog](https://tldraw.dev/blog/make-real-the-story-so-far)
- Search found no official successor announcement for Make Real. tldraw's main repository lists newer AI features (agents that read and modify canvas content, chat where users annotate images). One community fork was archived 2026-06-04, which says nothing about tldraw's plans. — search-summary of [tldraw GitHub](https://github.com/tldraw/tldraw)
- SketchGPT (UIST 2025): the same sketch can indicate different intents in different contexts; an arrow can mean pointing at an element, up, or movement. — search-summary of [SketchGPT UIST 2025 PDF](https://orca.cardiff.ac.uk/id/eprint/181362/1/SketchGPT_UIST2025.pdf)
- Design ideation study (arXiv 2511.05817, small N, venue unconfirmed): Sketch-only was rated lower than Text for defining direction; adding tags to sketches closed the gap. Another snippet (arXiv 2602.22171, 12 participants) may or may not be the same study; unconfirmed. — search-summary of [arXiv 2511.05817](https://arxiv.org/pdf/2511.05817v1) and [arXiv 2602.22171](https://arxiv.org/html/2602.22171v2)
- TalkSketch formative study (six people): text prompting often interrupts creative ideation. — search-summary, most likely from [arXiv 2602.22171](https://arxiv.org/html/2602.22171v2); the exact source paper was not confirmed (unverified)
- Design2Code benchmark (NAACL 2025): 484 real webpages; GPT-4V best in human and automatic evaluation; models lag in recalling visual elements and generating correct layout. This is screenshot-to-code, not sketch-to-code; it is evidence about how faithfully a reference image is reproduced. — [arXiv 2403.03163](https://arxiv.org/abs/2403.03163)

### Inferences
- A sketch conveys layout and relative size cheaply but not behaviour, state or data; it needs text labels or tags to disambiguate. For an editor, sketches fit UI work only.
- Make Real's opaque-iframe problem generalises: the model must be shown the structure behind the picture (HTML, accessibility tree), not just pixels.

### Gaps
- No 2025-2026 controlled study of sketch versus text for coding agents specifically.
- Did not search whiteboard/diagram-as-specification tools (Excalidraw, Mermaid input, Figma Make) or arrows on screenshots as a product feature.

## 3. Input by direct manipulation (plans, sliders, editing artifacts, demonstration)

### Takeaway
Editable plans are common (plan modes in several tools); evidence on their value is mixed: editing a plan did not raise trust and raised cognitive load in one study, while a co-edited plan document improved steerability in another. Programming by demonstration with LLM agents has early small studies with positive results.

### Cited Findings
- Plan-Then-Execute (arXiv 2502.01390): users could edit a draft plan before execution; people over-trusted plausible plans; editing the plan did not significantly change subjective trust but raised cognitive load. — search-summary of [arXiv 2502.01390](https://arxiv.org/abs/2502.01390)
- Cocoa (arXiv 2412.10999): interactive plan in a document that user and agent co-edit; 16 researchers; improved steerability without hurting ease of use against a chat baseline. — search-summary of [arXiv 2412.10999](https://arxiv.org/pdf/2412.10999v4)
- A June 2026 paper notes VS Code Agent Mode, Cursor and Cline have adopted a Plan Mode (develop a plan with the agent before execution). — search-summary of [alphaxiv 2607.23670](https://www.alphaxiv.org/abs/2607.23670.md)
- Pista (arXiv 2604.20070, N=8 formative, N=16 within-subjects, spreadsheet agent): active participation in execution affected both outcomes and user comprehension. — search-summary of [arXiv 2604.20070](https://arxiv.org/html/2604.20070)
- Multi-agent co-planning study (arXiv 2605.23023): reports effort-control-risk trade-offs when steering plans. — search-summary of [arXiv 2605.23023](https://arxiv.org/html/2605.23023)
- Cursor Design Mode includes in-place text editing and CSS inspector edits on the page, which are then passed to the agent (see section 1; provenance caution applies). — [docs page reached by redirect](https://docs.grok.com/build/agents-window/agent/design-mode)
- Cursor visual editor: sliders and palettes for style adjustment, announced December 2025. — search-summary of [Cursor blog](https://cursor.com/blog/browser-visual-editor)
- ALLOY (arXiv 2510.10049, Oct 2025): browser system that turns a demonstration into an editable reusable workflow for LLM web agents; 12-participant study found demonstration-based creation better than prompt-based agents and manual workflows at capturing intent and procedural preference, with lower cognitive load. — [arXiv 2510.10049](https://arxiv.org/abs/2510.10049)
- TaskMind (CHI 2025, Yin et al.): programming by demonstration for GUI automation; 79.5% success generalising to new parameters in simulation; 20-participant within-subjects study (results not confirmed). — search-summary of [PDF](https://pi.cs.tsinghua.edu.cn/wp-content/uploads/2025/06/3706598.3713356.pdf)
- "How Should Agents Read Demonstrations?" (arXiv 2606.20978, June 2026): across 85 web tasks, segmenting flat action logs into named subgoal groups beat flat logs. Benchmarks the agent's reading, not a human study. — search-summary of [arXiv 2606.20978](https://arxiv.org/pdf/2606.20978)

### Inferences
- Dials for autonomy and effort: I found no study; they exist as permission modes and effort settings in tools, but this was not researched here.
- The plan-editing result implies a plan view should be cheap to skim and approve, not a form to fill in; the cognitive load cost of editing is real.
- Bidirectional editing (edit the output, agent infers the code change) appears in Cursor's visual editor; no evaluation found.

### Gaps
- No evidence found on dragging tasks between agents, or on autonomy sliders.
- Kiro's spec workflow: search returned nothing; not covered.
- Programming by demonstration for coding agents specifically (not web automation): nothing found.

## 4. Input by voice

### Takeaway
Voice dictation is built into Claude Code and Cursor, and raw speech is about 3x faster than typing in the classic mobile study; but evidence for coding-agent prompts is weak and the one large 2026 study (N=919 students) found typed prompts succeeded more often than unedited voice prompts, with the gap vanishing when the transcript was edited.

### Cited Findings
Products and documentation:
- Claude Code voice dictation (`/voice`): hold-to-record (default, Space) or tap-to-record-and-send (`/voice tap`); transcript appears live in the prompt and can be mixed with typing; tuned for coding vocabulary (regex, OAuth, JSON, localhost) and adds the project name and git branch as recognition hints; 20 languages; auto-submit only when the transcript is three or more words; stops after 60 s of silence or 10 min total; Esc cancels. Requires a claude.ai login (not API key, Bedrock, Vertex, Foundry); needs a local microphone, so it does not work in cloud sessions or SSH; also in the VS Code extension (not VS Code Remote); in hold mode it also works for replying to a background session in agent view. Audio is streamed to Anthropic's servers; not processed locally. Transcription does not consume tokens. Version details are from the English docs page fetched 2026-12-03. — [Claude Code docs: voice dictation](https://code.claude.com/docs/en/voice-dictation)
- Cursor Design Mode: voice dictation attached to element notes; Cursor blog claims "more precise targeting and faster input" with no data. — [Cursor blog](https://cursor.com/blog/design-mode)
- A New Stack article (not opened; fetch returned 403) is summarised in search as saying Cursor and Google join OpenAI in giving coding agents a voice, that Claude Code "stays silent" (this concerns the agent speaking, may be outdated), and that Google is sunsetting Jules. Unverified. — search-summary of [The New Stack](https://thenewstack.io/cursor-antigravity-voice-agents/)

Measured results:
- Ruan, Wobbrock, Liou, Ng, Landay (2016): speech input was 2.93x faster than the iPhone keyboard for English (153 vs 52 WPM), 2.8x for Mandarin. Corrected-error rate was lower for speech in the abstract, but post-entry errors were slightly higher for speech (0.55% vs 0.35% English). Lab study of short phrases, not code or agent prompts. — search-summary of [Stanford HCI page](https://hci.stanford.edu/research/speech/paper.html) and [Stanford news](https://news.stanford.edu/2016/08/24/stanford-study-speech-recognition-faster-texting/)
- "Say What?" (ITiCSE 2026, arXiv 2607.05808, submitted 2026-07-07): 919 introductory programming students solved prompt problems with text or voice. For two of three problems, typed prompts gave a higher first-attempt success rate than unedited voice prompts; editing the transcript removed the difference; most students tried only text and said they preferred it. Students, not professional developers. — [arXiv 2607.05808](https://arxiv.org/abs/2607.05808)
- CONVO (2020, 45 people): voice-only, text-only, voice-or-text; users valued voice efficiency and text precision; novices more optimistic about voice than advanced users. — search-summary of [arXiv 2003.01318](https://arxiv.org/pdf/2003.01318)
- Older speech-programming work: Begel and Graham found developers reluctant to speak literal code aloud and found voice slower than typing; an expert spreadsheet-debugging study found voice slower and less accurate than keyboard and mouse. Both predate LLM-era speech recognition. — search-summary of [Microsoft Research page](https://www.microsoft.com/en-us/research/?p=154727) and [arXiv 0802.3483](https://arxiv.org/pdf/0802.3483)
- Accessibility: voice coding studies with physically impaired developers report speech-accuracy problems and learning cost of custom commands; a 14-developer ICMI 2022 study found voice code navigation let all users complete standard tasks. — search-summary of [Creed et al.](https://www.open-access.bcu.ac.uk/15942/1/Creed_Voice_Coding_Experiences_Disabled_Developers%20%28Author%20Accepted%20Manuscript%29.pdf) and [Paudyal ICMI 2022](https://www.open-access.bcu.ac.uk/13614/1/Paudyal_ICMI_2022.pdf)

Practitioner and vendor-linked reports (low reliability):
- A voice-tool vendor-linked blog claims about 179-184 WPM with dictation and a personal 6-month account of fewer iterations (1-2 vs 3-5 per feature); anecdotal, from a site tied to a voice product. Typing estimates in these pieces range 40-90 WPM. Claims such as "92% of developers use AI tools daily" and a Gartner "40% will mandate voice workflows" have no verifiable source. — [Zack Proser](https://zackproser.com/blog/voice-coding-vs-typing-productivity-comparison), [DEV post](https://dev.to/devtoolpicks/best-voice-coding-tools-for-indie-hackers-in-2026-5gjj)
- LeadDev: self-consciousness about speaking aloud is the main barrier; RSI and disability drove voice coding long before LLMs. — search-summary of [LeadDev](https://leaddev.com/technical-direction/engineers-are-coding-out-loud)

### Inferences
- Voice wins on raw words per minute, but long spoken prompts are unedited and rambling; the student study suggests a review-and-edit step recovers the accuracy.
- Voice fits long, contextual instructions and short steering ("stop, use the other file"), less so precise identifiers; Claude Code's recognition hints for branch and project names address that.
- Voice requires a local microphone; open-plan office and remote sessions limit it.

### Gaps
- No controlled speed study of professional developers prompting coding agents by voice versus typing.
- Cursor voice implementation details (engine, languages) not found.
- "Conversational voice mode" with an agent talking back for supervision: only third-party hobby tools surfaced (see section 6); no vendor documentation confirmed.

## 5. Input by example, test or constraint

### Takeaway
Human-written tests are a strong specification signal for agents in benchmarks; agent-written tests are weak and gameable. Reference screenshots work moderately (Design2Code). I found no evidence on bug-video-as-specification.

### Cited Findings
- TDFlow (arXiv, preprint): 94.3% success with human-written tests vs 69.8% on SWE-Bench Verified when it generates its own tests; 88.8% on SWE-Bench Lite with human tests. Self-reported. — search-summary of [arXiv 2509.24148](https://arxiv.org/pdf/2509.24148v2) (attribution of the numbers to this ID is uncertain; verify)
- TENET (repository-level test-driven generation): 69.08% and 81.77% Pass@1 on REPOCOD and RepoEval. — search-summary of [arXiv 2510.23761](https://arxiv.org/pdf/2510.23761v2)
- TDD-Bench Verified: best LLM fail-to-pass rate 23.6% when LLMs must write tests for issues; Auto-TDD 21.7% on SWT-bench Lite. — search-summary of [arXiv 2412.02883](https://arxiv.org/html/2412.02883v1)
- Martin Fowler's site: agents often write implementation first, skip confirming the red step, and none of the runs followed TDD perfectly. — search-summary of [Fowler article](https://martinfowler.com/articles/exploring-gen-ai/tdd-in-the-agent-loop.html)
- A 2026 study (arXiv 2607.05139): high pass rates and coverage do not imply conformance to the original specification when code is written before tests. TDAD paper flags specification gaming and proposes hidden test splits. — search-summary of [arXiv 2607.05139](https://arxiv.org/pdf/2607.05139)
- Design2Code (see section 2) covers reference screenshot as specification. — [arXiv 2403.03163](https://arxiv.org/abs/2403.03163)
- Claude Code Remote Control lets a user attach a photo or file from the phone with a caption; Claude sees photos directly. This is a channel for a photo of a bug or a screen. — [Claude Code docs: Remote Control](https://code.claude.com/docs/en/remote-control)

### Inferences
- A failing test is an unambiguous, machine-checkable instruction and doubles as the agent's stopping criterion; it is the strongest non-text input where it can be written.
- The risk is gaming and weak self-written tests, so the editor should mark which tests the human wrote.

### Gaps
- No evidence found on video of a bug as specification, or on input/output examples in agent UIs.
- The benchmark numbers are preprints with self-reported results and I did not open the papers.

## 6. Output beyond text (generated UI, diagrams, plans, recordings, narration, previews)

### Takeaway
Agent output as interactive UI is now an official standard (MCP Apps, January 2026) and a research result (Google generative UI, November 2025). For coding agents the most concrete shipped form is video, screenshots and logs attached to PRs by cloud agents. Narrated walkthroughs and audio summaries exist only as third-party tools.

### Cited Findings
- Google Research generative UI (Nov 2025): in the Gemini app ("dynamic view") and Search AI Mode; uses Gemini 3 Pro with tool access, system instructions and post-processing; output is HTML/CSS/JS. Human preference: expert-designed sites highest, generative UI close behind with a substantial gap to other output methods; "comparable" to expert in about 50% of cases per the paper summary; generation can take a minute or more; occasional inaccuracies. Vendor-run evaluation. Paper: "Generative UI: LLMs are Effective UI Generators". — search-summary of [Google Research blog](https://research.google/blog/generative-ui-a-rich-custom-visual-interactive-user-experience-for-any-prompt/) and [arXiv 2604.09577](https://arxiv.org/pdf/2604.09577)
- MCP Apps (announced 2026-01-26): official MCP extension; tools declare a UI resource that the host renders in a sandboxed iframe (dashboards, forms, multi-step workflows). Claude shipped interactive connectors (Asana, Slack, Figma) on web, mobile and desktop; support also in VS Code, Goose, ChatGPT. Builds on MCP-UI and OpenAI's Apps SDK. — [MCP blog](https://blog.modelcontextprotocol.io/posts/2026-01-26-mcp-apps/), [Claude blog](https://claude.com/blog/interactive-tools-in-claude), [The Register](https://www.theregister.com/2026/01/26/claude_mcp_apps_arrives) (search-summaries)
- Cursor cloud agents (changelog 2026-02-24): each agent runs in its own VM with a full dev environment and produces PRs with videos, screenshots and logs "so you can validate what they built before diving into the diff". Docs say artifacts attach to the PR; posting to GitHub PR descriptions is opt-in via a setting. A forum bug report (v2.5.25) said artifacts did not appear in the PR and a staffer said they were viewable only inside Cursor (IDE, web, mobile) at that time; may have changed. A forum commenter noted the video is a polished demo recorded after validation, not a self-review. Enterprise-only claim is an unverified user comment. — search-summary of [Cursor blog: agent computer use](https://cursor.com/blog/agent-computer-use), [docs](https://cursor.com/docs/cloud-agent/capabilities), [forum](https://forum.cursor.com/t/cursor-cloud-agents-do-not-post-their-screenshots-or-videos-to-pr/152974)
- Narrated walkthroughs and audio: PR Explainer (VS Code extension, narrates a PR while highlighting code), CodeWalk AI, a "codewalk" skill that turns a diff into a narrated walkthrough and pipes comments back, a git commit video walkthrough spec, VibeRadio and Heard (speak agent output). Third-party and hobby tools; no adoption or evaluation data. Simon Willison's "linear walkthroughs" pattern is text. — search-summary of [Product Hunt PR Explainer](https://www.producthunt.com/products/pr-explainer), [Willison](https://feeds.simonwillison.net/guides/agentic-engineering-patterns/linear-walkthroughs/), [Heard](https://github.com/heardlabs/heard)
- Claude Code agent view: background sessions with a "peek" panel for replies (mentioned in the voice doc). — [Claude Code docs: voice dictation](https://code.claude.com/docs/en/voice-dictation)
- Make Real: output rendered as a live iframe on the canvas, side by side variants. — [tldraw blog](https://tldraw.dev/blog/make-real-the-story-so-far)
- Design Mode and hot reload give live preview of the running app after each edit. — [Cursor blog](https://cursor.com/blog/design-mode)
- Gulf of evaluation: a CHI 2024 argument that LLMs narrow the gulf of execution but may widen the gulf of evaluation, because output is probabilistic and harder to interpret; it adds a "gulf of envisioning" (turning intent into a prompt). — search-summary of [arXiv 2309.14459](https://arxiv.org/pdf/2309.14459.pdf)

### Inferences
- For supervision, output that lets a human check outcomes (a video, a diff of rendered UI, test results) addresses the gulf of evaluation better than a longer text log.
- Agent-recorded demos can be persuasive without being verification; a design should show them next to the diff, not instead of it.

### Gaps
- No independent evidence that reviewers prefer video or screenshots over diffs; a "30-second video instead of reading the diff" claim and a 35% figure came from an article I did not verify.
- Audio summaries from first-party coding tools: unconfirmed. NotebookLM and Codex narration not found.
- Claude artifacts updates in 2026: not found in this search.
- Visual diffs and code tours (CodeTour in VS Code): not researched.

## 7. Shared-workspace metaphors and presence

### Takeaway
Studies find visible agent presence improves awareness and predictability but adds distraction and a sense of being watched. There is no shipped coding-tool evidence I could confirm for "follow the agent".

### Cited Findings
- Codellaborator (Pu et al., CHI 2025, arXiv 2502.18658; within-subject N=18, three versions): proactive agent was more efficient than prompt-only but caused workflow disruptions; presence indicators and interaction context reduced the disruption and improved awareness of AI processes; a task-boundary heuristic (CodeGhost) reduced time to comprehend responses; participants ambivalent about highly proactive assistants; trade-offs for control, ownership and understanding; some found presence distracting. Small N, design insights not effect sizes. — search-summary of [arXiv 2502.18658](https://arxiv.org/pdf/2502.18658) and [VT repository](https://vtechworks.lib.vt.edu/items/385b68cb-ccfc-41fd-9814-32e1a81c8fc3)
- Humanlike collaborative writing study (arXiv 2605.24729, n=48): a moving cursor helped people understand the agent's intent but evoked surveillance feelings (monitored, judged, compared); costs eased with visible alignment. — search-summary of [arXiv 2605.24729](https://arxiv.org/html/2605.24729v1)
- Collaborative document editor with shared agents (CHI 2026, arXiv 2509.11826; N=30, 14 teams, one week): agent profiles and tasks as shared objects; teams applied existing norms of authorship, control, ownership; profiles seen as personal, created agents and outputs as shared. — search-summary of [arXiv 2509.11826](https://arxiv.org/html/2509.11826v2)
- Cleo (arXiv 2603.02050; 10 professional designers): step-by-step execution visibility allowed anticipation and timely intervention; designers wanted to interleave their own work with the agent's; conflicts arose when the agent could not tell feedback from independent work. — search-summary of [arXiv 2603.02050](https://arxiv.org/pdf/2603.02050)
- GitHub: the agent comments as a PR collaborator, requests review, cannot approve or merge, unassigning stops it from responding and later reassignment does not process missed comments. — search-summary of [GitHub docs](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/review-copilot-prs)
- Claude Code: subagent and workflow progress stays in sync across terminal, browser and phone; the terminal shows connection status and tool activity during a remote session. — [Remote Control docs](https://code.claude.com/docs/en/remote-control)

### Inferences
- Presence cues help when they show what the agent is about to touch, and hurt when they feel like surveillance or compete for attention; make them optional and quiet.
- Concurrent work needs the agent to tell the human's edits from its own; Cleo shows the failure mode.

### Gaps
- No product-level evidence on multiplayer-cursor agents in code editors (e.g. Zed or similar); not searched.
- All studies use small samples and short sessions.

## 8. Mobile and asynchronous channels

### Takeaway
By mid-2026 every major vendor has a phone client for monitoring and steering agents; Claude Code's own docs confirm forwarded permission prompts and push notifications. Evidence on outcomes is anecdotal.

### Cited Findings
- Claude Code Remote Control (docs fetched 2026-12-03): continue a local session from the Claude iOS or Android app or claude.ai/code; code keeps running on your machine; QR code from the terminal; messages sendable interchangeably from terminal, browser and phone; subagent and workflow progress stays in sync; attach photos or files from the phone; reconnect after sleep; permission prompts and `AskUserQuestion` questions are forwarded to the phone and stay open until answered (some other dialogs expire after five minutes by default); mobile push notifications: "Push when Claude decides" and "Push when actions required" (permission prompts and questions), no per-event configuration beyond those two toggles; pushes are skipped while you type at the terminal; requires claude.ai login. — [Claude Code docs: Remote Control](https://code.claude.com/docs/en/remote-control)
- Claude Code Channels (push events from Telegram, Discord or your own server into the session) are listed in the same doc as a separate mechanism for reacting to external events. — [Remote Control docs](https://code.claude.com/docs/en/remote-control)
- Cursor iOS app (public beta, 2026-06-29, per a reporter): start sessions, check agent output, communicate with running agents. Approval and voice not confirmed. Anthropic's Boris Cherny says most of his coding now happens on his phone (his own statement). iPad also; Android not announced. — [The Next Web](https://thenextweb.com/news/cursor-mobile-app-coding-agents-phone)
- OpenAI Codex in the ChatGPT mobile app (preview, 2026-05-14, per a dev.to post): switch models, add context, redirect mid-run, approve paused commands. — search-summary of [dev.to](https://dev.to/max_quimby/codex-goes-mobile-a-phone-as-steering-wheel-playbook-1obe) (secondary, unverified)
- AWS Kiro native iOS app (2026-06-17, per The New Stack): monitor, steer, approve agentic coding sessions. — search-summary of [The New Stack](https://thenewstack.io/aws-kiro-mobile-ios-agentic-coding/)
- Devin through Slack: one comparison table only; unverified. Third-party bridges (ntfy.sh permission hook, CC Pocket, CodeAgent Mobile, HAPI with Telegram Mini App) exist for approvals. — search-summary of [dev.to](https://dev.to/yuu1ch13/approve-claude-code-permission-requests-from-your-phone-47nd)
- Jules: a New Stack piece (unopened) says Google is sunsetting it; unverified.

### Inferences
- A phone surface is a different design problem: short decisions (approve, answer a question, pick an option), photo input, and notification triage. The documented split of "decides" versus "action required" pushes is a useful template.
- Presence-aware suppression (skip pushes while at the keyboard) is a simple coordination device.

### Gaps
- No usage data or user studies on approving from a phone; no evidence on approval errors or fatigue.
- Slack/Teams chat-as-remote-control for Devin, Copilot or Codex: not verified from primary pages.

## 9. Research evidence and theory (direct manipulation, gulfs, user studies)

### Takeaway
The classic argument says direct manipulation (continuous representation, physical action, rapid incremental feedback) shrinks the gulfs of execution and evaluation; applied to LLMs, recent work argues chat meets none of Shneiderman's conditions. Controlled evidence for the modalities against text is thin and mostly from non-agentic tasks.

### Cited Findings
- Direct manipulation conditions per a 2026 position paper (Shneiderman's three): continuous representation of objects, physical actions on them rather than complex syntax, rapid incremental feedback; the paper says chat meets none, which is a poor fit for tasks where objects must be seen and edited, but fine for quick exchanges. — search-summary of [arXiv 2605.06901](https://arxiv.org/pdf/2605.06901) (position paper; I did not confirm the exact wording)
- Gulfs applied to LLMs (CHI 2024, Subramonyam et al., arXiv 2309.14459): LLMs narrow the gulf of execution (no action specification, only intent) but may widen the gulf of evaluation; a new "gulf of envisioning" is the difficulty of turning intentions into prompts. — search-summary of [arXiv 2309.14459](https://arxiv.org/pdf/2309.14459.pdf)
- "Software as Content: Dynamic Applications as the Human-Agent Interaction Layer" (arXiv 2603.21334, 2026) argues for generated applications as the interaction layer; not read. — search-summary of [arXiv 2603.21334](https://arxiv.org/pdf/2603.21334)
- Original sources (Hutchins, Hollan, Norman 1985; Shneiderman 1983) were not retrieved; the above are secondary restatements.
- Study table (measured; all lab or small N): DirectGPT 50% faster, 50% fewer prompts (CHI 2024); VisPilot higher accuracy, comparable efficiency (TVCG 2026); Plan-Then-Execute no trust gain, more load; Cocoa better steerability, N=16; ALLOY demonstration beats prompts, N=12; "Say What?" typed beat unedited voice, N=919; Codellaborator proactive+presence, N=18. Citations are in the sections above.
- Proactive-assistant trade-off and ownership concerns also appear in the Codellaborator study (section 7).

### Inferences
- The evidence supports a hypothesis, not a conclusion: modalities that give the human a persistent object to look at and point to (a plan, a rendered preview, a diff) help evaluation and steering, while modalities that only speed input (voice) help throughput but not accuracy.
- Most studies test short, bounded tasks. Supervising an agent over a long run (many minutes, many files) is not covered.

### Gaps
- No CHI/UIST/IUI 2023-2026 study found that compares element picking, sketching, voice and text for directing coding agents.
- Did not retrieve the ACM pages directly; relied on arXiv.

## 10. Known weaknesses of each modality

### Takeaway
Each modality has a documented or reported failure mode; most are inferred from small studies or vendor caveats.

### Cited Findings
- Pointing and element pickers: tool-specific bugs (Select Element broken in a detached browser window; Design Mode missing from the Editor view at one time); features tied to a running web page. — search-summary of [EPAM](https://www.epam.com/insights/ai/blogs/composer-ide-browser-tool-review), [Cursor forum](https://forum.cursor.com/t/design-mode-in-classic-not-agent-view/164806)
- Deixis by models: multimodal LLMs often fail when a referent is shown only by a pointing gesture (2026 benchmark). — search-summary of [arXiv 2603.12533](https://arxiv.org/pdf/2603.12533v1)
- Sketches: same mark, different intent (SketchGPT, UIST 2025); sketch-only rated lower than text for direction, fixed with tags; Make Real needed the HTML behind the iframe. — see section 2
- Voice: unedited voice prompts succeeded less than typed in a 919-student study; users reluctant to speak code aloud; self-consciousness; needs a local mic, not in SSH or cloud sessions; audio goes to a server (Claude Code). Accessibility: voice helps users with RSI but speech-accuracy and command-learning costs are reported. — [arXiv 2607.05808](https://arxiv.org/abs/2607.05808), [Claude Code voice docs](https://code.claude.com/docs/en/voice-dictation), [LeadDev](https://leaddev.com/technical-direction/engineers-are-coding-out-loud)
- Plans: over-trust of plausible plans; editing raises load. — [arXiv 2502.01390](https://arxiv.org/abs/2502.01390) (search-summary)
- Tests: weak or self-confirming agent-written tests, specification gaming. — section 5
- Generated UI: generation can take a minute or more; occasional inaccuracies; vendor-run preference evaluation. — section 6
- Presence: surveillance feelings, distraction. — section 7
- Mobile: forwarded dialogs can expire (five minutes for some types); iOS Focus modes can suppress pushes; no per-event push configuration. — [Remote Control docs](https://code.claude.com/docs/en/remote-control)

### Inferences
- Pointing-based inputs are poorly accessible to blind or keyboard-only users; voice is the counterpart. This is an inference: I found no source on accessibility of element pickers.
- Discoverability: Claude Code shows a "hold space to speak" hint for the first three sessions with voice enabled, an example of dealing with it. — [voice docs](https://code.claude.com/docs/en/voice-dictation)

### Gaps
- Accessibility of annotation tools, sketch precision limits measured against text, and social settings for voice beyond the self-consciousness report: no primary data found.
