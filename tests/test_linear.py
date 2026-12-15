"""The Linear panel of the details sidebar (WORKSPACE 5.8)."""

from __future__ import annotations

import io
import time
import urllib.error
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import linear
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}
KEY = "lin_api_test_key_0123456789"


def node(
    identifier: str, state: str, kind: str, position: float = 0, priority: int = 0
) -> dict[str, Any]:
    labels = {0: "No priority", 1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}
    return {
        "identifier": identifier,
        "title": f"The title of {identifier}",
        "url": f"https://linear.app/team/issue/{identifier.lower()}",
        "priority": priority,
        "priorityLabel": labels[priority],
        "state": {"name": state, "type": kind, "position": position},
        "assignee": {"displayName": "someone"},
    }


def answer(nodes: list[dict[str, Any]], more: bool = False, cursor: str = "c1") -> dict[str, Any]:
    return {
        "data": {
            "teams": {"nodes": [{"key": "ALG", "name": "Algo"}]},
            "projects": {"nodes": [{"name": "rig"}]},
            "issues": {"nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": cursor}},
        }
    }


def answering(said: dict[str, Any]) -> Callable[[dict[str, Any], str], dict[str, Any]]:
    """A transport that gives SAID to every request."""

    def transport(body: dict[str, Any], key: str) -> dict[str, Any]:
        return said

    return transport


# -- what is read, and how it is grouped -----------------------------------------------------


def test_tickets_are_grouped_by_state_in_the_order_of_the_work() -> None:
    tickets = [
        linear.ticket(n)
        for n in (
            node("ALG-1", "Backlog", "backlog"),
            node("ALG-2", "Todo", "unstarted"),
            node("ALG-3", "In Review", "started", position=2),
            node("ALG-4", "In Progress", "started", position=1),
            node("ALG-5", "Triage", "triage"),
            node("ALG-6", "In Progress", "started", position=1),
        )
    ]
    groups = linear.group(tickets)
    assert [(g["name"], g["type"]) for g in groups] == [
        ("In Progress", "started"),
        ("In Review", "started"),
        ("Todo", "unstarted"),
        ("Backlog", "backlog"),
        ("Triage", "triage"),
    ]
    assert [t["id"] for t in groups[0]["tickets"]] == ["ALG-6", "ALG-4"]  # newest first
    # A ticket of the protocol has no address: the engine opens it.
    assert set(groups[0]["tickets"][0]) == {
        "id",
        "title",
        "priority",
        "priority_label",
        "state",
        "assignee",
    }


def test_within_a_state_urgent_comes_first_and_no_priority_last() -> None:
    tickets = [
        linear.ticket(node(f"ALG-{n}", "Todo", "unstarted", priority=p))
        for n, p in ((1, 0), (2, 4), (3, 1), (4, 2), (5, 2), (6, 3))
    ]
    (todo,) = linear.group(tickets)
    assert [t["id"] for t in todo["tickets"]] == [
        "ALG-3",
        "ALG-5",
        "ALG-4",
        "ALG-6",
        "ALG-2",
        "ALG-1",
    ]
    assert todo["tickets"][0]["priority_label"] == "Urgent"


def test_a_number_sorts_as_a_number() -> None:
    tickets = [linear.ticket(node(i, "Todo", "unstarted")) for i in ("ALG-9", "ALG-10", "ALG-100")]
    assert [t["id"] for t in linear.group(tickets)[0]["tickets"]] == ["ALG-100", "ALG-10", "ALG-9"]


def test_the_query_asks_for_open_tickets_of_the_team_and_project() -> None:
    asked = linear.variables("alg", "rig", None)
    by_team = {"or": [{"key": {"eqIgnoreCase": "alg"}}, {"name": {"eqIgnoreCase": "alg"}}]}
    assert asked["issues"] == {
        "team": by_team,
        "state": {"type": {"nin": ["completed", "canceled"]}},
        "project": {"name": {"eqIgnoreCase": "rig"}},
    }
    assert asked["hasProject"] is True
    assert "project" not in linear.variables("alg", "", None)["issues"]
    assert linear.variables("alg", "", None)["hasProject"] is False


