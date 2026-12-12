# Prior art for supervising many semi-autonomous units: strategy and colony games, and operations displays

Compiled 2026-12-03. Scope: (1) interfaces of strategy, factory and colony-management video games; (2) operations displays for machine fleets, network and security operations centres, mission control, and air traffic control. Feeds a design discussion about one person supervising many parallel AI software agents in a code editor.

Reading notes for the report writer:
- "Verified" below means I read the source text itself in this session. "Unverified" means I have only a search-result summary, a secondary account, or a title/abstract. Those are marked inline.
- The Mackay paper was read from an archived copy of the author's own PDF on the Wayback Machine (an Aarhus-affiliation preprint of the TOCHI article). The published TOCHI 6(4) text (Dec 1999, pp. 311-340) may differ in wording and figures. Mackay's own site was returning 503 during this session.
- Most game-interface claims rest on wikis, vendor guides and blogs, not studies. I say so where it matters. The strongest quantitative evidence on game interfaces is two StarCraft 2 telemetry studies (Thompson et al. 2013; Huang et al. 2017).
- The last section ("Where each device stops working, and what replaces it") is mostly my inference. Almost no source gives a unit count at which a device breaks. Where a number exists, it is cited.

---

## 1. Real-time strategy interfaces: minimap and pings, control groups, idle-worker alerts, spoken alerts, strategic zoom, attention as the scarce resource

### Takeaway
RTS interfaces are a stack of attention-routing devices: a persistent overview (minimap), event-triggered jump keys (last-alert key, idle-worker key), numbered hotkey groups that make a set of units addressable with one keystroke, and spoken or flashing alerts. The only quantitative evidence is StarCraft 2 telemetry, which shows hotkey use rising with skill, and a small body of designer opinion. Studies of whether an individual device (minimap ping, spoken alert, idle button) improves outcomes were not found.

### Cited Findings

