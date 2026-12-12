# Visualisation and interaction techniques for seeing and steering many concurrent processes (applied to parallel AI coding agents)

Research date: 2026-12-03. Source dates are given where I could confirm them; "undated" means the page showed none. Scope note: about 19 web searches/fetches were run. Search returned abstracts, snippets and summaries, not always full texts, so effect sizes are mostly missing. Anything I could not tie to a URL is under Gaps or labelled "unverified (background knowledge)", never in Cited Findings. The "scaling at 5 / 50 / 500" judgements are my inferences, not measured results; no source I found measured any of these techniques at those counts for agents.

---

## 1. Perceptual basics that constrain any such display

### Takeaway
Preattentive features (one glance, under roughly 200 ms) let a viewer spot a single differing item, but attention, memory and expectation limit what is seen. Hue is a good identity channel only for a small number of bins (slide-level rule of thumb 6-12). Change blindness is documented in command-and-control monitoring, so a display that depends on the viewer noticing a change on their own will lose events; dedicated change-detection aids are recommended. Shneiderman's mantra and the overview+detail / zoom / focus+context trichotomy give the interaction skeleton, but the evidence base for the mantra is a design taxonomy, not an experiment.

### Cited Findings
- Healey and Enns (2012, IEEE TVCG 18(7):1170-1188) survey attention and visual memory for visualisation. They cover five theories of preattentive processing, and link visual memory limits to postattentive amnesia, memory-guided attention, change blindness, inattentional blindness and the attentional blink. Their core claim: what is seen depends on where attention is focused and on what is already in mind. — [Healey publications page](https://healey.csc.ncsu.edu/publications/15783), [paper PDF](https://www.csc2.ncsu.edu/faculty/healey/download/tvcg.12a.pdf)
- Preattentive tasks complete in a single glance, because a saccade takes at least 200 ms to initiate. Healey's page also notes that "preattentive" is now known to be a misnomer, since attention matters even at this early stage. Features listed include hue, size, density, contrast, curvature, flicker and motion direction. — [Healey, Perception in Visualization](https://csc2.ncsu.edu/faculty/healey/PP)
- Munzner-based lecture slides pair hue with categorical identity, and luminance and saturation with ordered magnitude. A slide gives a rule of thumb of 6-12 colour bins (including background and highlights). Rainbow is a poor default for ordered data. These are lecture slides, not the book text. — [Munzner, VAD colour slides](https://cs.ubc.ca/~tmm/talks/vad/VAD-color.pdf), [Munzner course slides](https://www.cs.ubc.ca/~tmm/courses/grad/slides/week5.pdf)
- Change blindness in command-and-control: detecting task-relevant changes is necessary for monitoring dynamic situations. An eye-tracking study in a simulated command-and-control task found that unfixated changes were missed more often than fixated ones. A review argues systems should give users dedicated change-detection tools rather than rely on memory and attention. A radar tool (CHEX) logs changes in a table beside the display as a second chance to notice them. — [Cognitive Research: Principles and Implications, 2016](https://cognitiveresearchjournal.springeropen.com/articles/10.1186/s41235-016-0033-4), [Cardiff ORCA record](https://orca.cardiff.ac.uk/30726) (the Human Factors study is crossref DOI 10.1177/0018720812443066 in the search results: [crossref](https://api.crossref.org/works/10.1177%2F0018720812443066))
- Auditory alarms were tested as an aid for catching visual changes (Chamberland et al.), and that paper also warns that operators can miss auditory alerts through inattentional deafness. I saw only excerpts. — [Cognitive Research 2016](https://cognitiveresearchjournal.springeropen.com/articles/10.1186/s41235-016-0033-4)
- Shneiderman (1996, IEEE Symposium on Visual Languages, pp. 336-343): "overview first, zoom and filter, then details on demand". Taxonomy of 7 data types (1D, 2D, 3D, temporal, multi-dimensional, tree, network) by 7 tasks (overview, zoom, filter, details-on-demand, relate, history, extract). — [UMD DRUM record](https://drum.lib.umd.edu/items/155a868e-fb83-4115-9899-9187ea8c0498), [Utah copy](https://sci.utah.edu/~kpotter/Library/Papers/shneiderman:1996:TEHI/index.html)
- Cockburn, Karlson and Bederson (2008, ACM Computing Surveys 41(1)): overview+detail separates context and detail in space, zooming separates them in time, focus+context removes both separations (e.g. fisheye). Costs per lecture-slide summary: screen real estate and mental integration for overview+detail; cognitive load for zooming; animated transitions help only partly. — [Microsoft Research page](https://www.microsoft.com/en-us/research/?p=155152), [PDF](https://www.microsoft.com/en-us/research/wp-content/uploads/2008/01/cockburn-ComputingSurveys09.pdf), [UBC slides (secondary)](https://www.cs.ubc.ca/~tmm/courses/533-09/slides/nav.pdf)
- Small multiples vs animation: Robertson et al. (InfoVis 2008) found static displays faster and more accurate for analysing trends, small multiples most accurate, and animation fastest only for presentation. A 2019 mobile-phone follow-up with 16 items found small multiples faster to complete, with slightly lower confidence. — [Microsoft Research](https://www.microsoft.com/en-us/research/?p=145396), [Georgia Tech PDF](https://faculty.cc.gatech.edu/~stasko/papers/infovis08-anim.pdf), [Brehmer et al. 2019 arXiv](https://arxiv.org/abs/1907.03919v1). A listing on Academia.edu gives year 2000, which conflicts with the 2008 venue: [Academia.edu](https://www.academia.edu/24778502/Effectiveness_of_Animation_in_Trend_Visualization)
- Stephen Few defines a dashboard as a "single-screen display of the most important information people need to do a job, presented in a way that allows them to monitor what's going on in an instant". Secondary summaries of his mistakes: no context (comparisons or trends), excess precision, unclear measures, wrong display type, poor emphasis and order, decoration, red/green only coding. I could not confirm the full list of 13. — [UXmatters book review, 2007-04](https://uxmatters.com/mt/archives/2007/04/book-review-information-dashboard-design.php), [Few, "Why Most Dashboards Fail" PDF via Berkeley](https://blogs.ischool.berkeley.edu/i247s13/files/2013/02/WhyMostDashboardsFail.pdf), [Data School summary](https://www.thedataschool.co.uk/anh-vu/are-you-making-these-13-dashboard-design-mistakes/)

### Inferences
- Status per agent should ride on a few preattentive channels (hue for a handful of states, plus a second redundant channel such as shape, position or motion). The 6-12 hue rule of thumb means state must be a small enumeration; agent identity should not be hue-coded past about a dozen agents.
- Because unfixated changes are missed, any state change that needs a human decision (blocked, needs approval, failed) cannot rely on a colour shift in a large grid. It needs a salient event channel (a change log, an ordered "needs attention" list, or a sound), as the CHEX example suggests.
- Small multiples are the best-supported way to compare many items on one screen; animation is for presenting a single story (a replay), not for comparing agents.
- The mantra maps cleanly to agents: all-agents overview, filter to "needs me", then open a trace or diff on demand. It is guidance, not tested.

### Gaps
- No source found that tests colour-state coding with N items in a monitoring task at 50 or 500 items.
- Munzner's book chapter (hue count, channel ranking) was not read; only slides.
- Few's complete list of 13 mistakes not confirmed on a primary text.
- Visual search set-size results (search slopes) were not retrieved; unverified (background knowledge) that conjunction search time grows with set size while single-feature popout is roughly flat.

---

## 2. Time and activity: timelines, Gantt, swimlanes, traces, flame graphs, CI views, heat maps, replay

### Takeaway
Timeline and trace views are well established in operations and are what current LLM observability tools use for one run, but I found no controlled study of swimlane or trace-waterfall comprehension. Gantt-style views have documented scale limits (clutter, remedy is aggregation). Flame graphs aggregate and so scale to many threads but drop time. The LLM tools (Langfuse and others) show one trace at a time, not a fleet.

### Cited Findings
- Langfuse trace view offers Tree and Timeline tabs, plus a graph tab. Timeline was added 2024-06-12 to identify latency bottlenecks, visualise parallelism and understand multi-step reasoning. A "responsive timeline" followed 2026-08-28 so that any trace fits one screen. A graph view (2025-02-14, in beta) draws nodes for steps and edges for transitions, built from observation timings and nesting, with an aggregated overview mode and an expanded as-run DAG mode (graph view modes changelog 2026-07-13). A redesigned trace view (2026-11-20) was aimed at large agent traces. — [Langfuse agent graphs docs](https://langfuse.com/docs/observability/features/agent-graphs), [timeline changelog 2024-06-12](https://langfuse.com/changelog/2024-06-12-timeline-view), [graph view 2025-02-14](https://langfuse.com/changelog/2025-02-14-trace-graph-view), [graph view modes 2026-07-13](https://langfuse.com/changelog/2026-07-13-graph-view-modes), [responsive timeline 2026-08-28](https://langfuse.com/changelog/2026-08-28-responsive-timeline.md), [redesigned trace view 2026-11-20](https://langfuse.com/changelog/2026-11-20-redesigned-trace-view)
- One third-party comparison says Phoenix offers hierarchical tracing and timeline views without graph visualisation (single source, possibly outdated). — [ZenML, Langfuse vs Phoenix](https://www.zenml.io/blog/langfuse-vs-phoenix)
- Gantt scalability: the LiveGantt paper says existing Gantt tools suffer limited scalability; with a simple glyph (line segment or rectangle) the screen clutters as the schedule grows, and aggregation is a good remedy. — [LiveGantt, SKKU](https://idclab.skku.edu/assets/LiveGantt.pdf)
- Gantt vs alternatives, small studies: Luz and Masoodian's user study on a building schedule found users as fast and accurate with a mosaic chart as with a Gantt chart. A Project Tube Map study found participants said it shows task and group relations better but not durations as the Gantt does. — [Waikato record](https://researchcommons.waikato.ac.nz/handle/10289/5715), [Kent PDF (Burkhard et al.)](https://www.cs.kent.ac.uk/pubs/2005/2350/content.pdf)
- Flame graphs (Gregg): icicle graphs are flame graphs upside down; Perfetto's UI aggregates samples in the selected time range into a flame graph; for imported Firefox profiles it creates a track per (thread, marker name) and places overlapping non-nested events on a separate overflow track; AMD uProf plots all threads cumulatively with a dropdown for one thread. A Hacker News comment (low authority) says timelines need one lane per thread whereas flame graphs always show the aggregate. — [Gregg flame graphs](https://brendangregg.com/flamegraphs.html), [Perfetto other-formats doc](https://flutter.googlesource.com/third_party/perfetto/+show/refs/heads/canary/docs/getting-started/other-formats.md), [AMD uProf](https://docs.amd.com/r/en-US/57368-uProf-user-guide/Flame-Graph), [HN thread (weak)](https://news.ycombinator.com/item?id=43858183)
- SeeSoft (Eick et al., 1992) maps each line of code to a thin coloured row, colour set by a statistic such as author or age; slides give about 50,000 lines in one view. Later tools (Augur, Aspect Browser, GSee) refined it. — [UW course slide](https://courses.cs.washington.edu/courses/csep503/01wi/lectures/class7/tsld056.htm), [Konstanz Balzer 2005](https://graphics.uni-konstanz.de/publikationen/Balzer2005ExploringRelationsSoftware/Balzer2005ExploringRelationsSoftware.pdf), [SciTePress 2017 review](https://www.scitepress.org/Papers/2017/60723/60723.pdf)
- Replay: Robertson et al. show animation is fastest for presenting trends but worse for analysing them (see section 1). — [Microsoft Research](https://www.microsoft.com/en-us/research/?p=145396)

### Inferences
- A per-agent trace (waterfall or timeline) is the right "details on demand" view; Langfuse's own move to "fit any trace on one screen" and to an aggregated graph mode shows trace views break down with size even for one run.
- For many agents, a swimlane per agent with a coarse time axis (state bands, not individual tool calls) is the likely fleet view. Lane count is bounded by screen height: tens of lanes are plausible, hundreds need aggregation or grouping.
- File-level change heat maps (SeeSoft-style, applied to where agents are editing) fit the code editor setting naturally, but no study applies it to concurrent agents.
- Replay should be scrubbable and used for review, not for live comparison.

### Gaps
- No controlled study of swimlane or trace-waterfall comprehension found.
- Jaeger, Honeycomb, Chrome tracing, Buildkite, Bazel, GitHub Actions UI were not examined; any claims about them would be unverified (background knowledge). Perfetto/Chrome track-count limits not found.
- LangSmith, AgentOps and Phoenix visualisation features were not retrieved (LangSmith returned nothing).
- Activity heat map evidence not searched beyond SeeSoft.

---

## 3. Structure and dependency: DAGs, node graphs, treemaps, code maps, conflict views

### Takeaway
City-metaphor code maps have the one real controlled experiment I found (CodeCity, 41 participants, better correctness and time than baseline tools). Task-graph views are used by agent observability tools (Langfuse graph, aggregated and expanded). I found no evidence on dependency or conflict views for concurrent edits.

### Cited Findings
- CodeCity controlled experiment (Wettel, Lanza, Robbes, ICSE 2011, pp. 551-560): 41 participants, four locations in three countries; statistically significant gain in task correctness and reduction in completion time with CodeCity, for structural understanding and design problem assessment. The authors caveat that the outcome depends on both the approach and the tool implementation. A later study by Romano et al. (2019) tested an immersive VR version. — [ICSE 2011 page](https://2011.icse-conferences.org/content/software-systems-cities-controlled-experiment.html), [Wettel/Lanza 2010 report](https://www.inf.usi.ch/faculty/lanza/PUBS/M/Wett2010a.pdf), [ICSE paper PDF](https://www.inf.unibz.it/~rrobbes/p/ICSE2011-codecity.pdf), [Romano 2019](https://www.inf.usi.ch/faculty/lanza/PUBS/J/Roma2019a.pdf)
- A 2005 Konstanz paper proposes treemaps of software metrics and names SeeSoft as an early metrics tool; it did not report a direct treemap-vs-SeeSoft evaluation in the excerpts I saw. — [Balzer 2005](https://graphics.uni-konstanz.de/publikationen/Balzer2005ExploringRelationsSoftware/Balzer2005ExploringRelationsSoftware.pdf)
- Langfuse's agent graph renders agent steps as a DAG, with an aggregated mode (overview) and an expanded mode (as it ran). — [Langfuse agent graphs](https://langfuse.com/docs/observability/features/agent-graphs), [2026-07-13 changelog](https://langfuse.com/changelog/2026-07-13-graph-view-modes)
- Visual-diff and software-cartography context: an "Embedding Spatial Software Visualization in the IDE" exploratory study exists. I saw only the title. — [arXiv 1007.4303](https://arxiv.org/pdf/1007.4303)

### Inferences
- A treemap or city of the repository, with agents' current files highlighted and edit density as colour or height, gives a "where is the work landing" overview. Overlap (two agents in one region or file) is the natural conflict signal. This is a design suggestion, not an evaluated technique.
- Treemaps and cities stop being readable when leaf count exceeds what pixels allow; with hundreds of directories one needs zoom or collapsing to depth, and code-city approaches have mostly been tested on single systems, not live-updating ones (the CodeCity experiment used static software systems; stated as inference).
- DAG views scale to tens of nodes before edge crossings dominate; both Langfuse modes (aggregated vs expanded) are an admission of that limit.

### Gaps
- Airflow, Dagster, Temporal DAG views, node-graph editors: not examined (unverified, background knowledge only).
- No empirical work found on dependency or merge-conflict visualisation for concurrent edits (searched only indirectly).
- Sunburst evidence, software cartography, Seesoft usability results: not found.

---

## 4. Space: infinite canvases, spatial hypertext, canvas programming, spatial memory, minimaps

### Takeaway
There is positive evidence that stable spatial layout helps retrieval (Data Mountain, Code Bubbles), but the evidence is from small, older studies, and 2D-vs-3D and scaling to many items are contested. For agents, a canvas lets a person arrange agents by meaning, but no study measures this at 50 or 500 items.

### Cited Findings
- Data Mountain (Robertson et al., UIST 1998): users placed web page thumbnails on an inclined plane; the study found reliable advantages over IE Favorites. Later reports: retrieval from sets of 100 pages was faster and more accurate than Favorites, and subjects could retrieve pages six months later. Counterevidence: a 2D vs 3D comparison found no significant difference, and an Enhanced Data Mountain picture retrieval study could not conclude that spatial memory is exploited in scalable systems. — [Microsoft Research](https://www.microsoft.com/en-us/research/publication/data-mountain-using-spatial-memory-for-document-management/), [Cockburn CHI 2002](https://courses.washington.edu/hcde511/a14/readings/cockburn-chi02.pdf), [Canterbury scalability paper](https://ir.canterbury.ac.nz/items/b3effb57-871e-4817-8def-730b6020778a)
- Pad++ (CHI 1994) is an infinite-extent zoomable interface; the authors stress interactive frame rates as essential for visual exploration and note new rendering and spatial-indexing needs. I found no controlled Pad++ spatial-memory study. A Konstanz paper reports egocentric body movement improves spatial memory in zoomable peephole interfaces. — [Pad++ CHI 94](https://www.cs.umd.edu/projects/hcil/jazz/learn/papers/chi-94-pad.pdf), [Konstanz paper](https://kops.uni-konstanz.de/bitstreams/a40e639b-1254-4f6e-92dc-e0312e37ced3/download)
- Code Bubbles (Bragdon et al., CHI 2010, pp. 2503-2512): lightweight editable code fragments in concurrently visible working sets; a quantitative study reported significantly better code understanding time and fewer navigation interactions; an ICSE 2010 companion paper had a qualitative study with 23 professional developers. Microsoft's Debugger Canvas experience report concluded the paradigm scales to existing code bases. — [CHI paper (UCF)](https://www.eecs.ucf.edu/~jjl/pubs/p2503-bragdon.pdf), [UCF STARS](https://stars.library.ucf.edu/scopus2010/1077), [Debugger Canvas, Microsoft Research](https://www.microsoft.com/en-us/research/publication/debugger-canvas-industrial-experience-with-the-code-bubbles-paradigm/)
- Natto is described by Andy Matuschak's notes as "a canvas for JavaScript"; I found no other detail. Canvas Computing Prototype 1 (2022-12-03) describes a canvas environment still built around text-based language. — [Matuschak note](https://notes.andymatuschak.org/zV7FCdkt8ZJiDiW9s7WipTj), [joshondesign.com blog](https://joshondesign.com/2022/12/03/canvas_computing)
- A Dev.to post on an "Agent Grid" markets a central view of all agents with live logs (undated product blog). — [Dev.to Agent Grid](https://dev.to/orquesta_live/agent-grid-mission-control-for-parallel-ai-coding-1njf)

### Inferences
- Canvas layout by the user (agents grouped by task) plausibly uses spatial memory and the Data Mountain evidence is the closest support, but it was for a few hundred static pages, not live changing state.
- A minimap is the standard answer to getting lost on a canvas; I found no evidence in this search on minimap effectiveness.
- Automatic layout (grid or force-directed) that moves items undermines spatial memory; stable positions matter more than optimal layout (inference from the retrieval-over-six-months result).

### Gaps
- tldraw, Figma/FigJam, Miro, Muse: no sources found; any claims would be unverified (background knowledge).
- No evidence found on minimaps, or on canvas scaling to 500 live items.
- No 2024-2026 agent "mission control canvas" with independent documentation found.

---

## 5. Games as prior art (RTS, factory and colony sims, APM)

### Takeaway
Game-HCI evidence says skilled RTS play is not mainly about raw action rate; experts use hotkeys and distribute gaze better. I found no authoritative sources on Factorio or RimWorld alert design, so those are open.

### Cited Findings
- A StarCraft 2 eye-tracking study with 16 players found no APM difference between experts and low-skill players on the tasks, but experts distributed gaze more widely; experts shift from information-guided to automatic actions. — [PsyPost summary of the study, 2022](https://www.psypost.org/2022/05/expert-starcraft-players-employ-more-efficient-gaze-control-abilities-than-low-skill-players-study-finds-63180), [Attention, Perception & Psychophysics article](https://link.springer.com/article/10.3758/s13414-020-02019-w)
- A Brown University summary (2017-02-27) of StarCraft 2 studies: lower-skill players used hotkeys less and pointed and clicked at units; elite players issued up to about 200 actions per minute. — [Brown news](https://www.brown.edu/news/2017-02-27/gameskill)
- A master's thesis on APM as a proxy for workload (in World of Warcraft, not StarCraft) correlated it with NASA-TLX. I did not see its result. — [Utrecht theses](https://studenttheses.uu.nl/handle/20.500.12932/50259?show=full)
- RimWorld commentary: the UI favours function over style, and colonist status is shown graphically in a panel. These are blog and interview sources, not design research. — [Moonlit Development, 2017-12-25](https://moonlitdevelopment.squarespace.com/development-blog/2017/12/25/the-designers-folder-rimworlds-at-a-glance-user-interface-elements), [DualShockers interview](https://www.dualshockers.com/bringing-rimworld-from-pc-to-console-interview/)

### Inferences
- Control groups (hotkey-selectable sets of units) correspond to named agent groups the user can jump to by key; the evidence that experts rely on hotkeys supports keyboard-first group addressing. This is inference.
- APM is a weak measure of supervisory load, so "how many actions per minute does the interface demand" is a poor design target; reducing the need to look (gaze efficiency) matters more.
- Games cap the number of controllable units and offer a minimap, alerts and idle-worker prompts partly because attention is the bottleneck. Whether those exact devices transfer is untested.

### Gaps
- Primary sources for the RTS devices (minimap, control groups, unit portraits, idle-worker alerts, event pings, production queues), Factorio alerts, RimWorld priorities grid and Dwarf Fortress: not found. Treat any statement of them as unverified (background knowledge).
- No game-HCI study on attention across many semi-autonomous units found beyond the eye-tracking study above.

---

## 6. Operations dashboards

### Takeaway
Few's guidance is the dominant design reference but it is expert opinion based on a book and summaries I read second-hand. Agent dashboards appearing in 2026 are mostly vendor and blog material with no evaluation.

### Cited Findings
- Few's glanceability principle and common mistakes: see section 1. — [UXmatters 2007-04](https://uxmatters.com/mt/archives/2007/04/book-review-information-dashboard-design.php)
- Agent dashboards in the wild (all vendor or blog, mostly undated): Longshot's terminal dashboard redraws at 4 Hz and shows agent grids, planner trees, merge queues and activity feeds; Multi-Agent Monitor uses tmux panes; ur-dashboard labels agents active, idle or stopped; a Dev.to post proposes flagging agents that have emitted no event for some time; Grok Build's dashboard shows up to eight parallel agents on one screen. Common elements: per-agent status, model, context window use, waiting for permission. — [Longshot dashboard guide](https://www.mintlify.com/andrewcai8/longshot/guides/running-with-dashboard), [Multi-Agent Monitor](https://mcpmarket.com/tools/skills/multi-agent-monitor), [Dev.to, 17-agent dashboard](https://dev.to/edwardkubiak/i-built-an-observability-dashboard-for-17-ai-agents-with-those-same-agents-1l1k), [Dev.to Grok Build](https://dev.to/akaranjkar08/grok-build-agent-dashboard-run-8-parallel-coding-agents-from-one-screen-32bf), [Dev.to, "5 agents at once"](https://dev.to/thestack_ai/i-run-5-claude-code-agents-at-once-i-had-no-idea-what-they-were-doing-273p)
- Claude Code "Agent View", per a MindStudio blog (2026-05-13, third-party, not Anthropic docs): lists per session the ID or task name, status (running, waiting for input, completed, errored), elapsed time, last action; sortable by status so those needing attention rise to the top; the post says there is no hard session limit but about 4-6 concurrent sessions are comfortable on typical machines (a hardware limit, not a human attention limit). — [MindStudio](https://www.mindstudio.ai/blog/claude-code-agent-view-manage-multiple-agents)
- A search summary stated that one source claims 21 agents for Claude Code's multi-agent view; I did not confirm that and mark it unverified. — [MindStudio, related post](https://www.mindstudio.ai/blog/claude-code-agent-view-manage-multiple-agents-2)

### Inferences
- The shared design in these tools is a list or grid with a state field, a last-action line and a sort that floats "needs attention" to the top. That matches the evidence in sections 1 and 5 (small, redundant state encoding; avoid relying on noticing changes). The evidence that it works is absent; they are products.
- A list with sort-by-urgency scales to hundreds with scrolling; a grid of cards does not.

### Gaps
- Grafana, honeycomb/hex host grids, k9s, Lens, "single pane of glass" criticism: not searched; unverified.
- No independent evaluation of any agent dashboard found.
- Publication dates for most Dev.to posts not captured.

---

## 7. Non-visual and peripheral channels

### Takeaway
There is one good controlled study that continuous sonification improves peripheral process monitoring without hurting a primary task. Sample size is small and lab-based; nothing found on sonified program execution or agents.

### Cited Findings
- Hildebrandt, Hermann and Rinderle-Ma (2016, Int. J. Human-Computer Studies): within-subject, 18 participants; compared visual-only, visual plus auditory alerts, and visual plus continuous "forest" soundscape tied to process events. Continuous sonification gave significantly higher monitoring performance with no significant effect on the main task. — [Bielefeld record](https://pub.uni-bielefeld.de/record/2904376), [Vienna eprint](https://eprints.cs.univie.ac.at/4755)
- An ICAD 2015 follow-up found the sonification effective but aesthetics not rated highly. — [Vienna eprint 4395](https://eprints.cs.univie.ac.at/4395)
- A 2014 system ran a process-data-driven soundscape as a secondary task monitor. — [TUM portal](https://portal.fis.tum.de/de/publications/a-sonification-system-for-process-monitoring-as-secondary-task/)
- A 2020 Personal and Ubiquitous Computing paper presents sonifications for a 3D printer and punching machine; phases of the punching process were distinguishable algorithmically with probability above 94%. — [Springer](https://link.springer.com/article/10.1007/s00779-020-01394-3)
- Rönnberg et al. (ISon 2019) pilot on musical elements and stereo audio for dynamic-process sonification. — [ISon 2019 PDF](https://www.itn.liu.se/~nikro27/tnm113-2023/la4/ISon2019-01-Ronnberg.pdf)
- Operators can also miss auditory alerts (inattentional deafness). — [Cognitive Research 2016](https://cognitiveresearchjournal.springeropen.com/articles/10.1186/s41235-016-0033-4)

### Inferences
- A continuous ambient soundscape summarising the whole fleet (e.g. activity density) is the best-supported audio idea; discrete earcons for "needs human" are common sense but I have no direct evidence. Audio can carry aggregate state at 500 agents where individual icons cannot.
- Audio fails in shared offices, and the sample (18) is small.

### Gaps
- Sonified program execution studies, auditory icons/earcons evidence, haptics, ambient displays and menu-bar status indicators: not retrieved.

---

## 8. Provenance and review (visual diffs, history trees, replay)

### Takeaway
I found almost nothing citable on visual diffs at scale, history trees or provenance graphs in this session. Langfuse's trace and graph are the closest available examples. This is the weakest-covered area.

### Cited Findings
- Langfuse timeline/graph/tree views record and replay what a run did (see section 2). — [Langfuse docs](https://langfuse.com/docs/observability/features/agent-graphs)
- Animation is worse than static views for analysis (Robertson 2008), which cautions against video-style replay as the main review mechanism. — [Microsoft Research](https://www.microsoft.com/en-us/research/?p=145396)
- Change-log tables as a "second chance" aid (CHEX) apply to review of what changed. — [Cognitive Research 2016](https://cognitiveresearchjournal.springeropen.com/articles/10.1186/s41235-016-0033-4)

### Inferences
- Review of many agents' output needs aggregation (changed files heat map, grouped hunks, summaries), with a per-agent drill-down; the review step may be the bottleneck, not the monitoring (inference only).

### Gaps
- No sources on visual diff scaling, history trees, provenance graphs from visual analytics, summarised change views, or agent video replays.

---

## 9. Per-technique weaknesses and the item count where each stops working

### Takeaway
No source measured item-count limits for these techniques in agent supervision. The table below is my judgement built from the findings above and labelled as such; "evidence" refers to what I found.

### Cited Findings
- Hue: rule of thumb 6-12 bins ([Munzner slides](https://cs.ubc.ca/~tmm/talks/vad/VAD-color.pdf)).
- Small multiples: tested at 16 items on a phone ([Brehmer 2019](https://arxiv.org/abs/1907.03919v1)).
- Gantt: clutters as schedule grows; aggregate ([LiveGantt](https://idclab.skku.edu/assets/LiveGantt.pdf)).
- SeeSoft: about 50,000 lines in one view ([UW slide](https://courses.cs.washington.edu/courses/csep503/01wi/lectures/class7/tsld056.htm)).
- Data Mountain: retrieval from 100 pages ([Cockburn CHI 2002](https://courses.washington.edu/hcde511/a14/readings/cockburn-chi02.pdf)).
- Grok Build dashboard: eight agents on a screen ([Dev.to](https://dev.to/akaranjkar08/grok-build-agent-dashboard-run-8-parallel-coding-agents-from-one-screen-32bf), vendor-style blog, unverified).
- Claude Code Agent View: comfortable at about 4-6 sessions, a hardware statement ([MindStudio, 2026-05-13](https://www.mindstudio.ai/blog/claude-code-agent-view-manage-multiple-agents)).
- Continuous sonification: tested with 18 participants ([Bielefeld](https://pub.uni-bielefeld.de/record/2904376)).

### Inferences
Judgements, not measured (5 / 50 / 500 agents):

| Technique | What it encodes | Evidence | 5 | 50 | 500 | Main weakness |
|---|---|---|---|---|---|---|
| Status list sorted by urgency | State, last action | Product use only, no study | good | good | fair, needs filter | Loses spatial relation |
| Card grid / small multiples | Per-agent state and sparkline | Small multiples beat animation for analysis (2008) | good | fair | poor, scroll or aggregate | Change blindness; one card each |
| Hue state coding | Few states | Perception literature | good | good if states few | fine for state, not identity | 6-12 bins; colour-blind issues |
| Swimlane / Gantt timeline | When, how long | Little study; clutter documented | good | fair | needs aggregation | Lane count bounded by height |
| Trace waterfall / flame graph | One run's internals | Standard in tools | good | per run only | aggregate only | Not a fleet view |
| DAG / graph | Dependencies | Langfuse uses two modes | good | fair | poor | Edge crossings |
| Treemap / code city / file heat map | Where changes land | CodeCity experiment, 41 people, static | good | good | good with zoom | Layout stability under change |
| Canvas | Free spatial grouping | Data Mountain, Code Bubbles | good | fair | poor without grouping and minimap | Manual layout upkeep |
| Control groups and hotkeys | Fast addressing | Expert RTS players use hotkeys | good | good | good | Needs learning |
| Ambient sound | Aggregate activity | One 18-person study | good | good | good as aggregate | Offices, fatigue |
| Event log / "needs me" queue | Discrete events | CHEX design; change blindness evidence | good | good | good | Alert overload |

- Cross-cutting: the techniques that survive to 500 either aggregate (heat maps, density, sound, counts) or filter (a "needs me" queue). Techniques that give each agent its own mark (cards, lanes, nodes) stop working in the tens.
- A multi-level design (aggregate overview, filtered list, per-agent trace and diff) follows Shneiderman's mantra and the Cockburn trichotomy.

### Gaps
- All item-count thresholds in the table are my judgements; none comes from a measurement of agents.
- Items I could not cover at all in this session: Dwarf Fortress; Kubernetes tools; CI views; activity heat maps; haptics; Muse; tldraw; Miro; Figma; agent canvases from 2025-2026; AgentOps and LangSmith.
