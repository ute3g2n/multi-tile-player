from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject

from multi_tile_player.candidates import Candidate, scan_candidates
from multi_tile_player.playback import TilePlayback

pytestmark = pytest.mark.unit


class FakeTile(TilePlayback):
    def __init__(self, parent):
        super().__init__(parent)
        self.opened = []
        self.closed = False
        self.position = 0
        self.audio = object()

    def open_media(self, path, name, mode, minutes):
        self.opened.append((path, name, mode, minutes))
        self.notify("loading")
        return True

    def notify(self, state, message=""):
        self._state = state
        self._message = message
        self.changed.emit()

    def close(self):
        self.closed = True
        super().close()


def videos(count):
    return tuple(Candidate(str(i), Path(f"/videos/{i}.mp4"), f"{i}.mp4") for i in range(count))


@pytest.fixture
def grid(app):
    from multi_tile_player.grid import TileGrid

    def choose(pool, count):
        return list(reversed(pool))[:count]

    model = TileGrid(player_factory=FakeTile, sample=choose)
    yield model
    model.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def attach(model, slots):
    controllers = [model.tile_at(i) for i in slots]
    assert all(isinstance(tile, FakeTile) for tile in controllers)
    for tile in controllers:
        model.attach(tile, QObject(tile))
    return controllers


@pytest.mark.parametrize("side", [2, 4])
def test_fills_grid_in_row_order_once_without_replacement(grid, side):
    count = side * side
    candidates = videos(count + 2)
    assert grid.tile_at(0) is None
    assert grid.fill(candidates, side, side, "random", 0) == count
    assert grid.dimensions == (side, side)
    assert grid.occupied == count and grid.busy
    assert all(grid.slot_state(i) == "reserved" for i in range(count))
    assert not grid.can_fill(count)
    assert grid.fill(candidates, side, side, "random", 0) == 0
    controllers = attach(grid, range(count))
    assert [tile.opened[0][0] for tile in controllers] == [x.path for x in candidates[:1:-1]]
    for tile in controllers:
        tile.notify("playing")
    assert not grid.busy and not grid.can_fill(count)
    assert all(grid.slot_state(i) == "ready" for i in range(count))


@pytest.mark.parametrize("closed", [(1,), (0, 2)])
def test_only_refills_vacancies_and_preserves_other_instances(grid, closed):
    candidates = videos(8)
    grid.fill(candidates[:4], 2, 2, "from_start", 1)
    old = attach(grid, range(4))
    for index, tile in enumerate(old):
        tile.position = index * 123
        tile.notify("paused" if index % 2 else "playing")
    survivors = set(range(4)) - set(closed)
    snapshot = [(old[i].opened[:], old[i].state, old[i].position, old[i].audio) for i in sorted(survivors)]
    for i in closed:
        grid.close_tile(i)
        assert old[i].closed
        assert grid.slot_state(i) == "empty"
    assert grid.can_fill(4)
    # An identical source in the scan is still excluded. Fresh candidates fill in row order.
    assert grid.fill(candidates + candidates, 2, 2, "from_end", 2) == len(closed)
    new = attach(grid, closed)
    assert [tile.opened[0] for tile in new] == [
        (candidate.path, candidate.entry_name, "from_end", 2)
        for candidate in candidates[-1:-1-len(closed):-1]
    ]
    for tile in new:
        tile.notify("playing")
    assert [grid.tile_at(i) for i in sorted(survivors)] == [old[i] for i in sorted(survivors)]
    assert [(old[i].opened[:], old[i].state, old[i].position, old[i].audio) for i in sorted(survivors)] == snapshot


def test_shortage_resolves_link_aliases_and_only_releases_failed_id(grid, tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    clip = tmp_path / "local.mp4"
    clip.touch()
    for name in ("a.lnk", "b.lnk", "other.mp4"):
        (root / name).touch()
    found = scan_candidates(root, "", lambda _: clip)
    assert len(found.candidates) == 2
    assert grid.fill(found.candidates, 2, 2, "random", 0) == 2
    assert "候補不足" in grid.message
    first, second = attach(grid, range(2))
    first.notify("ended")
    second.notify("failed", "読み込み失敗")
    assert grid.slot_state(0) == "ended" and grid.tile_at(0) is first
    assert grid.slot_state(1) == "empty" and second.closed
    assert "読み込み失敗" in grid.message and grid.can_fill(4)
    assert grid.fill(found.candidates, 2, 2, "random", 0) == 1
    retry, = attach(grid, (1,))
    assert retry.opened == second.opened
    retry.notify("playing")
    assert grid.occupied == 2 and grid.slot_state(0) == "ended"


def test_late_events_after_close_or_all_end_cannot_revive_slots(grid):
    candidates = videos(2)
    grid.fill(candidates, 1, 2, "random", 0)
    old_a, old_b = attach(grid, range(2))
    grid.close_all()
    assert old_a.closed and old_b.closed
    assert grid.dimensions is None and grid.occupied == 0
    assert grid.fill(candidates[:1], 1, 1, "random", 0) == 1
    new, = attach(grid, (0,))
    old_a.notify("playing")
    old_b.notify("failed", "古いエラー")
    grid.attach(old_a, QObject(old_a))
    assert grid.tile_at(0) is new and grid.slot_state(0) == "reserved"
    assert grid.busy and "古いエラー" not in grid.message
    new.notify("playing")
    grid.close_tile(0)
    new.notify("ended")
    assert grid.slot_state(0) == "empty" and grid.can_fill(1)


def test_settings_grid_dimensions_cannot_change_during_load_or_playback(tmp_path, app):
    from multi_tile_player.app import SettingsController
    from multi_tile_player.settings import Settings, SettingsStore

    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.save(Settings(rows=2, cols=2))
    controller = SettingsController(store, tile_factory=FakeTile)
    grid = controller.grid
    grid.fill(videos(1), 2, 2, "random", 0)
    assert not controller.update("rows", "3")
    assert store.load().rows == 2
    tile, = attach(grid, (0,))
    tile.notify("playing")
    assert not controller.update("cols", "3")
    grid.close_all()
    assert controller.update("cols", "3")
    assert store.load().cols == 3
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