def test_fetch_reads_page_after_page_up_to_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    pages: list[str | None] = []

    def transport(body: dict[str, Any], key: str) -> dict[str, Any]:
        assert key == KEY
        after = body["variables"]["after"]
        pages.append(after)
        start = len(pages) * 100
        nodes = [node(f"ALG-{start + n}", "Todo", "unstarted") for n in range(100)]
        return answer(nodes, more=True, cursor=f"c{len(pages)}")

    monkeypatch.setattr(linear, "transport", transport)
    tickets, more = linear.fetch(KEY, "ALG")
    assert len(tickets) == linear.LIMIT and more
    assert pages == [None, "c1", "c2"]


def test_fetch_stops_at_the_last_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        linear, "transport", answering(answer([node("ALG-1", "Todo", "unstarted")]))
    )
    tickets, more = linear.fetch(KEY, "ALG")
    assert [t["id"] for t in tickets] == ["ALG-1"] and not more


@pytest.mark.parametrize(
    ("said", "kind", "words"),
    [
        (
            {"data": {"teams": {"nodes": []}, "issues": {"nodes": []}}},
            "team",
            "Linear has no team called ALG.",
        ),
        (
            {
                "data": {
                    "teams": {"nodes": [{"key": "ALG"}]},
                    "projects": {"nodes": []},
                    "issues": {"nodes": []},
                }
            },
            "team",
            "Linear has no project called rig in ALG.",
        ),
        (
            {
                "errors": [
                    {"message": "Not authenticated", "extensions": {"code": "AUTHENTICATION_ERROR"}}
                ]
            },
            "key",
            linear.REFUSED,
        ),
        (
            {"errors": [{"message": "Argument is not valid"}]},
            "network",
            "Linear gave an error: Argument is not valid.",
        ),
    ],
)
def test_what_a_failed_read_says(
    monkeypatch: pytest.MonkeyPatch, said: dict[str, Any], kind: str, words: str
) -> None:
    monkeypatch.setattr(linear, "transport", answering(said))
    with pytest.raises(linear.LinearError) as raised:
        linear.fetch(KEY, "ALG", "rig" if "project" in words else "")
    assert raised.value.kind == kind
    assert str(raised.value) == words


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(linear.ENDPOINT, code, "no", {}, io.BytesIO(body))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("raised", "kind", "words"),
    [
        (http_error(401, b"{}"), "key", linear.REFUSED),
        (
            http_error(400, b'{"errors":[{"extensions":{"code":"AUTHENTICATION_ERROR"}}]}'),
            "key",
            linear.REFUSED,
        ),
        (http_error(503, b"down"), "network", "Linear could not be reached: HTTP 503."),
        (
            urllib.error.URLError("no route to host"),
            "network",
            "Linear could not be reached: no route to host.",
        ),
        (TimeoutError("timed out"), "network", "Linear could not be reached: timed out."),
    ],
)
def test_the_key_is_never_in_what_a_failure_says(
    monkeypatch: pytest.MonkeyPatch, raised: Exception, kind: str, words: str
) -> None:
    seen: list[dict[str, str]] = []

    def urlopen(request: Any, timeout: float) -> Any:
        seen.append(dict(request.header_items()))
        raise raised

    monkeypatch.setattr(linear.urllib.request, "urlopen", urlopen)
    with pytest.raises(linear.LinearError) as failed:
        linear.post({"query": "{}"}, KEY)
    assert (failed.value.kind, str(failed.value)) == (kind, words)
    assert KEY not in repr(failed.value) and failed.value.__cause__ is None
    # The key goes to Linear in the one header, and only to Linear's address.
    assert seen == [{"Content-type": "application/json", "Authorization": KEY}]


