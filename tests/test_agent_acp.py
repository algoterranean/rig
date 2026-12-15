"""The records and the methods of ACP (doc/ACP.md 6.2): each record from its
JSON, with unknown fields and unknown kinds, and what each method sends."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from rig.agent import acp
from rig.agent.jsonrpc import Peer, RemoteError

# -- initialize ---------------------------------------------------------------------------

INITIALIZE = {
    "protocolVersion": 1,
    "agentInfo": {"name": "an-agent", "title": "An Agent", "version": "0.9.1", "new": 1},
    "agentCapabilities": {
        "loadSession": True,
        "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
        "mcpCapabilities": {"http": True},
        "sessionCapabilities": {"list": {}, "resume": {"_meta": {}}, "close": None, "fork": {}},
        "auth": {"logout": {}, "status": {}},
        "somethingNew": {"x": 1},
    },
    "authMethods": [
        {"id": "chatgpt", "name": "Sign in with ChatGPT", "description": "Opens a browser"},
        {
            "id": "claude-login",
            "type": "terminal",
            "name": "Log in",
            "args": ["--login"],
            "env": {"MODE": "login", "BAD": 1},
        },
        {"id": "key", "type": "env_var", "name": "API key", "vars": [{"name": "KEY"}]},
        {"name": "no id"},
        "not a table",
    ],
    "futureField": True,
}


def test_the_answer_to_initialize() -> None:
    found = acp.initialized(INITIALIZE)
    assert found.protocol_version == 1
    assert found.agent == acp.Implementation("an-agent", "0.9.1", "An Agent")
    caps = found.capabilities
    assert (caps.load_session, caps.resume_session, caps.list_sessions) == (True, True, True)
    assert caps.close_session is False  # null is absent
    assert (caps.logout, caps.auth_status) == (True, True)
    assert (caps.image, caps.audio, caps.embedded_context) == (True, False, True)
    assert caps.raw["somethingNew"] == {"x": 1}  # kept for whoever wants to look
    assert [(m.id, m.kind) for m in found.auth_methods] == [
        ("chatgpt", "agent"),  # with no type it is the agent's own
        ("claude-login", "terminal"),
        ("key", "env_var"),  # a kind that is not known is kept as it is named
    ]
    terminal = found.auth_methods[1]
    assert terminal.args == ("--login",) and terminal.env == {"MODE": "login"}
    assert found.auth_methods[0].description == "Opens a browser"


def test_an_agent_that_says_only_its_version() -> None:
    found = acp.initialized({"protocolVersion": 1})
    assert found.agent is None and found.auth_methods == ()
    assert found.capabilities == acp.Capabilities()
    assert not found.capabilities.load_session
    for bad in ({}, {"protocolVersion": "1"}, {"protocolVersion": True}, None, [1]):
        with pytest.raises(acp.Malformed):
            acp.initialized(bad)


def test_steering_is_offered_in_the_answers_own_meta() -> None:
    # As `claude-agent-acp` and `codex-acp` offer it, beside `agentCapabilities`.
    offered = {"protocolVersion": 1, "_meta": {"steering": {"supported": True}}}
    assert acp.initialized(offered).steering is True
    assert acp.initialized({"protocolVersion": 1}).steering is False
    for meta in ({"steering": {"supported": "yes"}}, {"steering": True}, []):
        assert acp.initialized({"protocolVersion": 1, "_meta": meta}).steering is False
    # Under `agentCapabilities` it is not the extension that Rig knows.
    caps = {"protocolVersion": 1, "agentCapabilities": {"steering": {"supported": True}}}
    assert acp.initialized(caps).steering is False


def test_what_rig_says_that_it_can_do() -> None:
    found = acp.client_capabilities()
    assert "fs" not in found and "terminal" not in found
    assert found["auth"] == {"terminal": True}
    assert set(found["session"]) == {"configOptions", "notices", "compaction"}
    # A form is offered only by a client that has someone to ask.
    assert "elicitation" not in found
    assert acp.client_capabilities(forms=True)["elicitation"] == {"form": {}}
    assert acp.client_capabilities(read_files=True)["fs"] == {"readTextFile": True}


# -- sessions -----------------------------------------------------------------------------

OPTIONS = [
    {
        "id": "model",
        "name": "Model",
        "category": "model",
        "type": "select",
        "currentValue": "opus",
        "options": [
            {"value": "opus", "name": "Opus", "description": "The large one"},
            {"value": "haiku", "name": "Haiku"},
        ],
    },
    {
        "id": "effort",
        "name": "Effort",
        "currentValue": "high",  # with no type it is a selection
        "options": [
            {"group": "usual", "name": "Usual", "options": [{"value": "high", "name": "High"}]},
            {"group": "more", "name": "More", "options": [{"value": "max", "name": "Max"}]},
        ],
    },
    {"id": "fast", "name": "Fast", "type": "boolean", "currentValue": True},
    {"id": "broken", "name": "Broken", "type": "boolean", "currentValue": "yes"},
    {"name": "no id", "currentValue": "x"},
    7,
]


def test_the_answer_to_a_new_session() -> None:
    found = acp.opened(
        {
            "sessionId": "abc",
            "modes": {
                "currentModeId": "default",
                "availableModes": [
                    {"id": "default", "name": "Default", "description": "Asks"},
                    {"id": "plan"},
                    {"name": "no id"},
                ],
            },
            "configOptions": OPTIONS,
            "_meta": {"anything": 1},
        }
    )
    assert found.session_id == "abc"
    assert found.modes == acp.Modes(
        "default", (acp.Mode("default", "Default", "Asks"), acp.Mode("plan", "plan"))
    )
    model, effort, fast = found.options  # those that are not understood are left out
    assert (model.id, model.kind, model.current, model.category) == (
        "model",
        "select",
        "opus",
        "model",
    )
    assert model.choices[0] == acp.Choice("opus", "Opus", "The large one")
    assert [(c.value, c.group) for c in effort.choices] == [("high", "Usual"), ("max", "More")]
    assert (fast.kind, fast.current, fast.choices) == ("boolean", True, ())


def test_a_session_with_nothing_but_its_name() -> None:
    assert acp.opened({"sessionId": "abc"}) == acp.Opened("abc")
    assert acp.opened({"modes": None, "configOptions": None}, "given") == acp.Opened("given")
    with pytest.raises(acp.Malformed):
        acp.opened({})


def test_the_list_of_sessions() -> None:
    found = acp.session_list(
        {
            "sessions": [
                {
                    "sessionId": "a",
                    "cwd": "/w",
                    "title": "First",
                    "updatedAt": "2026-12-01T10:00:00Z",
                },
                {"sessionId": "b", "cwd": "/w", "title": None},
                {"cwd": "/w"},
            ],
            "nextCursor": "page-2",
        }
    )
    assert found.sessions == (
        acp.SessionInfo("a", "/w", "First", "2026-12-01T10:00:00Z"),
        acp.SessionInfo("b", "/w"),
    )
    assert found.next_cursor == "page-2"
    assert acp.session_list({}) == acp.SessionList()


# -- content ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "record"),
    [
        (
            {"type": "text", "text": "hello", "annotations": {"audience": ["user"]}},
            acp.Text("hello"),
        ),
        (
            {"type": "image", "data": "aGk=", "mimeType": "image/png", "uri": "file:///a.png"},
            acp.Image("aGk=", "image/png", "file:///a.png"),
        ),
        (
            {"type": "audio", "data": "aGk=", "mimeType": "audio/wav"},
            acp.Audio("aGk=", "audio/wav"),
        ),
        (
            {"type": "resource_link", "uri": "file:///a.py", "name": "a.py", "size": 12},
            acp.ResourceLink("file:///a.py", "a.py", size=12),
        ),
        (
            {
                "type": "resource",
                "resource": {"uri": "file:///a.py", "text": "x = 1", "mimeType": "text/x-python"},
            },
            acp.Resource("file:///a.py", "text/x-python", text="x = 1"),
        ),
        (
            {"type": "resource", "resource": {"uri": "file:///a.bin", "blob": "AAE="}},
            acp.Resource("file:///a.bin", blob="AAE="),
        ),
    ],
)
def test_a_content_block(raw: dict[str, Any], record: Any) -> None:
    assert acp.content(raw) == record


@pytest.mark.parametrize(
    "raw",
    [
        {"type": "hologram", "data": "..."},  # a kind that is not known
        {"type": "text"},  # a known kind without what it must have
        {"type": "resource", "resource": {"uri": "file:///a"}},
        {"text": "no type"},
        "a string",
        None,
    ],
)
def test_content_that_is_not_understood_is_kept_as_it_arrived(raw: Any) -> None:
    assert acp.content(raw) == acp.Unknown(raw)


# -- updates ------------------------------------------------------------------------------


def _update(**fields: Any) -> Any:
    return acp.update({**fields, "_meta": {"extra": True}, "fieldFromTheFuture": 1})


def test_chunks_of_messages() -> None:
    text = {"type": "text", "text": "Hi"}
    assert _update(sessionUpdate="agent_message_chunk", content=text, messageId="m1") == (
        acp.AgentMessageChunk(acp.Text("Hi"), "m1")
    )
    assert _update(sessionUpdate="agent_thought_chunk", content=text) == (
        acp.AgentThoughtChunk(acp.Text("Hi"))
    )
    assert _update(sessionUpdate="user_message_chunk", content=text) == (
        acp.UserMessageChunk(acp.Text("Hi"))
    )
    # The content of a chunk may be of a kind that is not known: the chunk is still one.
    odd = _update(sessionUpdate="agent_message_chunk", content={"type": "hologram"})
    assert odd == acp.AgentMessageChunk(acp.Unknown({"type": "hologram"}))


def test_a_tool_call() -> None:
    found = _update(
        sessionUpdate="tool_call",
        toolCallId="t1",
        title="Edit a.py",
        kind="edit",
        status="in_progress",
        name="Edit",
        content=[
            {"type": "content", "content": {"type": "text", "text": "done"}},
            {"type": "diff", "path": "/w/a.py", "oldText": "x = 1\n", "newText": "x = 2\n"},
            {"type": "diff", "path": "/w/new.py", "newText": "y = 1\n"},
            {"type": "terminal", "terminalId": "term-1"},
            {"type": "hologram"},
            {"type": "diff", "path": "/w/a.py"},
        ],
        locations=[{"path": "/w/a.py", "line": 3}, {"path": "/w/b.py"}, {"line": 1}],
        rawInput={"file": "a.py"},
        rawOutput=[1, 2],
    )
    assert isinstance(found, acp.ToolCall)
    assert (found.id, found.title, found.kind, found.status, found.name) == (
        "t1", "Edit a.py", "edit", "in_progress", "Edit"
    )  # fmt: skip
    assert found.content == (
        acp.Text("done"),
        acp.Diff("/w/a.py", "x = 2\n", "x = 1\n"),
        acp.Diff("/w/new.py", "y = 1\n"),
        acp.TerminalOutput("term-1"),
        acp.Unknown({"type": "hologram"}),
        acp.Unknown({"type": "diff", "path": "/w/a.py"}),
    )
    assert found.locations == (acp.Location("/w/a.py", 3), acp.Location("/w/b.py"))
    assert (found.raw_input, found.raw_output) == ({"file": "a.py"}, [1, 2])
    bare = acp.update({"sessionUpdate": "tool_call", "toolCallId": "t2", "title": "Run"})
    assert bare == acp.ToolCall("t2", "Run")
    assert (bare.kind, bare.status) == ("other", "pending")


def test_a_change_to_a_tool_call_names_only_what_changed() -> None:
    found = _update(sessionUpdate="tool_call_update", toolCallId="t1", status="completed")
    assert found == acp.ToolCallUpdate("t1", status="completed")
    assert found.content is None and found.locations is None and found.title is None
    emptied = _update(sessionUpdate="tool_call_update", toolCallId="t1", content=[], locations=[])
    assert emptied.content == () and emptied.locations == ()  # replaced by nothing


def test_the_other_updates() -> None:
    assert _update(
        sessionUpdate="plan",
        entries=[
            {"content": "Read", "priority": "high", "status": "completed"},
            {"content": "Write"},
            {"priority": "low"},
        ],
    ) == acp.Plan((acp.PlanEntry("Read", "high", "completed"), acp.PlanEntry("Write")))
    assert _update(
        sessionUpdate="available_commands_update",
        availableCommands=[
            {"name": "review", "description": "Review", "input": {"hint": "what"}},
            {"name": "init", "description": "Start", "input": None},
            {"description": "no name"},
        ],
    ) == acp.AvailableCommands(
        (acp.Command("review", "Review", "what"), acp.Command("init", "Start"))
    )
    assert _update(sessionUpdate="current_mode_update", currentModeId="plan") == acp.CurrentMode(
        "plan"
    )
    changed = _update(sessionUpdate="config_option_update", configOptions=OPTIONS)
    assert isinstance(changed, acp.ConfigOptions) and len(changed.options) == 3
    assert _update(sessionUpdate="usage_update", used=1200, size=200000) == acp.Usage(1200, 200000)
    assert _update(
        sessionUpdate="usage_update", used=1, size=2, cost={"amount": 0.5, "currency": "USD"}
    ) == acp.Usage(1, 2, acp.Cost(0.5, "USD"))
    assert _update(
        sessionUpdate="notice", severity="warning", title="Slow", description="Wait"
    ) == (acp.Notice("warning", "Slow", "Wait"))
    assert _update(
        sessionUpdate="compaction_update",
        compactionId="c1",
        status="completed",
        summary=[{"type": "text", "text": "Short"}],
    ) == acp.Compaction("c1", "completed", (acp.Text("Short"),))
    assert _update(
        sessionUpdate="compaction_update", compactionId="c1", status="failed", error="no"
    ) == (acp.Compaction("c1", "failed", error="no"))
    assert _update(
        sessionUpdate="compaction_summary_chunk",
        compactionId="c1",
        content={"type": "text", "text": "S"},
    ) == acp.CompactionSummaryChunk("c1", acp.Text("S"))


def test_a_title_that_is_taken_away_is_told_from_one_that_did_not_change() -> None:
    named = _update(sessionUpdate="session_info_update", title="Fix the tests")
    assert named == acp.SessionInfoChanged("Fix the tests", changed=("title",))
    cleared = _update(
        sessionUpdate="session_info_update", title=None, updatedAt="2026-12-04T09:00:00Z"
    )
    assert cleared.title is None and cleared.changed == ("title", "updated_at")
    assert _update(sessionUpdate="session_info_update").changed == ()


@pytest.mark.parametrize(
    "raw",
    [
        {"sessionUpdate": "subagent_update", "sessionId": "child"},  # not one that Rig asked for
        {"sessionUpdate": "made_up_tomorrow", "x": 1},
        {"sessionUpdate": "tool_call", "title": "no id"},  # a known kind that lacks its name
        {"sessionUpdate": "agent_message_chunk"},
        {"sessionUpdate": "usage_update", "used": "many"},
        {"sessionUpdate": "notice", "severity": "info"},
        # An update that replaces a whole list, without the list.
        {"sessionUpdate": "available_commands_update"},
        {"sessionUpdate": "available_commands_update", "availableCommands": None},
        {"sessionUpdate": "plan"},
        {"sessionUpdate": "config_option_update", "configOptions": {"id": "model"}},
        {"sessionUpdate": 5},
        {"no": "kind"},
        "text",
        None,
    ],
)
def test_an_update_that_is_not_understood_is_kept_as_it_arrived(raw: Any) -> None:
    assert acp.update(raw) == acp.Unknown(raw)


def test_an_empty_list_is_told_from_a_missing_one() -> None:
    # An empty list takes away what was there, and a missing one must not
    # (the parameters of the test above).
    assert _update(sessionUpdate="available_commands_update", availableCommands=[]) == (
        acp.AvailableCommands(())
    )
    assert _update(sessionUpdate="plan", entries=[]) == acp.Plan(())
    assert _update(sessionUpdate="config_option_update", configOptions=[]) == acp.ConfigOptions(())


def test_the_notification_names_its_session() -> None:
    found = acp.session_update(
        {
            "sessionId": "abc",
            "update": {"sessionUpdate": "current_mode_update", "currentModeId": "plan"},
        }
    )
    assert found == acp.SessionUpdate("abc", acp.CurrentMode("plan"))
    assert acp.session_update(None) == acp.SessionUpdate("", acp.Unknown(None))


# -- a permission request -----------------------------------------------------------------


def test_a_permission_request_and_its_answers() -> None:
    found = acp.permission_request(
        {
            "sessionId": "abc",
            "toolCall": {"toolCallId": "t1", "title": "Run rm -rf build", "kind": "execute"},
            "options": [
                {"optionId": "once", "name": "Allow", "kind": "allow_once"},
                {"optionId": "never", "name": "Never", "kind": "reject_always", "new": 1},
                {"name": "no id"},
            ],
        }
    )
    assert found.session_id == "abc"
    assert found.tool_call == acp.ToolCallUpdate("t1", title="Run rm -rf build", kind="execute")
    assert found.options == (
        acp.PermissionOption("once", "Allow", "allow_once"),
        acp.PermissionOption("never", "Never", "reject_always"),
    )
    with pytest.raises(acp.Malformed):
        acp.permission_request({"sessionId": "abc", "options": []})
    assert acp.selected("once") == {"outcome": {"outcome": "selected", "optionId": "once"}}
    assert acp.cancelled() == {"outcome": {"outcome": "cancelled"}}


# -- the methods --------------------------------------------------------------------------


class Agent:
    """A peer that answers each method with what the test gives it, and
    keeps what it was sent."""

    def __init__(self, **answers: Any) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.notified: list[tuple[str, Any]] = []
        self.client = Peer(lambda message: self.agent.received(message))
        self.agent = Peer(lambda message: self.client.received(message))
        for name, answer in answers.items():
            method = name.replace("__", "/")
            self.agent.handlers[method] = lambda params, m=method, a=answer: self._answer(
                m, params, a
            )
        self.agent.handlers["session/cancel"] = lambda params: self.notified.append(
            ("session/cancel", params)
        )

    def _answer(self, method: str, params: Any, answer: Any) -> Any:
        self.calls.append((method, params))
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_initialize_says_truthfully_what_the_client_is() -> None:
    async def go() -> None:
        agent = Agent(initialize=INITIALIZE)
        found = await acp.initialize(agent.client, version="0.0.1")
        assert found.agent is not None and found.agent.name == "an-agent"
        ((method, params),) = agent.calls
        assert method == "initialize" and params["protocolVersion"] == 1
        assert params["clientInfo"] == {"name": "rig", "title": "Rig", "version": "0.0.1"}
        assert "fs" not in params["clientCapabilities"]
        assert "terminal" not in params["clientCapabilities"]
        await acp.initialize(
            agent.client, version="0.0.1", capabilities=acp.client_capabilities(read_files=True)
        )
        assert agent.calls[1][1]["clientCapabilities"]["fs"] == {"readTextFile": True}

    asyncio.run(go())


def test_what_each_session_method_sends() -> None:
    async def go() -> None:
        agent = Agent(
            session__new={"sessionId": "abc"},
            session__load={"modes": None},
            session__resume={},
            session__list={"sessions": [{"sessionId": "abc", "cwd": "/w"}]},
            session__close={},
            session__prompt={"stopReason": "end_turn", "_meta": {"quota": {"used": 1}}},
            session__set_mode={},
            session__set_config_option={"configOptions": OPTIONS},
            authenticate={},
            logout={},
        )
        client = agent.client
        assert await acp.new_session(client, "/w") == acp.Opened("abc")
        server = {"name": "docs", "command": "docs-mcp", "args": [], "env": []}
        assert await acp.load_session(client, "abc", "/w", mcp_servers=[server]) == acp.Opened(
            "abc"
        )
        assert await acp.resume_session(client, "abc", "/w") == acp.Opened("abc")
        assert (await acp.list_sessions(client)).sessions == (acp.SessionInfo("abc", "/w"),)
        await acp.list_sessions(client, cwd="/w", cursor="page-2")
        await acp.close_session(client, "abc")
        ended = await acp.prompt(client, "abc", [acp.text_block("Hello")])
        assert ended == acp.PromptResult("end_turn", {"quota": {"used": 1}})
        await acp.set_mode(client, "abc", "plan")
        assert len(await acp.set_config_option(client, "abc", "model", "haiku")) == 3
        await acp.set_config_option(client, "abc", "fast", True)
        await acp.authenticate(client, "chatgpt")
        await acp.logout(client)
        acp.cancel(client, "abc")
        assert agent.calls == [
            ("session/new", {"cwd": "/w", "mcpServers": []}),
            ("session/load", {"sessionId": "abc", "cwd": "/w", "mcpServers": [server]}),
            ("session/resume", {"sessionId": "abc", "cwd": "/w", "mcpServers": []}),
            ("session/list", {}),
            ("session/list", {"cwd": "/w", "cursor": "page-2"}),
            ("session/close", {"sessionId": "abc"}),
            (
                "session/prompt",
                {"sessionId": "abc", "prompt": [{"type": "text", "text": "Hello"}]},
            ),
            ("session/set_mode", {"sessionId": "abc", "modeId": "plan"}),
            (
                "session/set_config_option",
                {"sessionId": "abc", "configId": "model", "value": "haiku"},
            ),
            (
                "session/set_config_option",
                {"sessionId": "abc", "configId": "fast", "value": True, "type": "boolean"},
            ),
            ("authenticate", {"methodId": "chatgpt"}),
            ("logout", {}),
        ]
        assert agent.notified == [("session/cancel", {"sessionId": "abc"})]

    asyncio.run(go())


def test_a_prompt_that_steers_asks_to_be_given_back_when_no_turn_runs() -> None:
    async def go() -> None:
        agent = Agent(_session__steering={"outcome": "injected"})
        blocks = [acp.text_block("Use the other file")]
        assert await acp.steer(agent.client, "abc", blocks) == acp.INJECTED
        assert agent.calls == [
            (
                "_session/steering",
                {
                    "sessionId": "abc",
                    "prompt": [{"type": "text", "text": "Use the other file"}],
                    "_meta": {"steering": {"idleBehavior": "promptRequired"}},
                },
            )
        ]
        given_back = {"outcome": "promptRequired", "reason": "noRunningTurn"}
        agent = Agent(_session__steering=given_back)
        assert await acp.steer(agent.client, "abc", blocks) == acp.PROMPT_REQUIRED

    asyncio.run(go())


def test_an_agent_that_wants_a_login_fails_the_new_session() -> None:
    async def go() -> None:
        agent = Agent(session__new=RemoteError(acp.AUTH_REQUIRED, "Authentication required"))
        with pytest.raises(RemoteError) as caught:
            await acp.new_session(agent.client, "/w")
        assert caught.value.code == -32000

    asyncio.run(go())


def test_the_questions_of_a_form() -> None:
    """A field of text named for a question with choices, and `_custom`, is
    where that question is answered in the user's own words.  Each
    question's text is its field's description."""
    pick = acp.FormField(
        "q0", title="Window", description="Which one?", choices=(acp.Choice("a", "A"),)
    )
    own = acp.FormField("q0_custom", title="Other", description="Your own")
    free = acp.FormField("q1", title="Note", description="Anything else?")
    # A field of that name that does not follow a question with choices is one of its own.
    lone = acp.FormField("q1_custom", title="Other")
    form = acp.Elicitation("form", "Please answer.", (pick, own, free, lone))
    assert acp.questions(form) == (
        acp.Question(pick, own, "Which one?"),
        acp.Question(free, None, "Anything else?"),
        acp.Question(lone, None, ""),
    )
    # One question with no description has the form's message for its text.
    bare = acp.FormField("q0", title="Window", choices=(acp.Choice("a", "A"),))
    form = acp.Elicitation("form", "Which window?", (bare, own))
    assert acp.questions(form) == (acp.Question(bare, own, "Which window?"),)


def test_a_form_that_an_agent_wants_filled_in() -> None:
    found = acp.elicitation(
        {
            "sessionId": "abc",
            "toolCallId": "t1",
            "mode": "form",
            "message": "Name the branch",
            "requestedSchema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "title": "Branch", "description": "Its name"},
                    "count": {"type": "integer", "default": 2},
                    "kind": {"type": "string", "enum": ["fix", "feat"]},
                    "size": {
                        "type": "string",
                        "oneOf": [{"const": "s", "title": "Small", "description": "Not big"}],
                    },
                    "tags": {
                        "type": "array",
                        "items": {"anyOf": [{"const": "a", "title": "A"}, {"const": "b"}]},
                    },
                    "odd": "not a table",
                },
                "required": ["name", "kind"],
            },
        }
    )
    assert (found.mode, found.message, found.session_id, found.tool_call_id) == (
        "form",
        "Name the branch",
        "abc",
        "t1",
    )
    assert found.fields == (
        acp.FormField("name", "string", "Branch", "Its name", required=True),
        acp.FormField("count", "integer", "count", default=2),
        acp.FormField(
            "kind",
            "string",
            "kind",
            choices=(acp.Choice("fix", "fix"), acp.Choice("feat", "feat")),
            required=True,
        ),
        acp.FormField("size", "string", "size", choices=(acp.Choice("s", "Small", "Not big"),)),
        acp.FormField(
            "tags", "array", "tags", choices=(acp.Choice("a", "A"), acp.Choice("b", "b"))
        ),
    )
    # A form with no fields is not one, and another mode has none.
    with pytest.raises(acp.Malformed):
        acp.elicitation({"mode": "form", "message": "x"})
    assert (
        acp.elicitation({"mode": "url", "message": "x", "url": "https://example.com"}).fields == ()
    )
    assert acp.accepted({"name": "x"}) == {"action": "accept", "content": {"name": "x"}}
    assert acp.declined() == {"action": "cancel"} and acp.declined("decline") == {
        "action": "decline"
    }