**Control groups and hotkeys**
- StarCraft (Brood War era) guide: a control group holds a building, add-on, or up to 12 units, bound to a number key 0-9 with Ctrl; pressing the number twice centres the screen on the group. The page is undated (original game 1998). — [classic.battle.net StarCraft strategy guide](https://classic.battle.net/scc/GS/control.shtml)
- Same guide: double-clicking a unit selects all units of the same type on screen, capped at 12. — [classic.battle.net](https://classic.battle.net/scc/GS/control.shtml)
- Thompson et al. (PLoS ONE, 2013) analysed telemetry from 3,360 StarCraft 2 players across seven leagues (Bronze to Professional). Hotkey selects and assignments were weak-to-moderate predictors of league at low skill and "very strong" predictors in the Diamond-versus-Professional classifier (ranked third and second). In the Bronze-versus-Professional classifier, Hotkey Selects were the second most important predictor. — [Thompson et al., PMC3776738](https://pmc.ncbi.nlm.nih.gov/articles/PMC3776738)
- Same study: the authors read the rising importance of hotkeys, and the compression of cognitive-motor measures, as consistent with automaticity freeing cognitive resources for other skills. They caution that professionals' hotkey use may also reflect deliberate practice, and that the study is correlational (league is the skill measure). Mean APM in the sample was 117 (SD 52). — [Thompson et al., PMC3776738](https://pmc.ncbi.nlm.nih.gov/articles/PMC3776738)
- Same study defines a "perception action cycle" (a fixation-like screen position with at least one action). These cycles cover about 87% of game time, i.e. play is mostly a sequence of look-then-act episodes, each tied to a screen location. — [Thompson et al., PMC3776738](https://pmc.ncbi.nlm.nih.gov/articles/PMC3776738)
- Huang et al. (Topics in Cognitive Science 9, 2017): skilled StarCraft 2 players "can simultaneously control hundreds of units in time-pressured situations" using the number-key row. Players at all leagues re-select unit groups at very high rates even in the first minute when there is nothing to do ("spam"). Lower-league players use groups more than three times as often in the first 120 seconds as later in the game; experts keep a near-identical rate throughout. The authors read this as warm-up or habit, and lower-league players as unable to sustain the rate "as their attention is taxed". Sample: StarCraft 2 replay data (large, league-stratified). — [Huang et al. 2017](https://jeffhuang.com/papers/MasterMaker_TOPICS17.pdf)
- Huang et al.'s interview quote: "The worst thing you can do is just to sit and watch your base with 0 [actions] when nothing is needed to be done." Players describe cycling through groups (bases, armies, scouts) as a check-in ritual. — [Huang et al. 2017](https://jeffhuang.com/papers/MasterMaker_TOPICS17.pdf)
- Game Developer, Josh Bycer (24 Mar 2015, a community blog post, so opinion): an RTS user interface must show micro and macro layers together; the information pane at the bottom of the screen became a standard for RTS design "for the better part of the last decade"; spreading commands over three screen regions (Planetary Annihilation) "requires you to split your attention more". He lists "set control groups" and "attack-move" among must-have hotkeys, and says every hotkey action should also be reachable visually, as a fallback under pressure and for learning. — [Bycer 2015](https://www.gamedeveloper.com/design/ui-strategy-game-design-dos-and-don-ts)

**Idle-worker button, alert jump, minimap**
- StarCraft 2 official guide: an icon above the minimap counts idle workers (workers not gathering, building or moving); clicking it or pressing F1 selects and cycles through them; Ctrl+F1 selects all; the icon clears only when the workers are given work. Backspace cycles through headquarters. The Space bar centres the screen on the location of the last unit transmission ("We're under attack!", "Building complete"). — [Blizzard StarCraft II game guide, special controls](https://news.blizzard.com/en-us/article/4552955/game-guide-special-control)
- The same Space-bar "last transmission" key and spoken lines ("We're under attack!", "Building complete") are documented for the original StarCraft. The guide calls it very handy "in the case of a unit being completed". — [classic.battle.net](https://classic.battle.net/scc/GS/control.shtml)
- Bycer (2015): "Elements like idle workers, unit attacks, and building completion should have some visual mention on the UI… Important events should never just happen off screen without the player realizing it, there has to be some notification." — [Bycer 2015](https://www.gamedeveloper.com/design/ui-strategy-game-design-dos-and-don-ts)
- Age of Empires players complain that the minimap attack marker "is just not noticeable" and ask for a StarCraft 2 or Command & Conquer style signal. A forum thread is anecdote, not evidence. — [AoE forum thread](https://forums.ageofempires.com/t/where-am-i-being-attacked/67923)

**Attention as the scarce resource; macro as busywork**
- Bycer (21 May 2010, blog): macro tasks (rally points, production, worker management) forced the player to "flick your view back to base" to confirm workers are gathering. He argues the interface should absorb this as "a design problem" and praises Rise of Nations (fixed worker counts), Sins of a Solar Empire (automatic gatherer creation, production from a zoomed-out view) and Company of Heroes (resource points that trickle income). He criticises Supreme Commander 1 for excess macro, and Red Alert 3 for mid-fight abilities that are too micro-heavy. — [Bycer 2010](https://www.gamedeveloper.com/design/wanted-real-time-secretary)
- A Team Liquid community blog argues that StarCraft 2 harassment units work because they "directly attack your attention and APM", i.e. attention is the contested resource. Unverified: I saw only a search summary of this post, and its author and date are not confirmed. — [Team Liquid blog](https://tl.net/blogs/507465-attention-and-apm-are-limited-resources)
- Wikipedia's article on micromanagement says it can divert attention from grand strategy by overloading the player with mechanical work. This is a secondary, general-reference statement. — [Wikipedia: Micromanagement (gameplay)](https://Www.wikipedia.org/wiki/Micromanagement_(gameplay))

**Strategic zoom (Supreme Commander, 2007)**
- Chris Taylor (Gas Powered Games) described the strategic zoom as the key design element: smooth zoom from one unit to a full-map view where units become icons, combined with big maps, "allowed for more actual strategy". One preview gives a scale rationale: top-tier units are about a hundred times the size of a basic bot, so no single zoom level suits all. Unverified in detail: I have preview-era summaries, not the interviews. Whether Total Annihilation (1997) had any zoom was not established. — [GameSpot Q&A](https://www.gamespot.com/articles/supreme-commander-updated-qanda-army-size-strategic-view-and-nuclear-warfare/1100-6164174/); [PC Gamer, making of Supreme Commander](https://www.pcgamer.com/au/the-making-of-supreme-commander)

**Training and attention (weak evidence)**
- A 2021 study (J. Cognitive Enhancement, authorship attribution unconfirmed) reports that about thirty hours of StarCraft 2 training improved perceptual and attentional ability but not executive function. Unverified: abstract-level only. — [Springer, s41465-021-00211-w](https://link.springer.com/10.1007/s41465-021-00211-w)

### Inferences
- The consistent RTS pattern is "overview always visible, event jumps you to the place, a single key addresses a set". The idle-worker counter is an exception list whose item count is the severity cue: it appears only when a unit has no work and disappears when it is given work. That maps directly onto an "agents waiting for me" counter.
- The Space-bar "last alert" key is a one-key attention stack of depth one. Nothing found tests whether depth one is enough.
- Control groups let a person address a set without looking at it. Huang's finding that experts keep checking groups when nothing is happening suggests that supervisors need a cheap polling action, not only push alerts.
- Thompson's 87% figure suggests supervision is a series of discrete look-then-act episodes. An interface for agents may do better with episodic jumps (go to next agent needing input) than with a continuous display to be watched.

### Gaps
- No study found on minimap pings, spoken alert effectiveness, selection-panel portraits or health bars, rally points, production queues, or "jump to last alert" in isolation. These are popular and well-documented as features, but evidence of effect is absent from what I found.
- No GDC talk or postmortem text on alerts or minimap design was retrieved. I could not confirm the origin of the spoken "your base is under attack" line in any one game; the StarCraft "We're under attack!" transmission is documented, but Command & Conquer's and Total Annihilation's equivalents are not.
- Supreme Commander and Total Annihilation sources are previews and interviews summarised by search, not primary design documents.

---

## 2. Factory and colony games: alert lists, work-priority grid, overlays, statistics, bottleneck indicators, pause, blueprints

### Takeaway
Factory and colony games solve the same supervision problem with persistent per-entity status icons plus a short-lived global alert list that jumps to the location; they recolour the map by one variable (overlays) to find problems; and they give intent to many workers through a standing priority grid or through copyable designs (blueprints). Designers' public statements about why are thin; most evidence is documentation and changelogs. Player-made mods for the work grid show demand for finer control.

### Cited Findings

**Alert lists with severity and jump-to-location (Factorio)**
- Factorio has two layers. Alerts: displayed to the right of the quickbar, some play a sound, each lasts 5-30 seconds by type (for example train out of fuel 5 s, entities under attack 10 s, entities destroyed 30 s). Clicking an alert shows the position in remote view; hovering enlarges the alert icons on the map and shows arrows at the screen edge pointing to the cause. Warning icons: drawn on the entity itself and last until its status changes (missing ammunition, missing fuel, low power, train has no path, destination full). Alert types can be toggled or muted from a button above the minimap. — [Factorio wiki: Alerts](https://wiki.factorio.com/Alerts) (wiki page last edited September 2026)
- Version 2.0.7 turned the "turrets shooting" alert off by default and added a list of recent alerts. Version 2.1.7 added a GUI for configuring alerts. — [Factorio wiki: Alerts, history](https://wiki.factorio.com/Alerts)
- Friday Facts #400 (1 March 2024) redesigned alerts for Space Age: clicking an alert slot opens an Alerts Overview grouped by planet with jump-to-location and a pin button, because opening the map on a random planet "isn't that useful. You might not care about some wall damage on Nauvis, but your Space platform being smashed apart is quite a different story." Alerts remain segregated by category. — [Factorio FFF #400](https://direct.factorio.com/blog/post/fff-400)
- Friday Facts #380 (13 Oct 2023) states the goal that remote view can do "everything you can do locally" (including marking entities for deconstruction remotely). — [Factorio FFF #380](https://direct.factorio.com/blog/post/fff-380)

**Bottleneck indicators (Factorio)**
- Friday Facts #361 (9 Oct 2020): train stop limit. Trains skip full stations of the same name; if all are full they wait and show a "Destination full" warning; reservations count trains en route; limit can be driven by the circuit network. Forum replies note it lacks round-robin distribution (player opinion). — [Factorio FFF #361](https://direct.factorio.com/blog/post/fff-361)
- Factorio's production statistics graphs and the built-in per-entity "no power / no input" icons are part of the game but I did not retrieve a developer source on their design. Unverified.

**Work-priority grid (RimWorld)**
- RimWorld's Work tab is a grid: colonists as rows, work types as columns. In "manual priorities" mode each cell takes 1 (highest) to 4 (lowest) or blank (never). All available work of one priority is done before the next; ties break left to right. In standard mode a check mark means "assigned" and leftmost columns rank higher. — [RimWorld wiki: Work](https://rimworldwiki.com/wiki/Work)
- Direct orders override the grid: select a colonist, right-click a target, choose an action; Shift chains queued jobs, which show in the inspect pane. Colonists also batch cleaning and harvesting. — [RimWorld wiki: Work](https://rimworldwiki.com/wiki/Work)
- Player response: the WorkTab mod lets players set priorities per individual task within a work type; PriorityMaster offers priorities up to 99. These show unmet demand for finer or hierarchical control. A PC Gamer guide calls the interface "serviceable" but "opaque and byzantine" in places. Forum players recommend setting everything to 2 and the colonist's top task to 1. — [WorkTab mod](https://github.com/MrClon/WorkTab); [PC Gamer RimWorld guide](https://pcgamer.com/rimworld-guide); [Steam discussion summary via search, unverified]
- I found no primary statement from Tynan Sylvester on the work grid's design rationale. A game-developer interview reportedly has him treating player attention and learning as "precious, limited resources", making attention-heavy mechanics optional, situational or gradual. Unverified: search summary only. — [Game Developer: RimWorld and the Dwarf Fortress formula](https://gamedeveloper.com/design/how-i-rimworld-i-fleshes-out-the-i-dwarf-fortress-i-formula)

**Overlays / map modes that recolour the world by one variable**
- Oxygen Not Included: overlays include oxygen (F1), power (F2), temperature (F3), plus decor, materials, ventilation, rooms and others; one guide counts 11 filters. — [ONI wiki: Overlays](https://oxygennotincluded.wiki.gg/wiki/Overlays); [GamePressure ONI guide](https://www.gamepressure.com/oxygen-not-included/tabsoverlays/z59cfc)
- Cities: Skylines: a developer diary says the original game has 19 info views in three categories (city services such as electricity and fire safety, among others). Unverified: from a search summary of the forum post. — [Paradox Cities: Skylines dev diary 9](https://admin-forum.paradoxplaza.com/forum/developer-diary/cities-skylines-dev-diary-9-info-views.833752/post-18849702)
- Datadog's host map is the same device for machines (see section 4).

**Interface criticism of colony games**
- Kotaku's Dwarf Fortress review: "No one with any experience in user interface design would design their UI this way" (screenshot caption). — [Kotaku review](https://kotaku.com/dwarf-fortress-the-kotaku-review-1834600921)
- Dwarf Fortress's own developer log (2017) lists "display cancellation spam" (repeated job-cancel messages) as an open issue; the 2026 changelog (53.14, 20 May 2026) raised the cap on saved announcements and made sparring announcements the first to be removed. These show the announcement log is a long-running noise problem. — [Bay 12 dev log 2017](https://www.bay12games.com/dwarves/dev_2017.html); [Dwarf Fortress news and release notes, as summarised by search]

**Pause and time controls; blueprints**
- Not retrieved: no source on pause-and-issue-orders, speed controls, or blueprint books as designer intent. Factorio's copy-paste of production lines "with minimal direct intervention" is described by a fan analysis only. — [Genre analysis: factory builders, a community design document](https://leafwing-studios.github.io/Emergence/high-level/genre-analysis.html)

### Inferences
- Factorio's two-layer model (persistent icon on the thing; transient alert in a list, auto-expiring in 5-30 s) is the clearest design for "do not make me answer every message". The expiry timers mean the alert list needs no dismissal action. The FFF #400 redesign shows that a flat jump list fails once the world has several unequal places; grouping by place and a pin button were added.
- The RimWorld grid is a standing-order matrix: instead of commanding workers, the player sets a priority per (worker, kind of work) and lets the simulation resolve conflicts. Shift-queued direct orders are the escape hatch. Its limits are visible in the mods: with more than a handful of colonists, cell-by-cell editing is the pain point.
- Overlays answer "where is the problem for variable X?" without reading per-unit state. For agents, the analogue is recolouring the whole set by one variable (waiting for me, tokens used, files touched, test status).

### Gaps
- No sources on blueprints, pause/time controls, Factorio production statistics, or Cities: Skylines/ONI alert design from the developers themselves.
- No study on whether alert lists or overlays improve play outcomes.
- ONI and Cities: Skylines details rest on wikis and search summaries; Paradox and wiki.gg pages blocked automated fetching.

---

## 3. Managing by exception, automation of routine orders, and the shift from controlling units to designing systems

### Takeaway
Designers and commentators agree that routine orders should be automated and that the interface should surface exceptions. The explicit "design systems rather than control units" framing appears in factory games; in RTS writing it appears as the macro-versus-micro complaint. Evidence is opinion and one interview about drop-off. No study measured where the crossover happens.

### Cited Findings
- Bycer (2010) wants a base that, once built, "mostly runs itself" with player intervention for attacks or new construction, and calls macro busywork "a design problem, not a technical problem". He acknowledges StarCraft 2's hardcore audience accepts the macro load. — [Bycer 2010](https://www.gamedeveloper.com/design/wanted-real-time-secretary)
- Satisfactory's game director Mark Hofma (Edge, April 2022, via a search summary) says constant rebuilding and re-optimising is the "main drop-off reason" for new players, and that Factorio was "the main inspiration". Unverified: I did not read the Edge article. — [Edge magazine, "Automatic for the people"](https://pocketmags.com/nl/edge-magazine/april-2022/articles/automatic-for-the-people)
- A genre analysis document lists "helpful innovations vs trivializing the game" as a tension in factory builders: automation features that remove the player's work reduce the game. Community document, not a studio statement. — [Emergence genre analysis](https://leafwing-studios.github.io/Emergence/high-level/genre-analysis.html)
- Factorio design logic as described by one fan analysis: the first science packs are just annoying enough to craft by hand that automation "begins to feel not just helpful, but necessary". Opinion piece. — [search summary of a Factorio automation analysis, unverified]
- StarCraft 2 players' own behaviour: top players keep polling idle systems (Huang et al., above), so automation of routine macro has not displaced checking in competitive play. — [Huang et al. 2017](https://jeffhuang.com/papers/MasterMaker_TOPICS17.pdf)
- In air traffic control (section 6), controllers resisted tools that removed the habitual, sequential strip-and-radar check, fearing it would make quiet periods boring and attention would lapse: this is a human-factors statement of the "automation removes vigilance" risk. — [Mackay, "Is paper safer?"](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)

### Inferences
- The designers' consensus is that the player's time is best spent on decisions that change the system, and that a good interface converts a stream of unit-level events into a short list of exceptions. Where games differ is who owns the rule that decides what is an exception (the game designer in RTS; the player in Factorio circuit networks and RimWorld priorities).
- The ATC finding is a counterweight: removing routine checks can cause inattention. A supervisor of agents may need a deliberate "sweep" ritual even when everything is green.

### Gaps
- No primary designer statement (GDC talk, postmortem) on the "stop controlling units, start designing systems" transition was retrieved. Searching for one returned reviews and blogs only.
- No evidence on the unit count at which players switch strategy from direct control to automation.

---

## 4. Operations dashboards for many machines

### Takeaway
Fleet displays use a few repeatable devices: a grid or honeycomb with colour by one metric, grouped and filterable; per-service golden-signal panels (RED, USE, four golden signals); state-over-time bands; and alerting on symptoms and error-budget burn rather than causes. The best evidence is Google's SRE writing on alert load (target of two incidents per 12-hour shift) and SOC survey research on false-positive rates; evidence for dashboard layouts is mostly authoritative opinion (Few, Gregg, Wilkie).

### Cited Findings

**Host maps and grids**
- Datadog host map: objects (host, pod, container, cluster) are drawn as coloured shapes. "Fill by" defaults to CPU usage on a green (0%) to orange (100%) scale and can be changed to memory, error logs, etc.; "Size by" sets a second metric; "Group by" arranges objects spatially by tags (example: availability zone then instance type, repeated groups allowed); "Filter" restricts the set (for example to production); main and secondary resources can be nested (for example pods inside hosts). — [Datadog Host Map docs](https://docs.datadoghq.com/infrastructure/hostmap/)
- Grafana state timeline: horizontal bands per series, coloured by discrete state (LOW, NORMAL, HIGH, CRITICAL), with band length showing the duration of the state; status history is the periodic-sample version. — [Grafana state timeline docs](https://grafana.com/docs/grafana/latest/panels-visualizations/visualizations/state-timeline/); [status history docs](https://grafana.com/docs/grafana/latest/panels-visualizations/visualizations/status-history/)
- k9s (terminal Kubernetes UI) exposes `:pulses` (overview of cluster counters), `:xray` (tree of dependent resources for a given resource type) and `:popeye` (lint report) views, alongside list views with per-row status colours. I read the command table in its README; I found no usability evidence for any of them. Lens (desktop Kubernetes IDE) was not retrieved. — [k9s README](https://raw.githubusercontent.com/derailed/k9s/master/README.md)

**Methods that decide what to show**
- USE method (Brendan Gregg): "For every resource, check utilization, saturation, and errors," intended to be used early in a performance investigation to find systemic bottlenecks; it begins with questions rather than with whatever metrics exist. — [Gregg, USE method](https://www.brendangregg.com/usemethod.html)
- RED method (Tom Wilkie, Grafana Labs; Grafana blog, 2 Aug 2018): for every service monitor Rate, Errors, Duration; the stated rationale is a consistent view across services that lets teams "put people on call for code they didn't write" and a proxy for how happy customers will be. USE applies to hardware, RED to services. — [Grafana blog, RED method](https://grafana.com/blog/2018/08/02/the-red-method-how-to-instrument-your-services/)
- Google SRE book (2016), chapter 6: the four golden signals are latency, traffic, errors, saturation; "it's better to spend much more effort on catching symptoms than causes"; dashboards "should answer basic questions about your service"; signals collected but neither on a dashboard nor used by an alert "are candidates for removal". — [SRE book ch. 6](https://sre.google/sre-book/monitoring-distributed-systems/)

**Alert load, fatigue and numbers**
- Google SRE book: "Paging a human is a quite expensive use of an employee's time." "Every time the pager goes off, I should be able to react with a sense of urgency." The Bigtable team disabled email alerts "as there were so many that spending time diagnosing them was infeasible." — [SRE book ch. 6](https://sre.google/sre-book/monitoring-distributed-systems/)
- SRE Workbook (2018), on-call chapter: target a maximum of two incidents per 12-hour on-call shift (an incident being one problem regardless of how many alerts it fires); "a page costs on average 4 working hours to properly handle"; keep at least 50% of time for project work; a low signal-to-noise ratio "raises the risk for on-call engineers to develop alert fatigue"; use a 21-day trailing average of pager load for review; a reader's example of "about a hundred" pages per 24-hour shift is described as a problem. — [SRE Workbook, On-Call](https://sre.google/workbook/on-call/)
- SRE Workbook, alerting on SLOs: burn rate is how fast the service consumes error budget relative to the SLO. For a 99.9% SLO the recommended multiwindow, multi-burn-rate alerts are: page at 14.4x burn over 1 hour (short window 5 min, 2% of the 30-day budget), page at 6x over 6 hours (30 min, 5%), ticket at 1x over 3 days (6 hours, 10%). The short window is about one-twelfth of the long window and confirms the problem is still occurring. Earlier single-threshold approaches had low precision, poor reset time or low recall. — [SRE Workbook, Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)
- Jamie Wilkinson (Google), "SLO Burn", LISA18, 29 Oct 2018: alerts designed for an earlier system can "gradually overwhelm" a team and burn it out; alert on symptoms against an SLO and its complement, the error budget. — [USENIX LISA18](https://www.usenix.org/conference/lisa18/presentation/wilkinson)
- Industrial alarm standard EEMUA 191 (guideline, not mandatory): long-term average under about one alarm per 10 minutes in steady state; "manageable" band cited as 1-2 per 10 minutes per operator; fewer than ten alarms in the first 10 minutes of a major upset. Secondary sources conflict slightly (one paper says one per five minutes; I treat that as unverified). Related standards: ISA-18.2, API 1167, NAMUR NA 102. — [automation.com on EEMUA 191](https://www.automation.com/article/eemua-191-implications-of-revision-3-on-kpis); [Wikipedia: Alarm management](https://en.wikipedia.org/wiki/Alarm_management)
- PagerDuty's alert-fatigue page makes a vendor claim that its event intelligence can filter "up to 98%" of noise. This is marketing, not a survey result. I found no alert-fatigue percentage in PagerDuty's State of Digital Operations reports. — [PagerDuty alert fatigue page](https://pagerduty.com/resources/digital-operations/learn/alert-fatigue/)
- A 2026 survey of 1,039 SRE, DevOps and IT operations practitioners (NeuBird AI, a vendor, reported by Carrier Management on 8 Apr 2026) found 57% say fewer than 30% of alerts are actionable. Vendor survey; unverified methodology. — [Carrier Management](https://www.carriermanagement.com/news/2026/04/08/286535.htm)

**Dashboard design guidance and criticism**
- Stephen Few defines an information dashboard as a "single-screen display of the most important information people need to do a job, presented in a way that allows them to monitor what's going on in an instant" (*Information Dashboard Design*, 2006; quoted in a 2007 review). His reasoning for one screen is short-term memory limits (secondary summary). — [UXmatters review, April 2007](https://www.uxmatters.com/mt/archives/2007/04/book-review-information-dashboard-design.php)
- Few's thirteen pitfalls (2006 article, later chapter 3) include exceeding a single screen, inadequate context, excessive detail or precision, deficient measures, inappropriate display media, inaccurately encoded quantitative data, poor layout, failing to highlight key data, clutter and misused colour. Gauges, meters and traffic lights get particular criticism. Few also says a dashboard is not for exploration or analysis. — [UXmatters review](https://www.uxmatters.com/mt/archives/2007/04/book-review-information-dashboard-design.php); [2006 pitfalls article, Scribd copy, unverified]
- Critics of "single pane of glass": it is called "one of the most overused promises in IT vendor marketing" (Betsol) and Anti-Pattern #1 "Tool Obsession" in *Practical Monitoring* (2017); packing everything onto one dashboard yields "a lot of tiny graphs all mashed together", "a recipe for being completely ignored" (Medium post by Jamie Allen). Several critics sell alternatives. All are practitioner or vendor opinion. — [Checkly](https://www.checklyhq.com/blog/broken-windows-why-the-single-pane-of-glass-is-imp/); [Practical Monitoring ch. 1](https://www.safaribooksonline.com/library/view/practical-monitoring/9781491957349/ch01.html); [Medium](https://medium.com/site-reliability-engineering-leadership/the-single-pain-of-glass-6e42930e966)

### Inferences
- Most fleet displays encode one variable per glance (colour by metric, size by a second, group by tag). That is a good fit for "colour agents by one variable" but only for homogeneous units. Agents with distinct tasks are not interchangeable the way hosts are.
- Google's numbers are about humans being interrupted: two incidents per 12 hours, roughly four working hours per page. If an agent supervisor treats every agent stop as a page, the same arithmetic applies; the SRE remedy (alert on user-visible symptoms, route the rest to a ticket queue) corresponds to batching agent questions rather than interrupting.
- Burn-rate alerts are a worked example of "page only when the budget is going fast enough to matter". The agent analogue might be alerts on budget exhaustion (time, tokens) rather than on each failed step.

### Gaps
- No study found that tests host maps, status grids, or k9s views against alternatives. Their adoption is not evidence of effectiveness.
- No usable percentage from PagerDuty reports; no primary source for the often-quoted "pages per shift" numbers beyond Google's Workbook.
- Lens documentation not retrieved.
- Few's own text was not available; I relied on a 2007 review and secondary summaries.

---

## 5. Network and security operations centres, and mission control: wall displays, role consoles, shift handover

### Takeaway
Ethnographic work (Heath and Luff, Luff et al., Patterson and Woods) describes control rooms as places where awareness is built from overheard talk, glances and handover practices, not mainly from the big screens. Evidence about what large shared displays are used for is thin: vendor documents say "common operational picture"; I found no independent study quantifying wall-display use. SOC research documents alert overload and analyst burnout.

### Cited Findings

**Security operations centres**
- Alahmadi, Axon and Martinovic (USENIX Security 2022), "99% False Positives": a survey of 20 practitioners and a qualitative study of 21 practitioners from seven SOCs. Tools produce high false-positive rates that need manual validation; most alarms come from benign triggers (true detections of legitimate activity); the term "false positive" is vague. The authors recommend interpretable alarms that allow prompt reaction. The "99%" in the title is a quotation from participants, not a measured rate; I could not confirm how it was derived. — [USENIX Security 2022](https://usenix.org/conference/usenixsecurity22/presentation/alahmadi)
- Sundaramurthy et al. (SOUPS 2015): a six-month anthropological study of one corporate SOC, checked against fieldnotes from a university SOC, identified factors behind analyst burnout; a later thesis frames the root cause as mismanaged human capital in a loop among skills, empowerment, creativity and growth. Durations reported across the group's papers differ (six months, four years, 3.5 years); treat as unverified. — [SOUPS 2015](https://www.usenix.org/conference/soups2015/proceedings/presentation/sundaramurthy)

**Wall displays: what is claimed, what is shown**
- Vendor material (Barco, 2022; Samsung, 2021-22; LG): a wall provides a "common operational picture" for a group of operators, and the need grows with the size of operations; some smaller control rooms work without one. This is marketing; none of it tests use. — [Barco on NOC/SOC video walls](https://www.barco.com/de/news/news-insights/2022-06-23-noc-soc-video-wall-how-to-choose)
- Woźniak et al. (CSCW 2017 Companion poster, 4 pages) observed public transport control rooms: staff assemble one picture from several separate systems (real-time timetable, track and train management, passenger signage), switch between preset screen configurations by task, take emergency phone calls, and monitor social media and the transport app. I did not read the full text (the PDF would not convert); description is from a search summary. — [Woźniak et al., 2017](https://www.medien.ifi.lmu.de/pubdb/publications/pub/wozniak2017understandingwork/wozniak2017understandingwork.pdf)

**Control-room ethnography**
- Heath and Luff (1992), "Collaboration and control: crisis management and multimedia technology in London Underground Line Control Rooms", Computer Supported Cooperative Work 1: 69-94: ethnography of the Bakerloo line control room, focused on the pairing of controller and divisional information assistant. Mackay (below) cites this work for peripheral awareness through overhearing. I did not read the original. — [EUSSET record](https://dl.eusset.eu/items/df363b28-ff06-4f26-b93d-77c87412b5f2/full)
- Luff, Heath and Jirotka (2000), "Surveying the scene: technologies for everyday awareness and monitoring in control rooms", Interacting with Computers 13(2): 193-228: analyses awareness and monitoring practices to inform new systems. Abstract only. — [Oxford record](https://www.cs.ox.ac.uk/publications/publication2453-abstract.html)

**Mission control and shift handover**
- Patterson and Woods (2001), "Shift changes, updates, and the on-call architecture in space shuttle mission control", CSCW: observed 16 handovers at NASA Johnson Space Center during STS-76; missing updates leave flight controllers vulnerable to being unprepared; handover updates covered events, ongoing activities, analysis results and plan changes. Abstract and a 1997 HFES summary only. — [EUSSET record](https://dl.eusset.eu/items/d30a8d11-a1e1-477b-bb61-8366f99f7862/full)
- Same line of work: Patterson, Watts-Perotti and Woods (1999), "Voice loops as coordination aids in space shuttle mission control", exists; I confirmed the title, not the findings. — [search result, EUSSET listing above]
- ATC handover (Mackay and Potthast; section 6): relieving controllers physically touch and rearrange strips to take in the situation; relief radar controllers rarely take more than a minute at a position, and the previous controller stays nearby about five minutes. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf); [Potthast 2008](https://eldorado.tu-dortmund.de:443/bitstream/2003/26769/1/potthaststi1vol4no1.pdf)

### Inferences
- Handover in mission control and ATC is built on a physical or verbal catch-up of what happened and what is pending. A supervisor returning to a set of agents after an absence needs the same: an event summary plus a way to re-touch each item. This is my inference.
- Role consoles split the work (radar vs planning controller; flight director vs systems). The ATC case shows that overlap between roles provides cross-checks that single-role designs remove (Mackay). A single supervisor of many agents has no second person; the cross-check would have to be built in some other way.

### Gaps
- No independent empirical study of how large shared wall displays are used in SOCs, NOCs or mission control was found. Search returned only vendor pages. This is a popular device with no evidence behind it in what I retrieved.
- NASA or ESA mission-control papers were not read beyond abstracts and titles.
- No numbers on how many alerts per hour SOC analysts can handle; the EEMUA numbers (section 4) are for process plants.

---

## 6. Air traffic control flight progress strips

### Takeaway
A strip is a small, physical record of one flight that doubles as a handle: controllers place, offset, order, mark and pass strips, and those acts both hold the controller's mental picture and tell colleagues what is going on. Mackay's field study (four months, Paris en route) argues that these affordances are why paper persisted and why replacement systems failed. Electronic systems that auto-arranged strips were ignored (Maastricht), and trials of electronic or absent strips show more head-down time and slower responses, though some experiments found equal performance.

### Cited Findings

**What a strip encodes**
- Wikipedia: a strip contains at least aircraft identification, aircraft type (4-letter ICAO code), assigned level, departure and destination, and a time. Strips sit in holders in vertical stacks called bays; approach and area controllers usually order by level; strips are printed ~30 minutes before the proposed departure or before entering the airspace; the verb "handoff" comes from passing a strip. Wikipedia's page itself is flagged for needing more citations (January 2025). — [Wikipedia: Flight progress strip](https://en.wikipedia.org/wiki/Flight_progress_strip)
- Potthast (STI Studies, July 2008): Karlsruhe strips are 13.5 cm by 2.5 cm, printed about 20 minutes before the aircraft enters the sector; fields include call sign, aircraft type, origin and destination, sector entry/exit times, route points with times, and entry/exit/coordinated altitudes. To coordinate a conflict the controller crosses out an altitude in pencil and writes the agreed one. — [Potthast 2008](https://eldorado.tu-dortmund.de:443/bitstream/2003/26769/1/potthaststi1vol4no1.pdf)
- Mackay (Athis-Mons strip, 1997 print date): fields give flight name and number, radar code, aircraft type, speed, departure and arrival airports, requested and approved level (angle brackets mean approved), next sector, route beacons with estimated times, and sector and print date. Controller marks: circle on destination to find aircraft about to descend into Orly, a slash for an authorised level agreed by the pilot, a downward arrow for descent, underlining each agreed new level as "the legal record of the agreement between the pilot and the controller", a "V" over a beacon for a direct route. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)

**How controllers manipulate strips (Mackay's field study)**
- Method: a four-month ethnographic study of team 9-West at Athis-Mons (Paris en route), following their schedule including nights and weekends, with 60-90 minute video sessions (ten coded in depth, three with all annotated strips copied), plus a comparison of eight control rooms in France and the Netherlands. Mackay's work was sponsored by CENA, the French research centre. Published as ACM TOCHI 6(4), December 1999, pp. 311-340. — [Mackay preprint](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf); [Scilit record](https://scilit.com/publications/0390ccad1ec0e49916d8d50316958e9f)
- Routine check: "Arguably the most important activity that controllers perform is the continual, sequential checking of each aircraft, first on the RADAR and then on the strips", done whether there is one aircraft or two dozen. Controllers feared tools that removed it would make calm periods boring and attention would drop. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Offsetting: strips "can also be offset left or right within the strip holder... to 'highlight' particular aircraft and to provide an abstract model of the traffic. Offsetting strips provides controllers with a very fast method of indicating conflicts or setting reminders; automated versions that require more effort may be less safe as well as less efficient." — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Ordering and handling: picking up a new strip and placing it forces the controller to register the flight; location determines who handles it next; controllers hold a strip in hand as a reminder, periodically reorder strips (giving a sense of "owning" the aircraft), and place conflicting aircraft adjacent or directly across two columns. "It is the act of rearranging the strips, more than the final layout, that is important." Most controllers taking over a position touch each strip and rearrange some. Whoever physically moves a strip is recognised as responsible for that aircraft. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Two hands: the non-dominant hand locates and frames the strip while the dominant hand writes or points; controllers switch to one hand to free the other for the phone. Controllers annotate more in medium traffic than in stressed situations, but keep touching strips in all conditions. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Push and pull of attention: a planning controller keeps a new strip outside the radar controller's visual field if not relevant, moves it into peripheral view if it should be dealt with soon, places it on top of the stripboard if urgent, and rarely inserts it; leaning into the other's personal space signals "immediately". The radar controller may ignore a strip the other deems urgent until ready. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Glanceable load: controllers glance at the quantity of strips and annotations to sense traffic; rerouting around a storm leaves an identifiable pattern of annotations; at Bordeaux controllers say the strip table is "getting yellow" as it fills; tactile counting means student controllers failed to insert a 14th strip into a column holding 13 while seniors never did. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Off-duty team members chat near the working positions while tracking events through peripheral cues, a "consciously-honed skill" that also trains the ability to hold the traffic model while interrupted. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Potthast (2008): at Reims (March 2001) and Karlsruhe (April and October 2001) he observed that controllers use strips to keep each other's activities intelligible without talking: placing a strip slightly on the edge of the rack signals a potential conflict without interrupting the colleague. A favourite quote from controllers: "Thanks to paper strips, control activities are palpable" ("greifbar"). Shifts of 90 minutes are followed by relief; arriving controllers swiftly touch strips one by one, sometimes slightly changing the sort order. Trainers switch off the radar screen as a test and ask for aircraft positions from the strips, a step in the "first release" rite of passage. — [Potthast 2008](https://eldorado.tu-dortmund.de:443/bitstream/2003/26769/1/potthaststi1vol4no1.pdf)

**Why paper persisted (Mackay's argument)**
- Strips are "extremely flexible, take advantage of both visual and tactile memory", are reliable (they do not break down; when the printers fail, controllers hand-write strips), and are used for unplanned cases (parachute jumps, last-minute military changes). Controllers can reject interfaces they dislike: "if there is an accident, computers do not go to jail, controllers do." French controllers refuse to be "input devices" for a system of unknown benefit. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Mackay's recommendation: neither keep paper unchanged nor replace it, but keep the physical strips and make them the interface to the computer ("augmented flight strips"). CHI '98, "Reinventing the Familiar" (Mackay, Fayard, Frobert, Médini), describes the Caméléon prototype and the argument that automation does not require eliminating paper. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf); [CHI 98 paper](https://www.lri.fr/~mackay/pdffiles/CHI98.Reinventing.pdf)
- A critique from inside the argument: Mackay documents that some strip losses happen (a strip stuffed in a pocket, a thrown strip dropped), "extremely rare" because the radar still shows the aircraft. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)

**How electronic strip systems kept or lost those properties**
- Maastricht, said to have abolished paper strips: strips were omitted only in the simplest sectors; controllers "completely ignored the on-screen image of strips" in two days of observation except a student in a qualification test, because "the electronic strips arranged themselves automatically, 'making them useless'". Controllers wrote notes on the backs of old strips; the physical act of writing helped one remember her decisions. At Amsterdam approach, a host said controllers "never write on strips anymore" but 80% of about 50 used strips were annotated, and paper notes and post-its proliferated on the desks. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Complexity matters: Maastricht positions controlled at most three active sectors with aircraft in sector for 2-5 minutes (80% of conversations were greetings or handoffs); Paris west positions managed up to 11 active sectors with about 25 minutes per aircraft. So "paperless" worked where traffic was simplest. — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Digistrip (Eurocontrol-backed touch screen modelled on the strip rack; reported in Potthast): strips can be sorted by moving fingers on the glass, inscriptions on the screen are registered, and symbol recognition promised to feed altitude changes back to the system. Karlsruhe interviewees in 2001 judged it incompatible with the future operational system; Potthast's evaluation project compared paper strip, Digistrip and stripless. — [Potthast 2008](https://eldorado.tu-dortmund.de:443/bitstream/2003/26769/1/potthaststi1vol4no1.pdf)
- Controlled studies (US FAA, en route): a stripless Atlanta Center simulation found similar performance and workload with and without strips, but controllers asked for more flight plan readouts, took significantly longer to grant requests and looked at the plan view display longer. Smaller 1 x 5 inch strips raised self-reported workload (Durso et al., 1998); reduced strip posting space under the new Display System Replacement (Truitt et al., 2000). The year of the stripless study is not confirmed (NTRS record shows 2003). — [NASA NTRS 20030068998](https://ntrs.nasa.gov/api/citations/20030068998/downloads/20030068998.pdf)
- Tower electronic flight strips prototype (Springer, HCD 2011): evaluated in a tower simulator, incoming strips went unnoticed longer and head-down time increased. — [Springer HCD 2011](https://link.springer.com/chapter/10.1007/978-3-642-21753-1_41) (abstract via search summary, unverified in detail)
- Wikipedia: electronic strips use touch-screens to keep some physical features of strips and racks; it calls the transition "not always a problem-free transition". The FAA's TFDM programme is installing electronic flight strips in US towers. — [Wikipedia: Flight progress strip](https://en.wikipedia.org/wiki/Flight_progress_strip); [FAA TFDM EFS](https://www.faa.gov/air_traffic/technology/tfdm/efs)
- A 2020 ACM paper, "From Paper Flight Strips to Digital Strip Systems: Changes and Similarities in Air Traffic Control Work Practices" (doi 10.1145/3392833), directly addresses what changed in current digital strip systems. I could not read it (403); title only. — [ACM](https://dl.acm.org/doi/10.1145/3392833)

### Inferences
- The properties Mackay lists map onto concrete interface requirements for agent supervision: (a) a per-unit handle that carries state and can be positioned freely; (b) cheap, reversible position marks (offset, order) that act as reminders and as signals to a colleague, with near-zero cost to set; (c) the act of rearranging as a way of re-registering the situation after an interruption; (d) glanceable aggregate load (the board "getting yellow"); (e) a fallback that works when automation fails.
- The Maastricht result is a warning for any "auto-arranged" agent list: if the system sorts for the user, the user loses the ordering act, and the list may be ignored. A supervisor-controlled order may beat a computed priority order, at least for experts. This is my inference from one anecdote.
- Mackay's argument is from field observation of one team and eight centres; no one measured outcomes. The FAA experiments show that removing strips may leave performance unchanged but shifts effort to other displays.

### Gaps
- I read the Aarhus preprint, not the published TOCHI text; wording may differ.
- The specific term "cocking" appears on Wikipedia; Mackay uses "offset" and "slide". I found no deeper source on cocking conventions per country.
- No reliable evidence on how modern electronic strip systems (for example the FAA's tower EFS) compare with paper in outcomes. The 2020 ACM paper may address this.
- Year of the NTRS stripless study not confirmed.

---

## 7. Where each device stops working, and what replaces it

### Takeaway
Few sources give a unit count at which a device fails. Where numbers exist they are small: 12 units per control group slot (StarCraft), 13 strips per column and 20 aircraft per radar controller (Mackay), two incidents per shift (Google), one to two alarms per ten minutes (EEMUA). Replacement patterns are consistent: collapse items into aggregates, add hierarchy, suppress and route by severity, and move from per-unit control to standing rules.

### Cited Findings (numbers that exist)
- Control group: up to 12 units per key in StarCraft; the key still addresses a building or army group as one. — [classic.battle.net](https://classic.battle.net/scc/GS/control.shtml)
- Strips: a column holds about 13 strips; a radar controller manages up to 20 aircraft; when traffic increases, sectors are split between more positions (degroupment) and recombined when it falls (regroupment). — [Mackay](https://web.archive.org/web/2016id_/https://www.lri.fr/~mackay/pdffiles/TOCHI2000.SaferPaper.pdf)
- Alert load: two incidents per 12-hour shift (Google); under about one alarm per 10 minutes in steady state and fewer than ten in the first ten minutes of an upset (EEMUA 191). — [SRE Workbook](https://sre.google/workbook/on-call/); [automation.com](https://www.automation.com/article/eemua-191-implications-of-revision-3-on-kpis)
- RTS selection scale: skilled players control "hundreds of units" with the number row via groups. — [Huang et al. 2017](https://jeffhuang.com/papers/MasterMaker_TOPICS17.pdf)
- Alert expiry: Factorio's alerts expire in 5-30 seconds rather than accumulating. — [Factorio wiki](https://wiki.factorio.com/Alerts)

### Inferences (my synthesis; no source gives these thresholds)

| Device | Tends to fail when | What replaces or supplements it |
|---|---|---|
| Per-unit portrait and health bar in selection panel | More units than fit the panel (StarCraft's panel shows a bounded number of unit icons; exact figure not verified) | Group icons with counts; selection by type; control groups (verified above that groups address sets) |
| Minimap with event pings | Many simultaneous events at distinct places; pings overlap and fade | Last-alert jump key; per-type mute (Factorio); grouped alert list with pin (Factorio FFF #400) |
| Idle-worker button | Always lit because routine idleness is normal | Count badge (StarCraft already shows a count); auto-assign default behaviour; rally points |
| Control groups | Many more sets than number keys (10 in StarCraft); expert skill needed | Tags and filters (Datadog group-by and filter); named groups; strategic zoom |
| Spoken alert | Several in a row; competes with other audio | Alert list, with one spoken item per category (design suggestion only; no evidence) |
| Work-priority grid | Rows times columns exceeds what fits on a screen; cell-by-cell editing | Profession or role templates, as mod authors have built (WorkTab) |
| Host map (colour by metric) | Many thousands of hosts; one metric hides distinct failure types | Grouping and filtering; burn-rate alerting to decide which hosts to look at |
| Flight strip board | Traffic density beyond what one controller can hold; control splits across positions | Splitting sectors; augmented strips (Mackay); electronic strips in simple sectors (Maastricht) |
| Alert list/pager | Pages beyond about two incidents per shift | Symptom alerts, SLO burn, ticket queues (Google) |
| Wall display | Only effective as shared reference; no study | Role consoles for individuals, wall for common picture (vendor claim only) |

### Gaps
- None of the thresholds in the table are measured. The only checked figures are those in the Cited Findings list above.
- StarCraft selection-panel limits, Datadog host-map limits, and Kubernetes dashboard scale limits were not confirmed from sources.