# -- the engine and a frontend ---------------------------------------------------------------


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@pytest.fixture
def ui(monkeypatch: pytest.MonkeyPatch) -> Iterator[HeadlessUI]:
    monkeypatch.delenv(linear.KEY_VARIABLE, raising=False)
    with running_engine() as path, HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as session:
        yield session


def connected(tmp_path: Path, settings: str = 'linear_team = "ALG"\n') -> Path:
    root = (tmp_path / "proj").resolve()
    (root / ".rig").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text(f"[options]\n{settings}")
    return root


FAKE = """
import rig.linear as _linear
_asked = []
_answers = []
def _transport(body, key):
    _asked.append((body["variables"], key))
    said = _answers.pop(0) if len(_answers) > 1 else _answers[0]
    if isinstance(said, str):
        raise _linear.LinearError(said)
    return said
_linear.transport = _transport
"""


def fake(ui: HeadlessUI, *answers: Any) -> None:
    """Have the engine's reads answered by ANSWERS in turn, the last again and
    again; an answer that is a string fails with those words."""
    ui.eval(FAKE)
    ui.eval(f"_answers[:] = {list(answers)!r}")


def told(
    ui: HeadlessUI, condition: Callable[[dict[str, Any] | None], bool], what: str
) -> dict[str, Any]:
    def there() -> bool:
        ui.idle()
        return condition(ui.model.linear)

    try:
        wait_for(there, what)
    except AssertionError:
        raise AssertionError(f"{what}: was told {ui.model.linear}") from None
    assert ui.model.linear is not None
    return ui.model.linear


def asked(ui: HeadlessUI) -> list[Any]:
    return eval(ui.client.eval("_asked"))  # noqa: S307 - a repr from our own engine


def test_a_project_that_names_no_team_has_no_panel(ui: HeadlessUI, tmp_path: Path) -> None:
    root = tmp_path / "plain"
    root.mkdir()
    ui.call("project.add", str(root))
    ui.idle()
    assert ui.model.linear is None


def test_the_panel_says_how_to_set_a_key_when_there_is_none(ui: HeadlessUI, tmp_path: Path) -> None:
    fake(ui, answer([]))
    ui.call("project.add", str(connected(tmp_path)))
    got = told(ui, lambda t: t is not None, "the panel")
    assert got["hint"] == linear.NO_KEY
    assert got["action"] == {
        "label": "Open settings",
        "command": "settings.open",
        "args": ["linear_api_key"],
    }
    assert got["groups"] == [] and asked(ui) == []  # nothing is sent without a key


def test_the_open_tickets_are_told_grouped_by_state(ui: HeadlessUI, tmp_path: Path) -> None:
    fake(
        ui,
        answer(
            [
                node("ALG-1", "Backlog", "backlog"),
                node("ALG-2", "In Progress", "started", priority=1),
            ]
        ),
    )
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    ui.call(
        "project.add", str(connected(tmp_path, 'linear_team = "ALG"\nlinear_project = "rig"\n'))
    )
    got = told(ui, lambda t: t is not None and bool(t["groups"]), "the tickets")
    assert got["team"] == "ALG" and got["hint"] is None and got["more"] is False
    assert [(g["name"], [t["id"] for t in g["tickets"]]) for g in got["groups"]] == [
        ("In Progress", ["ALG-2"]),
        ("Backlog", ["ALG-1"]),
    ]
    variables, key = asked(ui)[0]
    assert key == KEY and variables["issues"]["project"] == {"name": {"eqIgnoreCase": "rig"}}
    # The key is in no message, and in nothing the frontend is told.
    assert KEY not in repr(ui.model.linear) and KEY not in repr(ui.model.status)


