"""The ways to sign in to an agent, and the lines that say how a session is
billed (doc/ACP.md 8).  They are pure functions: nothing is run here."""

from __future__ import annotations

from rig.agent import acp, login
from rig.agent.find import Launch
from rig.agent.profiles import BUILTIN, Profile

PROFILE = Profile(
    name="trial",
    title="Trial",
    command=("trial-acp", "--stdio"),
    needs="trial",
    sign_in=("trial", "auth", "login"),
    per_token=("console",),
)
LAUNCH = Launch(
    argv=("/opt/bin/trial-acp", "--stdio"),
    environment={"PATH": "/opt/bin"},
    removed=(),
    needs="/opt/bin/trial",
)
METHODS = (
    acp.AuthMethod("console", "Console account", "terminal", args=("--cli", "login", "--console")),
    acp.AuthMethod("api-key", "Use an API key"),
    acp.AuthMethod("browser", "Sign in with a browser"),
    acp.AuthMethod("plan", "Subscription", "terminal", args=("--login",), env={"TRIAL_UI": "0"}),
    acp.AuthMethod("device", "A kind that Rig does not know", "device"),
)


def test_the_ways_in_the_order_in_which_they_are_offered() -> None:
    found = login.ways(PROFILE, METHODS, LAUNCH)
    # The agent's own ways that a terminal runs, the ways that the agent
    # does, the vendor's command, and last the ways that are billed per token.
    assert [(way.ident, way.kind, way.per_token) for way in found] == [
        ("plan", "terminal", False),
        ("browser", "agent", False),
        (login.COMMAND, "terminal", False),
        ("console", "terminal", True),
        ("api-key", "agent", True),
    ]
    assert [way.line for way in found] == [
        "Subscription (in a terminal)",
        "Sign in with a browser (by the agent)",
        "trial auth login (in a terminal)",
        "Console account (in a terminal, billed per token)",
        "Use an API key (by the agent, billed per token)",
    ]


def test_what_a_terminal_runs_for_each_way() -> None:
    by_name = {way.ident: way for way in login.ways(PROFILE, METHODS, LAUNCH)}
    # The agent's own program, as it was found, with the method's arguments added.
    assert by_name["plan"].argv == ("/opt/bin/trial-acp", "--stdio", "--login")
    assert by_name["plan"].env == {"TRIAL_UI": "0"}
    # The vendor's command, with the copy of its program that was found.
    assert by_name[login.COMMAND].argv == ("/opt/bin/trial", "auth", "login")
    assert by_name["browser"].argv == ()
    # A command whose program is the one that speaks ACP, as `agy acp --login` is.
    same = Profile("one", "One", ("one", "acp"), needs="one", sign_in=("one", "acp", "--login"))
    launch = Launch(("/bin/one", "acp"), {}, (), needs=None)
    assert login.ways(same, (), launch)[0].argv == ("/bin/one", "acp", "--login")
    # A command whose program was not looked for is left to the PATH.
    other = Profile("two", "Two", ("two-acp",), sign_in=("two-login",))
    assert login.ways(other, (), Launch(("/bin/two-acp",), {}, ()))[0].argv == ("two-login",)


def test_a_profile_with_no_command_offers_only_the_agents_ways() -> None:
    plain = Profile("kit", "Kit", ("kit",))
    assert login.ways(plain, (), LAUNCH) == []
    assert [way.ident for way in login.ways(plain, METHODS[1:3], LAUNCH)] == ["browser", "api-key"]


def test_the_builtin_profiles_mark_the_ways_that_stage_1_found() -> None:
    # What each vendor's agent calls its way that is billed per token (26.1).
    for name, ident in (
        ("claude", "console-login"),
        ("codex", "api-key"),
        ("antigravity", "gemini-api-key"),
    ):
        assert login.reads_a_key(BUILTIN[name], acp.AuthMethod(ident, "A name that says nothing"))
    for name, ident in (
        ("claude", "claude-ai-login"),
        ("codex", "chat-gpt"),
        ("antigravity", "oauth-personal"),
    ):
        assert not login.reads_a_key(BUILTIN[name], acp.AuthMethod(ident, "A name"))


