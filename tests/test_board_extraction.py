"""Tests for board_extraction.py.

Follow the same convention as the sibling KiCad-Chat-Assistant project's
tests/test_kicad_tools.py: `pcbnew` does not exist in this dev venv at all,
so the "plugin run outside a live KiCad session" path is exercised for
real (no mocking needed), and the "plugin run inside KiCad" path is
exercised with a hand-built fake pcbnew/board/track object injected via
`sys.modules` monkeypatching.
"""

from __future__ import annotations

import sys
import types

import pytest


def _fresh_module():
    sys.modules.pop("board_extraction", None)
    import board_extraction as be

    return be


def test_module_imports_without_pcbnew():
    # pcbnew must not be required merely to import the module.
    sys.modules.pop("pcbnew", None)
    be = _fresh_module()

    assert hasattr(be, "get_current_board")
    assert hasattr(be, "list_tracks")
    assert hasattr(be, "selected_tracks")
    assert hasattr(be, "records_to_rows")
    assert hasattr(be, "BoardExtractionError")
    assert hasattr(be, "NoTracksSelectedError")


def test_get_current_board_outside_kicad_raises_honest_error():
    """No mocking at all here: pcbnew genuinely isn't installed in this
    venv, so this exercises the real 'plugin run outside KiCad' path."""
    sys.modules.pop("pcbnew", None)
    be = _fresh_module()

    with pytest.raises(be.BoardExtractionError) as excinfo:
        be.get_current_board()
    assert "pcbnew" in str(excinfo.value).lower() or "kicad" in str(excinfo.value).lower()


# -- fakes ------------------------------------------------------------------


def _make_fake_track(
    *,
    track_class="PCB_TRACK",
    start=(0, 0),
    end=(2_000_000, 0),  # nm; 2_000_000 nm = 2 mm
    width=200_000,  # nm; 0.2 mm
    net_name="GND",
    layer=0,
    layer_name="F.Cu",
    selected=False,
):
    track = types.SimpleNamespace()
    track.GetClass = lambda: track_class
    track.GetStart = lambda: types.SimpleNamespace(x=start[0], y=start[1])
    track.GetEnd = lambda: types.SimpleNamespace(x=end[0], y=end[1])
    track.GetWidth = lambda: width
    track.GetNetname = lambda: net_name
    track.GetLayer = lambda: layer
    track.GetLayerName = lambda: layer_name
    track.IsSelected = lambda: selected
    return track


def _make_fake_board(tracks, layer_names=None):
    board = types.SimpleNamespace()
    board.GetTracks = lambda: list(tracks)
    board.GetLayerName = lambda layer_id: (layer_names or {}).get(layer_id, str(layer_id))
    return board


@pytest.fixture
def fake_pcbnew(monkeypatch):
    """Fake pcbnew module WITH a ToMM() that behaves like the real one
    (nanometers -> mm), to exercise the preferred conversion path."""
    fake_module = types.SimpleNamespace()
    fake_module.ToMM = lambda value: value / 1e6
    fake_module.GetBoard = lambda: None  # overridden per-test
    monkeypatch.setitem(sys.modules, "pcbnew", fake_module)
    be = _fresh_module()
    return be, fake_module


# -- get_current_board --------------------------------------------------


def test_get_current_board_no_board_open(fake_pcbnew):
    be, fake_module = fake_pcbnew
    fake_module.GetBoard = lambda: None

    with pytest.raises(be.BoardExtractionError):
        be.get_current_board()


def test_get_current_board_returns_board(fake_pcbnew):
    be, fake_module = fake_pcbnew
    board = _make_fake_board([])
    fake_module.GetBoard = lambda: board

    assert be.get_current_board() is board


# -- list_tracks: unit conversion ----------------------------------------