def test_a_refused_key_and_a_missing_team_say_what_to_set(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    fake(ui, {"errors": [{"message": "no", "extensions": {"code": "AUTHENTICATION_ERROR"}}]})
    ui.call("project.add", str(connected(tmp_path)))
    got = told(ui, lambda t: t is not None and t["hint"] == linear.REFUSED, "the refusal")
    assert got["action"]["args"] == ["linear_api_key"]
    fake(ui, {"data": {"teams": {"nodes": []}, "issues": {"nodes": []}}})
    ui.call("linear.refresh")
    got = told(
        ui, lambda t: t is not None and t["hint"] == "Linear has no team called ALG.", "no team"
    )
    assert got["action"] == {
        "label": "Open settings",
        "command": "settings.open",
        "args": ["linear_team"],
    }


def test_a_failed_read_keeps_the_list_and_offers_to_try_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    fake(ui, answer([node("ALG-1", "Todo", "unstarted")]))
    ui.call("project.add", str(connected(tmp_path)))
    told(ui, lambda t: t is not None and bool(t["groups"]), "the tickets")
    fake(ui, "Linear could not be reached: no route to host.")
    ui.call("linear.refresh")
    got = told(ui, lambda t: t is not None and t["hint"] is not None, "the failure")
    assert got["hint"] == "Linear could not be reached: no route to host."
    assert got["action"] == {"label": "Try again", "command": "linear.refresh", "args": []}
    assert [t["id"] for t in got["groups"][0]["tickets"]] == ["ALG-1"]
    fake(ui, answer([]))
    ui.call("linear.refresh")
    got = told(ui, lambda t: t is not None and t["hint"] == linear.NO_TICKETS, "no tickets")
    assert got["groups"] == []


def test_changing_the_team_reads_again(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    fake(ui, answer([node("ALG-1", "Todo", "unstarted")]))
    root = connected(tmp_path, "")
    ui.call("project.add", str(root))
    ui.idle()
    assert ui.model.linear is None
    ui.eval('ed.options.linear_team = "OPS"')  # every project that does not say otherwise
    got = told(ui, lambda t: t is not None and bool(t["groups"]), "the tickets")
    assert got["team"] == "OPS" and asked(ui)[-1][0]["team"]["or"][0] == {
        "key": {"eqIgnoreCase": "OPS"}
    }


def test_a_project_file_may_not_set_the_key(ui: HeadlessUI, tmp_path: Path) -> None:
    fake(ui, answer([]))
    root = connected(tmp_path, f'linear_team = "ALG"\nlinear_api_key = "{KEY}"\n')
    ui.call("project.add", str(root))
    got = told(ui, lambda t: t is not None, "the panel")
    assert got["hint"] == linear.NO_KEY and asked(ui) == []


def test_linear_open_opens_the_tickets_page(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    fake(ui, answer([node("ALG-7", "Todo", "unstarted")]))
    ui.call("project.add", str(connected(tmp_path)))
    told(ui, lambda t: t is not None and bool(t["groups"]), "the tickets")
    ui.eval("import rig.std.links as _links\n_opened = []\n_links.opener = _opened.append")
    ui.call("linear.open", "alg-7")
    assert eval(ui.client.eval("_opened")) == ["https://linear.app/team/issue/alg-7"]  # noqa: S307
    ui.call("linear.open", "ALG-8")
    assert ui.message == "No open ticket ALG-8 in the project's Linear list"


def test_the_key_is_hidden_in_the_settings_and_the_help(ui: HeadlessUI) -> None:
    ui.eval(f"ed.options.linear_api_key = {KEY!r}")
    ui.call("settings.open", "linear_api_key")
    ui.idle()
    settings = ui.model.settings
    assert settings is not None and settings["find"][0] == "linear_api_key"
    (entry,) = [e for e in settings["settings"] if e["name"] == "linear_api_key"]
    assert entry["secret"] is True and entry["project"] is False
    ui.eval(
        "from rig.std.help import describe_option_named\ndescribe_option_named('linear_api_key')"
    )
    ui.idle()
    shown = eval(ui.client.eval("ed.buffers.get('*help*').text"))  # noqa: S307
    assert "Value here: (set, not shown)" in shown and KEY not in shown