def test_what_a_conversation_says_when_a_login_is_wanted() -> None:
    assert login.signed_out("Trial", login.ways(PROFILE, METHODS[2:3], LAUNCH)) == (
        "Not signed in to Trial. agent.login signs in, by one of:\n"
        "  Sign in with a browser (by the agent)\n"
        "  trial auth login (in a terminal)"
    )
    assert login.signed_out("Kit", []) == (
        "Not signed in to Kit. Sign in with its own program, and then start a new conversation."
    )


def launch(**fields: object) -> Launch:
    return Launch(**{"argv": ("trial-acp",), "environment": {}, "removed": (), **fields})  # type: ignore[arg-type]


def test_the_lines_about_billing() -> None:
    signed_in = acp.AuthStatus("authenticated", (acp.Account("Max plan", active=True),))
    # Nothing is known before the programs have been looked for, or when one is missing.
    assert login.billing("Trial", None, signed_in) == []
    assert login.billing("Trial", launch(missing="trial is not installed"), signed_in) == []
    # An agent that says nothing of its login: only what ACP does not carry.
    assert login.billing("Trial", launch(), None) == ["Plan: not reported"]
    assert login.billing("Trial", launch(), acp.AuthStatus("unknown")) == ["Plan: not reported"]
    assert login.billing("Trial", launch(), signed_in) == [
        "Signed in: Max plan · Plan: not reported"
    ]
    assert login.billing("Trial", launch(), acp.AuthStatus("authenticated")) == [
        "Signed in · Plan: not reported"
    ]
    assert login.billing("Trial", launch(), acp.AuthStatus("unauthenticated")) == [
        "Not signed in · Plan: not reported"
    ]
    # The variables that were not passed are named first (rule R4).
    assert login.billing("Trial", launch(removed=("TRIAL_API_KEY", "TRIAL_TOKEN")), signed_in) == [
        "Not passed to Trial: TRIAL_API_KEY, TRIAL_TOKEN",
        "Signed in: Max plan · Plan: not reported",
    ]
    # A key that the profile keeps is passed, and the header says so.
    assert login.billing("Trial", launch(kept=("TRIAL_API_KEY",)), None) == [
        "Passed to Trial: TRIAL_API_KEY",
        "Plan: not reported",
    ]
    # A cloud provider has no plan whose limit could be reported.
    assert login.billing("Trial", launch(provider="Bedrock"), None) == ["Billed through Bedrock"]
    # Where the input cell has the ring of the plan, the header does not say
    # the plan, and a line with nothing left to say is left out.
    assert login.billing("Trial", launch(), signed_in, says_plan=False) == ["Signed in: Max plan"]
    assert login.billing("Trial", launch(), None, "Plan: Weekly 40% used", says_plan=False) == []


def test_the_label_of_the_login_that_is_used() -> None:
    def label(*accounts: acp.Account) -> str:
        return acp.AuthStatus("authenticated", accounts).label

    assert label() == ""
    assert label(acp.Account("Pro plan")) == "Pro plan"
    assert label(acp.Account("Pro plan"), acp.Account("Team", active=True)) == "Team"
    # Two logins of which none is said to be the one in use: Rig does not guess.
    assert label(acp.Account("Pro plan"), acp.Account("Team")) == ""
    assert label(acp.Account("", active=True)) == ""
    # The account in use is chosen first: one that is not in use is never named for it.
    assert label(acp.Account("", active=True), acp.Account("Console")) == ""
    assert label(acp.Account(""), acp.Account("Console")) == ""
    assert label(acp.Account("Pro plan", active=True), acp.Account("Team", active=True)) == ""


def test_the_answer_to_auth_status() -> None:
    raw = {
        "state": "authenticated",
        "accounts": [
            {"label": " Max plan ", "active": True, "email": "someone@example.com"},
            {"label": "Console"},
            "not a table",
        ],
    }
    found = acp.auth_status(raw)
    assert found == acp.AuthStatus(
        "authenticated", (acp.Account("Max plan", True), acp.Account("Console", False))
    )
    # Nothing of an account but its label is kept: not its address.
    assert "someone" not in repr(found)
    assert acp.auth_status({"state": "a state of a later version"}).state == "unknown"
    try:
        acp.auth_status({"accounts": []})
    except acp.Malformed:
        pass
    else:
        raise AssertionError("an answer with no state is not an answer")
