"""Reserve row-major tile slots and manage independent in-app players."""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import islice
from math import isfinite
from typing import Any, cast

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPersistentModelIndex, Property, Qt, QTimer, Signal, Slot

from .candidates import Candidate
from .playback import TilePlayback, start_position
from .settings import integer, positive_seconds

SLOT_ROLE = Qt.ItemDataRole.UserRole + 1
CONTROLLER_ROLE = SLOT_ROLE + 1
OPENING_PENDING_ROLE = CONTROLLER_ROLE + 1
OPENING_QUEUED_ROLE = OPENING_PENDING_ROLE + 1
MOVING_PENDING_ROLE = OPENING_QUEUED_ROLE + 1
MOVING_QUEUED_ROLE = MOVING_PENDING_ROLE + 1
MAX_CONCURRENT_OPENS = 5
WHEEL_DETENT = 120
Sample = Callable[[Sequence[Candidate], int], list[Candidate]]


@dataclass(eq=False)
class Reservation:
    number: int
    candidate: Candidate
    tile: TilePlayback
    mode: str
    minutes: int
    attached: bool = False
    started: bool = False
    pending: bool = True
    wheel_angle: int = 0


@dataclass(frozen=True)
class SeekRequest:
    target: int
    pause: bool = False


class TileGrid(QAbstractListModel):
    changed = Signal()
    dimensionsChanged = Signal()
    transportMessageChanged = Signal()

    def __init__(
        self, parent: QObject | None = None,
        player_factory: Callable[[QObject], TilePlayback] = TilePlayback,
        sample: Sample = random.sample,
    ):
        super().__init__(parent)
        self._factory = player_factory
        self._sample = sample
        self._slots: list[Reservation] = []
        self._dispatching_open = False
        self._open_dispatch = QTimer(self)
        self._open_dispatch.setSingleShot(True)
        self._open_dispatch.timeout.connect(self._dispatch_open)
        self._messages: list[str] = []
        self._transport_message = ""
        self._group_seeks: dict[Reservation, SeekRequest] = {}
        self._active_seek: Reservation | None = None
        self._active_request: SeekRequest | None = None
        self._move_preview: dict[Reservation, SeekRequest] = {}
        self.move_preview_generation = 0
        self._seek_dispatch = QTimer(self)
        self._seek_dispatch.setSingleShot(True)
        self._seek_dispatch.timeout.connect(self._dispatch_seek)
        self._preparing_move = False
        self._mutating = False
        self._deferred_end = False
        self._deferred_removals: dict[Reservation, str] = {}
        self.dimensions: tuple[int, int] | None = None

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._slots)

    def roleNames(self) -> dict[int, Any]:
        return {
            SLOT_ROLE: b"slotNumber",
            CONTROLLER_ROLE: b"tileController",
            OPENING_PENDING_ROLE: b"openingPending",
            OPENING_QUEUED_ROLE: b"openingQueued",
            MOVING_PENDING_ROLE: b"movingPending",
            MOVING_QUEUED_ROLE: b"movingQueued",
        }

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._slots):
            return None
        slot = self._slots[index.row()]
        if role == SLOT_ROLE:
            return slot.number
        if role == CONTROLLER_ROLE:
            return slot.tile
        if role == OPENING_PENDING_ROLE:
            return slot.pending
        if role == OPENING_QUEUED_ROLE:
            return slot.pending and not slot.started
        if role == MOVING_PENDING_ROLE:
            return self._slot_moving(slot)
        if role == MOVING_QUEUED_ROLE:
            return self._move_queued(slot)
        return None

    @Property(int, notify=changed)
    def occupied(self) -> int:
        return len(self._slots)

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._mutating or any(slot.pending for slot in self._slots)

    @Property(bool, notify=changed)
    def hasReadyTiles(self) -> bool:
        return any(not slot.pending for slot in self._slots)

    @Property(bool, notify=changed)
    def anyPlaying(self) -> bool:
        return any(not slot.pending and slot.tile.wants_playback() for slot in self._slots)

    @Property(bool, notify=changed)
    def movePreview(self) -> bool:
        return bool(self._move_preview)

    @Property(bool, notify=changed)
    def moving(self) -> bool:
        return (
            bool(self._move_preview)
            or (self._active_request is not None and self._active_request.pause)
            or any(request.pause for request in self._group_seeks.values())
        )

    def _move_queued(self, slot: Reservation) -> bool:
        request = self._group_seeks.get(slot)
        return request is not None and request.pause

    def _slot_moving(self, slot: Reservation) -> bool:
        return (
            slot in self._move_preview or self._move_queued(slot)
            or (self._active_seek is slot and self._active_request is not None and self._active_request.pause)
        )

    def _notify_move(self, slots: Sequence[Reservation]) -> None:
        for slot in slots:
            if slot in self._slots:
                index = self.index(self._slots.index(slot), 0)
                self.dataChanged.emit(index, index, [MOVING_PENDING_ROLE, MOVING_QUEUED_ROLE])
        self.changed.emit()

    @Property(str, notify=changed)
    def message(self) -> str:
        return " ／ ".join(self._messages)

    @Property(str, notify=transportMessageChanged)
    def transportMessage(self) -> str:
        return self._transport_message

    def _report_transport(self, message: str) -> None:
        if message != self._transport_message:
            self._transport_message = message
            self.transportMessageChanged.emit()

    @Slot()
    def toggle_all(self) -> None:
        if self.moving:
            return
        tiles = [slot.tile for slot in self._slots if not slot.pending]
        playing = not self.anyPlaying
        for tile in tiles:
            tile.set_playing(playing)

    @Slot(str, int)
    def seek_all(self, draft: str, direction: int) -> None:
        seconds = positive_seconds(draft)
        if self.moving or seconds is None or direction not in (-1, 1):
            return
        self._report_transport("")
        delta = direction * seconds * 1000
        for slot in self._slots:
            if not slot.pending:
                self._group_seeks[slot] = SeekRequest(self._relative_target(slot, delta))
        self._dispatch_if_idle()

    @Slot(str, str)
    def move_to_start(self, mode: str, draft: str) -> None:
        if self.request_move(mode, draft):
            self.finish_move_preview()

    @Slot(str, str, result=bool)
    def request_move(self, mode: str, draft: str) -> bool:
        if mode not in ("random", "from_start", "from_end") or self.busy or self.moving or self._preparing_move:
            return False
        minutes = 0
        if mode != "random":
            try:
                minutes = integer(draft)
            except ValueError:
                return False
            if minutes < 0:
                return False
        slots = [slot for slot in self._slots if not slot.pending]
        if not slots:
            return False
        self.move_preview_generation += 1
        for slot in slots:
            duration = int(cast(float, slot.tile.durationMs))
            target = start_position(duration, mode, minutes).position_ms
            self._move_preview[slot] = SeekRequest(target, pause=True)
        self._notify_move(slots)
        return True

    @Slot()
    def finish_move_preview(self) -> None:
        if not self._move_preview:
            return
        # Pausing a tile can synchronously notify the grid and change its
        # reservations. Publish the complete request before emitting signals.
        requests, self._move_preview = self._move_preview, {}
        self._preparing_move = True
        try:
            self._group_seeks.update(requests)
            self._notify_move(list(requests))
            self._report_transport("")
            for slot in requests:
                if slot in self._slots:
                    slot.tile.set_playing(False)
        finally:
            self._preparing_move = False
        self._dispatch_if_idle()

    @Slot(int, float, result=bool)
    def seek_tile(self, number: int, position_ms: float) -> bool:
        slot = self._at(number)
        if slot is None or slot.pending or self._slot_moving(slot) or not isfinite(position_ms):
            return False
        if not slot.tile.can_seek():
            self._report_transport(f"{slot.tile.name}: シークできません。")
            return False
        self._queue_tile_seek(slot, int(position_ms))
        return True

    def _queue_tile_seek(self, slot: Reservation, target: int) -> None:
        self._report_transport("")
        if self._active_seek is slot and target == slot.tile.relative_target(0):
            self._group_seeks.pop(slot, None)
            return
        self._group_seeks[slot] = SeekRequest(target)
        self._dispatch_if_idle()

    def _relative_target(self, slot: Reservation, delta: int) -> int:
        pending = self._group_seeks.get(slot)
        return slot.tile.relative_target(delta, pending.target if pending else None)

    def _dispatch_if_idle(self) -> None:
        if not self._seek_dispatch.isActive():
            self._dispatch_seek()

    def _dispatch_seek(self) -> None:
        if self._active_seek is not None or self._preparing_move or self.movePreview:
            return
        while self._group_seeks and self._active_seek is None:
            slot = next(iter(self._group_seeks))
            request = self._group_seeks.pop(slot)
            if slot not in self._slots:
                continue
            self._active_seek = slot
            self._active_request = request
            if request.pause:
                self._notify_move([slot])
                if self._active_seek is not slot:
                    return
            if not slot.tile.seek(request.target, pause=request.pause):
                message = f"{slot.tile.name}: シークできません。"
                self._report_transport(" ／ ".join(filter(None, (self._transport_message, message))))
                self._clear_active_seek(slot)
            elif self._active_seek is slot and slot.tile.state != "seeking":
                self._clear_active_seek(slot)
            if self._seek_dispatch.isActive():
                return

    def _finish_seek(self, slot: Reservation) -> None:
        if self._active_seek is slot:
            # Let the current decoder and its frame handler return before
            # asking the next backend to seek.
            if self._group_seeks:
                self._seek_dispatch.start(0)
            self._clear_active_seek(slot)

    def _clear_active_seek(self, slot: Reservation) -> None:
        if self._active_seek is slot:
            request, self._active_request = self._active_request, None
            self._active_seek = None
            if request is not None and request.pause and slot in self._slots:
                self._notify_move([slot])

    @Slot(int, int, str, result=bool)
    def wheel_tile(self, number: int, angle: int, draft: str) -> bool:
        slot = self._at(number)
        if slot is None or slot.pending or self._slot_moving(slot) or not angle:
            return False
        seconds = positive_seconds(draft)
        if seconds is None:
            slot.wheel_angle = 0
            return True
        total = slot.wheel_angle + angle
        steps, remaining = divmod(abs(total), WHEEL_DETENT)
        sign = 1 if total >= 0 else -1
        slot.wheel_angle = sign * remaining
        if steps:
            delta = -sign * steps * seconds * 1000
            self._queue_tile_seek(slot, self._relative_target(slot, delta))
        return True

    def can_fill(self, capacity: int) -> bool:
        return not self.busy and not self.moving and len(self._slots) < capacity

    def _at(self, number: int) -> Reservation | None:
        return next((slot for slot in self._slots if slot.number == number), None)

    def tile_at(self, number: int) -> TilePlayback | None:
        slot = self._at(number)
        return slot.tile if slot is not None else None

    def slot_state(self, number: int) -> str:
        slot = self._at(number)
        if slot is None:
            return "empty"
        if slot.pending:
            return "reserved"
        return "ended" if slot.tile.state == "ended" else "ready"

    def fill(
        self, candidates: Sequence[Candidate], cols: int, rows: int, mode: str, minutes: int,
    ) -> int:
        if self.dimensions is not None:
            cols, rows = self.dimensions
        capacity = cols * rows
        if not self.can_fill(capacity):
            return 0
        taken_ids = {slot.candidate.source_id for slot in self._slots}
        taken_numbers = {slot.number for slot in self._slots}
        unused: dict[str, Candidate] = {}
        for candidate in candidates:
            if candidate.source_id not in taken_ids:
                unused.setdefault(candidate.source_id, candidate)
        previous_count = len(self._slots)
        free = capacity - previous_count
        count = min(free, len(unused))
        self._messages = [f"候補不足: {free - count} 枠が空いています。"] if count < free else []
        if count == 0:
            self.changed.emit()
            return 0

        open_numbers = islice((i for i in range(capacity) if i not in taken_numbers), count)
        selected = self._sample(tuple(unused.values()), count)
        added = [
            Reservation(number, candidate, self._factory(self), mode, minutes)
            for number, candidate in zip(open_numbers, selected, strict=True)
        ]
        for slot in added:
            slot.tile.changed.connect(lambda slot=slot: self._tile_changed(slot))
        new_layout = self.dimensions is None
        self._mutating = True
        self.beginInsertRows(QModelIndex(), previous_count, previous_count + count - 1)
        self.dimensions = (cols, rows)
        self._slots.extend(added)
        self.endInsertRows()
        if self._finish_model_change():
            return 0
        if new_layout and self._slots:
            self.dimensionsChanged.emit()
        self.changed.emit()
        self._dispatch_open()
        return count

    @Slot(QObject, QObject)
    def attach(self, tile: QObject, output: QObject) -> None:
        slot = next((entry for entry in self._slots if entry.tile is tile), None)
        if slot is None or slot.attached:
            return
        slot.tile.attach_output(output)
        slot.attached = True
        if not self._open_dispatch.isActive():
            self._dispatch_open()

    def _dispatch_open(self) -> None:
        if self._mutating or self._dispatching_open:
            return
        self._dispatching_open = True
        try:
            while sum(slot.started and slot.pending for slot in self._slots) < MAX_CONCURRENT_OPENS:
                slot = next((slot for slot in self._slots if not slot.started), None)
                if slot is None or not slot.attached:
                    return
                self._start_open(slot)
        finally:
            self._dispatching_open = False

    def _start_open(self, slot: Reservation) -> None:
        slot.started = True
        index = self.index(self._slots.index(slot), 0)
        self.dataChanged.emit(index, index, [OPENING_QUEUED_ROLE])
        if slot not in self._slots:
            return
        candidate = slot.candidate
        if not slot.tile.open_media(candidate.path, candidate.entry_name, slot.mode, slot.minutes):
            self._remove(slot, f"{candidate.entry_name}: 再生を開始できませんでした。")

    def _schedule_open(self) -> None:
        # Let a decoder or model notification return before opening the next video.
        if not self._dispatching_open and not self._open_dispatch.isActive() and any(
            not slot.started for slot in self._slots
        ):
            self._open_dispatch.start(0)

    def _tile_changed(self, slot: Reservation) -> None:
        if slot not in self._slots:
            return
        if slot.tile.state == "failed":
            self._remove(slot, cast(str, slot.tile.message))
            return
        if slot.tile.state != "seeking":
            self._finish_seek(slot)
        if slot.pending and slot.started and slot.tile.state in ("playing", "paused", "ended"):
            slot.pending = False
            index = self.index(self._slots.index(slot), 0)
            self.dataChanged.emit(index, index, [OPENING_PENDING_ROLE])
            self._schedule_open()
        self.changed.emit()

    def _remove(self, slot: Reservation, message: str = "") -> None:
        if slot not in self._slots:
            return
        if self._mutating:
            self._deferred_removals[slot] = message or self._deferred_removals.get(slot, "")
            return
        row = self._slots.index(slot)
        self._mutating = True
        self.beginRemoveRows(QModelIndex(), row, row)
        self._slots.pop(row)
        self._move_preview.pop(slot, None)
        self._group_seeks.pop(slot, None)
        self._finish_seek(slot)
        slot.tile.close()
        slot.tile.deleteLater()
        self.endRemoveRows()
        if message:
            self._messages.append(message)
        self._unlock_if_empty()
        if not self._finish_model_change():
            self.changed.emit()
            self._schedule_open()

    def _unlock_if_empty(self) -> None:
        if not self._slots and self.dimensions is not None:
            self.dimensions = None
            self.dimensionsChanged.emit()

    def _finish_model_change(self) -> bool:
        # Qt row notifications are synchronous. Honor their close requests
        # after the current model transaction and before starting added tiles.
        self._mutating = False
        if self._deferred_end:
            self._deferred_end = False
            self._deferred_removals.clear()
            self.close_all()
            return True
        queued, self._deferred_removals = self._deferred_removals, {}
        for slot, message in queued.items():
            self._remove(slot, message)
        return False

    @Slot(int)
    def close_tile(self, number: int) -> None:
        slot = self._at(number)
        if slot is not None:
            self._remove(slot)

    @Slot()
    def close_all(self) -> None:
        if self._mutating:
            self._deferred_end = True
            return
        self._messages.clear()
        self._report_transport("")
        self._group_seeks.clear()
        self._move_preview.clear()
        self._active_seek = None
        self._active_request = None
        self._seek_dispatch.stop()
        self._open_dispatch.stop()
        if self._slots:
            self._mutating = True
            self.beginRemoveRows(QModelIndex(), 0, len(self._slots) - 1)
            slots, self._slots = self._slots, []
            for slot in slots:
                slot.tile.close()
                slot.tile.deleteLater()
            self.endRemoveRows()
            self._unlock_if_empty()
            if self._finish_model_change():
                return
        self.changed.emit()
