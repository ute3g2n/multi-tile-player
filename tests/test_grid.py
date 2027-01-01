from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

from multi_tile_player.candidates import Candidate, scan_candidates
from multi_tile_player.grid import (
    MOVING_PENDING_ROLE,
    MOVING_QUEUED_ROLE,
    OPENING_PENDING_ROLE,
    OPENING_QUEUED_ROLE,
    SLOT_ROLE,
)
from multi_tile_player.playback import TilePlayback, start_position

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
    for tile in controllers:
        assert tile.opened
        tile.notify("playing")
        QCoreApplication.processEvents()
    assert [tile.opened[0][0] for tile in controllers] == [x.path for x in candidates[:1:-1]]
    assert not grid.busy and not grid.can_fill(count)
    assert all(grid.slot_state(i) == "ready" for i in range(count))


def test_twenty_tiles_start_five_and_advance_on_completion_failure_and_close(grid):
    assert grid.fill(videos(20), 5, 4, "from_start", 1) == 20
    controllers = attach(grid, range(20))

    def started_numbers():
        return [number for number, tile in enumerate(controllers) if tile.opened]

    def queued_numbers():
        return [
            grid.data(grid.index(row, 0), SLOT_ROLE)
            for row in range(grid.rowCount())
            if grid.data(grid.index(row, 0), OPENING_QUEUED_ROLE)
        ]

    assert started_numbers() == list(range(5))
    assert queued_numbers() == list(range(5, 20))
    controllers[0].notify("seeking")
    QCoreApplication.processEvents()
    assert started_numbers() == list(range(5))

    controllers[0].notify("paused")
    QCoreApplication.processEvents()
    assert started_numbers() == list(range(6))
    assert not grid.data(grid.index(0, 0), OPENING_PENDING_ROLE)

    controllers[1].notify("failed", "test timeout")
    QCoreApplication.processEvents()
    assert started_numbers() == list(range(7))
    assert grid.slot_state(1) == "empty" and "test timeout" in grid.message

    grid.close_tile(2)
    QCoreApplication.processEvents()
    assert started_numbers() == list(range(8))
    assert queued_numbers() == list(range(8, 20))

    controllers[3].notify("paused")
    grid.close_all()
    QCoreApplication.processEvents()
    assert started_numbers() == list(range(8))
    assert not grid.busy and grid.occupied == 0


def test_move_preview_exposes_all_targets_before_pausing_or_seeking(grid, monkeypatch):
    assert grid.fill(videos(2), 2, 1, "from_start", 0) == 2
    first, second = attach(grid, range(2))
    actions = []
    for index, tile in enumerate((first, second)):
        tile.notify("playing")

        def pause(playing, index=index, tile=tile):
            actions.append(("pause", index, playing))
            tile.notify("paused")

        def seek(target, *, pause=False, index=index, tile=tile):
            actions.append(("seek", index, pause))
            tile.notify("seeking")
            return True

        monkeypatch.setattr(tile, "set_playing", pause)
        monkeypatch.setattr(tile, "seek", seek)

    def roles(role):
        return [grid.data(grid.index(i, 0), role) for i in range(grid.rowCount())]

    assert grid.request_move("from_start", "1")
    assert grid.movePreview and grid.moving
    assert roles(MOVING_PENDING_ROLE) == [True, True]
    assert roles(MOVING_QUEUED_ROLE) == [False, False]
    assert not actions and first.state == second.state == "playing"
    assert not grid.request_move("from_end", "2")
    grid.toggle_all()
    grid.seek_all("5", 1)
    assert not grid.seek_tile(0, 1000)
    assert not grid.wheel_tile(0, 120, "2")
    assert not actions

    grid.finish_move_preview()
    assert not grid.movePreview and grid.moving
    assert actions == [("pause", 0, False), ("pause", 1, False), ("seek", 0, True)]
    assert roles(MOVING_PENDING_ROLE) == [True, True]
    assert roles(MOVING_QUEUED_ROLE) == [False, True]
    first.notify("paused")
    assert roles(MOVING_PENDING_ROLE) == [False, True]
    QCoreApplication.processEvents()
    assert actions[-1] == ("seek", 1, True)
    assert roles(MOVING_QUEUED_ROLE) == [False, False]
    second.notify("paused")
    assert not grid.moving and roles(MOVING_PENDING_ROLE) == [False, False]