def test_list_tracks_converts_nm_to_mm_via_to_mm(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    track = _make_fake_track(start=(0, 0), end=(2_000_000, 0), width=200_000)
    board = _make_fake_board([track])

    records = be.list_tracks(board)

    assert len(records) == 1
    r = records[0]
    assert r.width_mm == pytest.approx(0.2)
    assert r.start_mm == pytest.approx((0.0, 0.0))
    assert r.end_mm == pytest.approx((2.0, 0.0))
    assert r.length_mm == pytest.approx(2.0)


def test_list_tracks_falls_back_to_division_when_to_mm_missing(monkeypatch):
    fake_module = types.SimpleNamespace()
    fake_module.GetBoard = lambda: None
    # deliberately NO ToMM attribute
    monkeypatch.setitem(sys.modules, "pcbnew", fake_module)
    be = _fresh_module()

    track = _make_fake_track(start=(0, 0), end=(1_000_000, 0), width=100_000)
    board = _make_fake_board([track])

    records = be.list_tracks(board)
    assert records[0].width_mm == pytest.approx(0.1)
    assert records[0].length_mm == pytest.approx(1.0)


def test_list_tracks_diagonal_length_is_euclidean(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    # 3mm/4mm legs -> 5mm hypotenuse, in nm.
    track = _make_fake_track(start=(0, 0), end=(3_000_000, 4_000_000))
    board = _make_fake_board([track])

    records = be.list_tracks(board)
    assert records[0].length_mm == pytest.approx(5.0)


# -- list_tracks: skip vias/arcs, net name, layer, selection -------------


def test_list_tracks_skips_vias_and_arcs(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    straight = _make_fake_track(track_class="PCB_TRACK")
    via = _make_fake_track(track_class="PCB_VIA")
    arc = _make_fake_track(track_class="PCB_ARC")
    board = _make_fake_board([straight, via, arc])

    records = be.list_tracks(board)
    assert len(records) == 1


def test_list_tracks_captures_net_and_layer_and_selection(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    t1 = _make_fake_track(net_name="USB_DP", layer_name="F.Cu", selected=True)
    t2 = _make_fake_track(net_name="USB_DM", layer_name="B.Cu", selected=False)
    board = _make_fake_board([t1, t2])

    records = be.list_tracks(board)
    assert records[0].net_name == "USB_DP"
    assert records[0].layer_name == "F.Cu"
    assert records[0].selected is True
    assert records[1].net_name == "USB_DM"
    assert records[1].layer_name == "B.Cu"
    assert records[1].selected is False


def test_list_tracks_falls_back_to_board_layer_name_lookup(fake_pcbnew):
    """If the track object doesn't expose GetLayerName() directly (older
    API), fall back to board.GetLayerName(layer_id)."""
    be, _fake_module = fake_pcbnew
    track = _make_fake_track(layer=2, layer_name="")
    del track.GetLayerName  # simulate an API without this convenience method
    board = _make_fake_board([track], layer_names={2: "In2.Cu"})

    records = be.list_tracks(board)
    assert records[0].layer_name == "In2.Cu"


def test_list_tracks_uses_board_from_get_current_board_when_omitted(fake_pcbnew):
    be, fake_module = fake_pcbnew
    track = _make_fake_track()
    board = _make_fake_board([track])
    fake_module.GetBoard = lambda: board

    records = be.list_tracks()
    assert len(records) == 1


# -- selected_tracks -------------------------------------------------------


def test_selected_tracks_filters_by_selection(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    t1 = _make_fake_track(net_name="A", selected=True)
    t2 = _make_fake_track(net_name="B", selected=False)
    t3 = _make_fake_track(net_name="C", selected=True)
    board = _make_fake_board([t1, t2, t3])

    selected = be.selected_tracks(board)
    assert [r.net_name for r in selected] == ["A", "C"]


def test_selected_tracks_empty_when_nothing_selected(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    board = _make_fake_board([_make_fake_track(selected=False)])

    assert be.selected_tracks(board) == []


# -- records_to_rows --------------------------------------------------------


def test_records_to_rows_empty_raises_no_tracks_selected(fake_pcbnew):
    be, _fake_module = fake_pcbnew

    with pytest.raises(be.NoTracksSelectedError) as excinfo:
        be.records_to_rows([])
    # honest, translated (identity-fallback before setup_i18n()) pt message
    assert "trilha" in str(excinfo.value).lower()


def test_records_to_rows_uses_net_name_when_present(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    records = be.list_tracks(_make_fake_board([_make_fake_track(net_name="CLK")]))

    rows = be.records_to_rows(records)
    assert rows[0].name == "CLK"


def test_records_to_rows_falls_back_to_prefix_when_net_name_blank(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    records = be.list_tracks(_make_fake_board([_make_fake_track(net_name="")]))

    rows = be.records_to_rows(records, name_prefix="Trilha")
    assert rows[0].name == "Trilha1"


def test_records_to_rows_height_always_defaults_to_zero_never_copper_thickness(fake_pcbnew):
    """Regression guard for the exact historical bug this session already
    fixed once (a GUI field wrongly reused for both position and copper
    thickness): the imported 'height above GND' column must default to
    0.0, and must NEVER equal DEFAULT_COPPER_THICKNESS_MM by construction
    (that constant belongs to a completely different physical quantity and
    is applied later, only inside _read_conductors())."""
    be, _fake_module = fake_pcbnew
    records = be.list_tracks(_make_fake_board([_make_fake_track()]))

    rows = be.records_to_rows(records)
    assert rows[0].height_mm == 0.0
    assert be.DEFAULT_COPPER_THICKNESS_MM != 0.0  # sanity: they really are different values


def test_records_to_rows_width_and_length_are_exact(fake_pcbnew):
    be, _fake_module = fake_pcbnew
    records = be.list_tracks(
        _make_fake_board([_make_fake_track(start=(0, 0), end=(2_000_000, 0), width=250_000)])
    )

    rows = be.records_to_rows(records)
    assert rows[0].width_mm == pytest.approx(0.25)
    assert rows[0].length_mm == pytest.approx(2.0)


def test_records_to_rows_y_position_relative_to_batch_minimum(fake_pcbnew):
    """Two parallel tracks offset by 0.5mm in Y: the imported Y positions
    should preserve that 0.5mm relative spacing, anchored at the minimum of
    the batch (matches the existing manual-entry default rows convention:
    T1 at y=0, T2 at y=0.5)."""
    be, _fake_module = fake_pcbnew
    t1 = _make_fake_track(net_name="T1", start=(0, 1_000_000), end=(2_000_000, 1_000_000))
    t2 = _make_fake_track(net_name="T2", start=(0, 1_500_000), end=(2_000_000, 1_500_000))
    records = be.list_tracks(_make_fake_board([t1, t2]))

    rows = be.records_to_rows(records)
    assert rows[0].y_mm == pytest.approx(0.0)
    assert rows[1].y_mm == pytest.approx(0.5)


def test_multiple_selected_tracks_round_trip_from_selection_to_rows(fake_pcbnew):
    """End-to-end: selected_tracks() -> records_to_rows() for 3 selected
    tracks out of 5 on the board (2 unselected, plus a via that must never
    reach records_to_rows regardless of its selection state)."""
    be, _fake_module = fake_pcbnew
    tracks = [
        _make_fake_track(net_name="SEL1", selected=True),
        _make_fake_track(net_name="NOPE1", selected=False),
        _make_fake_track(net_name="SEL2", selected=True),
        _make_fake_track(net_name="NOPE2", selected=False),
        _make_fake_track(net_name="VIA_SEL", track_class="PCB_VIA", selected=True),
        _make_fake_track(net_name="SEL3", selected=True),
    ]
    board = _make_fake_board(tracks)

    selected = be.selected_tracks(board)
    assert {r.net_name for r in selected} == {"SEL1", "SEL2", "SEL3"}

    rows = be.records_to_rows(selected)
    assert {row.name for row in rows} == {"SEL1", "SEL2", "SEL3"}
