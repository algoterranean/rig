"""The scale of the interface: the option, the commands and what a frontend is told (ALG-29)."""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from rig.std.scale import DEFAULT, STEPS, scale, stepped
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

SCALES = {"capabilities": ["panels", "workbench", "scale"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@contextmanager
def engine(meta: Path, attach: dict[str, Any] | None = None) -> Iterator[HeadlessUI]:
    with running_engine(env={"RIG_META_DIR": str(meta)}) as path:
        with HeadlessUI(path, rows=14, cols=90, attach=attach or SCALES) as ui:
            yield ui


def kept(meta: Path) -> dict[str, Any]:
    file = meta / "settings.toml"
    return tomllib.loads(file.read_text()).get("options", {}) if file.exists() else {}


# -- the steps ---------------------------------------------------------------------------------


def test_a_step_up_and_a_step_down_are_the_neighbours() -> None:
    assert DEFAULT in STEPS and list(STEPS) == sorted(set(STEPS))
    assert (stepped(100, 1), stepped(100, -1)) == (110, 90)
    for lower, higher in zip(STEPS, STEPS[1:], strict=False):
        assert stepped(lower, 1) == higher and stepped(higher, -1) == lower


def test_a_size_between_steps_goes_to_the_nearest_step_that_way() -> None:
    assert (stepped(105, 1), stepped(105, -1)) == (110, 100)
    assert (stepped(299, 1), stepped(51, -1)) == (300, 50)


def test_the_ends_are_where_stepping_stops() -> None:
    assert stepped(STEPS[-1], 1) == STEPS[-1] and stepped(STEPS[0], -1) == STEPS[0]
    assert stepped(1000, 1) == STEPS[-1] and stepped(1, -1) == STEPS[0]


# -- the commands and the frontend -------------------------------------------------------------


def test_a_frontend_that_scales_is_told_the_scale_when_it_attaches(tmp_path: Path) -> None:
    with engine(tmp_path / "meta") as ui:
        ui.idle()
        assert ui.scale == 100


def test_the_keys_step_the_scale_tell_the_frontend_and_keep_it(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.keys("C-=")
        assert (ui.scale, ui.message) == (110, "Scale: 110%")
        assert value(ui, "ed.options.interface_scale") == 110
        assert kept(meta)["interface_scale"] == 110
        ui.keys("C-=")
        assert ui.scale == 125
        ui.keys("C--", "C--", "C--")
        assert (ui.scale, ui.message) == (90, "Scale: 90%")
        assert kept(meta)["interface_scale"] == 90
        ui.keys("C-0")
        assert (ui.scale, ui.message) == (100, "Scale: 100%")
        assert kept(meta)["interface_scale"] == 100
    # The next engine starts at the scale that was kept.
    (meta / "settings.toml").write_text("[options]\ninterface_scale = 150\n")
    with engine(meta) as ui:
        ui.idle()
        assert ui.scale == 150


def test_the_scale_stops_at_its_ends_and_says_so(tmp_path: Path) -> None:
    with engine(tmp_path / "meta") as ui:
        ui.eval("ed.options.interface_scale = 250")
        ui.keys("C-=")
        assert (ui.scale, ui.message) == (300, "Scale: 300%")
        ui.keys("C-=")
        assert (ui.scale, ui.message) == (300, "Scale: 300% (the largest)")
        ui.eval("ed.options.interface_scale = 50")
        ui.keys("C--")
        assert (ui.scale, ui.message) == (50, "Scale: 50% (the smallest)")


def test_a_scale_that_could_not_be_kept_is_kept_when_the_key_is_pressed_again(
    tmp_path: Path,
) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.keys("C-=")
        assert kept(meta)["interface_scale"] == 110
        # With changes of the user's not saved in the file, nothing is written for them.
        ui.call("settings.open_file")
        ui.type("# mine\n")
        ui.keys("C-0")
        assert ui.scale == 100 and ui.message.startswith("Scale: 100% (for now: ")
        assert kept(meta)["interface_scale"] == 110
        # The changes are given up.  The scale is 100 already, and the file is yet to say so.
        ui.eval("ed.buffer.saved_tick = ed.buffer.tick")
        ui.keys("C-0")
        assert (ui.scale, ui.message) == (100, "Scale: 100%")
        assert kept(meta)["interface_scale"] == 100


def test_setting_the_option_tells_every_frontend_that_scales(tmp_path: Path) -> None:
    with running_engine(env={"RIG_META_DIR": str(tmp_path / "meta")}) as path:
        with (
            HeadlessUI(path, rows=14, cols=90, attach=SCALES) as one,
            HeadlessUI(path, rows=14, cols=90, attach=SCALES) as two,
            HeadlessUI(path, rows=14, cols=90) as plain,
        ):
            one.eval("ed.options.interface_scale = 175")
            for ui in (one, two, plain):
                ui.idle()
            assert (one.scale, two.scale, plain.scale) == (175, 175, None)


def test_a_frontend_that_does_not_scale_is_told_nothing_and_the_keys_say_so(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta, attach={"capabilities": ["panels", "workbench"]}) as ui:
        ui.keys("C-=")
        assert ui.scale is None
        assert ui.message == "This frontend cannot change the size of what it draws"
        assert value(ui, "ed.options.interface_scale") == 100
        assert "interface_scale" not in kept(meta)


def test_a_scale_out_of_range_is_refused() -> None:
    assert scale.check(STEPS[0]) == STEPS[0] and scale.check(STEPS[-1]) == STEPS[-1]
    for bad in (STEPS[0] - 1, STEPS[-1] + 1):
        with pytest.raises(ValueError, match="must be at"):
            scale.check(bad)
    with pytest.raises(TypeError):
        scale.check(1.5)