def test_random_move_draws_a_new_position_within_each_tiles_range(grid, monkeypatch):
    assert grid.fill(videos(4), 2, 2, "from_start", 0) == 4
    controllers = attach(grid, range(4))
    picks = iter([12_345, 223_456, 98_765, 54_321])
    bounds = []
    seeks = []

    def choose(low, high):
        bounds.append((low, high))
        return next(picks)

    monkeypatch.setattr("multi_tile_player.grid.start_position",
                        lambda duration, mode, minutes: start_position(duration, mode, minutes, choose))
    for index, (tile, duration) in enumerate(zip(controllers, (1_920_000, 2_040_000, 1_800_000, 0), strict=True)):
        tile.notify("paused")
        monkeypatch.setattr(tile, "_duration", lambda duration=duration: duration)

        def seek(target, *, pause=False, index=index):
            seeks.append((index, target, pause))
            return True

        monkeypatch.setattr(tile, "seek", seek)

    assert not grid.request_move("from_end", "invalid")
    assert grid.request_move("random", "unused")
    assert not seeks
    assert not grid.request_move("random", "ignored")
    grid.finish_move_preview()
    assert grid.request_move("random", "")
    grid.finish_move_preview()
    assert bounds == [(0, 120_000), (0, 240_000)] * 2
    assert seeks == [
        (0, 12_345, True), (1, 223_456, True), (2, 0, True), (3, 0, True),
        (0, 98_765, True), (1, 54_321, True), (2, 0, True), (3, 0, True),
    ]
    assert not grid.moving


def test_move_dismisses_sync_failure_and_advances_to_next_tile(grid, monkeypatch):
    assert grid.fill(videos(2), 2, 1, "from_start", 0) == 2
    first, second = attach(grid, range(2))
    first.notify("paused")
    second.notify("paused")
    monkeypatch.setattr(first, "seek", lambda _, **kwargs: False)

    def seek_second(_, **kwargs):
        second.notify("seeking")
        return True

    monkeypatch.setattr(second, "seek", seek_second)
    grid.move_to_start("from_start", "1")
    assert not grid.movePreview and grid.moving
    assert not grid.data(grid.index(0, 0), MOVING_PENDING_ROLE)
    assert grid.data(grid.index(1, 0), MOVING_PENDING_ROLE)
    assert "シークできません" in grid.transportMessage
    assert second.state == "seeking"
    second.notify("paused", "タイムアウト")
    assert not grid.moving


def test_queued_seek_waits_behind_the_move_preview(grid, monkeypatch):
    assert grid.fill(videos(2), 2, 1, "from_start", 0) == 2
    first, second = attach(grid, range(2))
    calls = []
    for index, tile in enumerate((first, second)):
        tile.notify("paused")

        def seek(_, *, pause=False, index=index, tile=tile):
            calls.append((index, pause))
            tile.notify("seeking")
            return True

        monkeypatch.setattr(tile, "seek", seek)

    grid.seek_all("1", 1)
    assert calls == [(0, False)]
    assert grid.request_move("from_start", "1")
    first.notify("paused")
    QCoreApplication.processEvents()
    assert grid.movePreview and calls == [(0, False)]

    grid.finish_move_preview()
    assert calls == [(0, False), (1, True)]


@pytest.mark.parametrize("started", [False, True])
def test_move_cancellation_drops_late_completion_and_clears_waiters(grid, monkeypatch, started):
    assert grid.fill(videos(2), 2, 1, "from_start", 0) == 2
    first, second = attach(grid, range(2))
    first.notify("paused")
    second.notify("paused")
    begun = []

    def seek(_, **kwargs):
        begun.append(first)
        first.notify("seeking")
        return True

    monkeypatch.setattr(first, "seek", seek)
    assert grid.request_move("from_start", "1")
    if started:
        grid.finish_move_preview()
    grid.close_all()
    grid.finish_move_preview()
    first.notify("paused")
    QCoreApplication.processEvents()
    assert begun == ([first] if started else [])
    assert not grid.movePreview and not grid.moving
    assert grid.occupied == 0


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


@pytest.mark.parametrize("signal_name", ["rowsAboutToBeInserted", "rowsInserted"])
def test_all_end_during_insert_notifications_waits_for_the_model(grid, signal_name):
    events = []
    controllers = []

    def close_on_notification(*_):
        events.append("insert notification")
        grid.close_all()
        events.append("insert notification returned")

    grid.rowsInserted.connect(lambda *_: controllers.extend(attach(grid, range(2))))
    getattr(grid, signal_name).connect(close_on_notification)
    grid.rowsAboutToBeRemoved.connect(lambda *_: events.append("remove notification"))
    grid.fill(videos(2), 2, 1, "random", 0)

    assert events == ["insert notification", "insert notification returned", "remove notification"]
    assert len(controllers) == 2 and all(tile.closed and not tile.opened for tile in controllers)
    assert grid.occupied == 0 and not grid.busy and grid.dimensions is None


def test_all_end_during_remove_notifications_waits_for_the_model(grid):
    grid.fill(videos(2), 2, 1, "random", 0)
    first, second = attach(grid, range(2))
    events = []

    def close_on_notification(parent, start, end):
        events.append((start, end))
        grid.rowsAboutToBeRemoved.disconnect(close_on_notification)
        grid.close_all()
        events.append("remove notification returned")

    grid.rowsAboutToBeRemoved.connect(close_on_notification)
    grid.rowsRemoved.connect(lambda *_: events.append("row removed"))
    grid.close_tile(0)

    assert events == [(0, 0), "remove notification returned", "row removed", "row removed"]
    assert first.closed and second.closed
    assert grid.occupied == 0 and not grid.busy and grid.dimensions is None


def test_close_tile_during_insert_notification_removes_only_that_reservation(grid):
    controllers = []

    def close_second(*_):
        controllers.extend(attach(grid, range(2)))
        grid.close_tile(1)

    grid.rowsInserted.connect(close_second)
    grid.fill(videos(2), 2, 1, "random", 0)

    first, second = controllers
    assert len(first.opened) == 1 and not first.closed
    assert not second.opened and second.closed
    assert grid.occupied == 1 and grid.tile_at(1) is None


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


@pytest.fixture
def folder_controller(tmp_path, app):
    from multi_tile_player.app import SettingsController
    from multi_tile_player.settings import Settings, SettingsStore

    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "clip.mp4").touch()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(video_folder=str(clips)))
    controller = SettingsController(store, tile_factory=FakeTile)
    yield controller, store
    controller.grid.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_open_ignores_reentry_between_scan_and_reservation(folder_controller):
    controller, store = folder_controller
    reentrant = []

    def open_again():
        controller.candidateStatusChanged.disconnect(open_again)
        reentrant.append(controller.open_tiles("no match"))

    controller.candidateStatusChanged.connect(open_again)
    assert controller.open_tiles("clip")
    assert reentrant == [False]
    assert controller.grid.occupied == 1
    assert store.load().filter_text == "clip"


def test_all_end_cancels_an_open_before_the_grid_can_reserve(folder_controller):
    controller, _ = folder_controller
    cancel = controller.close_all
    controller.candidateStatusChanged.connect(cancel)
    assert not controller.open_tiles("clip")
    assert controller.grid.occupied == 0
    controller.candidateStatusChanged.disconnect(cancel)
    assert controller.open_tiles("clip")
    assert controller.grid.occupied == 1


def test_reopen_scan_failure_leaves_existing_tile_running(folder_controller):
    controller, store = folder_controller
    assert controller.open_tiles("clip")
    original, = attach(controller.grid, (0,))
    original.notify("playing")
    assert controller.update("video_folder", str(store.path.parent / "missing"))
    assert not controller.reopen_tiles("clip")
    assert controller.grid.tile_at(0) is original and original.state == "playing"


def test_all_end_cancels_reopening_during_tile_removal(folder_controller):
    controller, _ = folder_controller
    assert controller.open_tiles("clip")
    original, = attach(controller.grid, (0,))
    original.notify("paused")
    controller.grid.rowsAboutToBeRemoved.connect(controller.close_all)
    assert not controller.reopen_tiles("clip")
    assert controller.grid.occupied == 0


def test_other_instance_changes_dimensions_only_for_the_next_grid(folder_controller):
    from multi_tile_player.app import SettingsController

    controller, store = folder_controller
    assert controller.open_tiles("clip")
    other = SettingsController(store)
    assert other.update("rows", "2") and other.update("cols", "3")
    assert controller.update("seek_seconds", "12")
    assert (controller.values["cols"], controller.values["rows"]) == ("4", "4")
    assert (store.load().cols, store.load().rows) == (3, 2)
    controller.grid.close_all()
    assert (controller.values["cols"], controller.values["rows"]) == ("3", "2")
    assert controller.open_tiles("clip")
    assert controller.grid.dimensions == (3, 2)


@pytest.mark.parametrize("phase", ["loading", "seeking"])
def test_close_during_start_notifications_cannot_restart_the_player(app, phase):
    from multi_tile_player.grid import TileGrid

    class ObservedPlayer(QMediaPlayer):
        def __init__(self, parent):
            super().__init__(parent)
            self.requests = []

        def setSource(self, source):
            self.requests.append(source.toLocalFile())

        def hasVideo(self):
            return True

        def play(self):
            self.requests.append("play")

    grid = TileGrid(player_factory=lambda parent: TilePlayback(parent, player_factory=ObservedPlayer))
    assert grid.fill(videos(1), 1, 1, "random", 0) == 1
    tile = grid.tile_at(0)
    assert tile is not None
    players = []

    def cancel_on_notification():
        if tile.state == phase:
            players.append(tile.findChild(ObservedPlayer))
            grid.close_all()

    tile.changed.connect(cancel_on_notification)
    try:
        grid.attach(tile, QVideoSink(tile))
        if phase == "seeking":
            player = tile.findChild(ObservedPlayer)
            player.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.LoadedMedia)
        assert grid.occupied == 0 and not grid.busy
        assert players[0].requests[-1] == ""
        assert "play" not in players[0].requests
    finally:
        grid.close_all()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
