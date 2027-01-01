"""Reserve row-major tile slots and manage independent in-app players."""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Any, cast

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPersistentModelIndex, Property, Qt, Signal, Slot

from .candidates import Candidate
from .playback import TilePlayback

SLOT_ROLE = Qt.ItemDataRole.UserRole + 1
CONTROLLER_ROLE = SLOT_ROLE + 1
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


class TileGrid(QAbstractListModel):
    changed = Signal()
    dimensionsChanged = Signal()

    def __init__(
        self, parent: QObject | None = None,
        player_factory: Callable[[QObject], TilePlayback] = TilePlayback,
        sample: Sample = random.sample,
    ):
        super().__init__(parent)
        self._factory = player_factory
        self._sample = sample
        self._slots: list[Reservation] = []
        self._messages: list[str] = []
        self._mutating = False
        self._deferred_end = False
        self._deferred_removals: dict[Reservation, str] = {}
        self.dimensions: tuple[int, int] | None = None

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._slots)

    def roleNames(self) -> dict[int, Any]:
        return {SLOT_ROLE: b"slotNumber", CONTROLLER_ROLE: b"tileController"}

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._slots):
            return None
        slot = self._slots[index.row()]
        if role == SLOT_ROLE:
            return slot.number
        if role == CONTROLLER_ROLE:
            return slot.tile
        return None

    @Property(int, notify=changed)
    def occupied(self) -> int:
        return len(self._slots)

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._mutating or any(slot.pending for slot in self._slots)

    @Property(str, notify=changed)
    def message(self) -> str:
        return " ／ ".join(self._messages)

    def can_fill(self, capacity: int) -> bool:
        return not self.busy and len(self._slots) < capacity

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
        for slot in added:
            self._start(slot)
        return count

    @Slot(QObject, QObject)
    def attach(self, tile: QObject, output: QObject) -> None:
        slot = next((entry for entry in self._slots if entry.tile is tile), None)
        if slot is None or slot.attached:
            return
        slot.tile.attach_output(output)
        slot.attached = True
        if not self._mutating:
            self._start(slot)

    def _start(self, slot: Reservation) -> None:
        if slot not in self._slots or not slot.attached or slot.started:
            return
        slot.started = True
        candidate = slot.candidate
        if not slot.tile.open_media(candidate.path, candidate.entry_name, slot.mode, slot.minutes):
            self._remove(slot, f"{candidate.entry_name}: 再生を開始できませんでした。")

    def _tile_changed(self, slot: Reservation) -> None:
        if slot not in self._slots:
            return
        if slot.tile.state == "failed":
            self._remove(slot, cast(str, slot.tile.message))
        elif slot.pending and slot.tile.state in ("playing", "paused", "ended"):
            slot.pending = False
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
        slot.tile.close()
        slot.tile.deleteLater()
        self.endRemoveRows()
        if message:
            self._messages.append(message)
        self._unlock_if_empty()
        if not self._finish_model_change():
            self.changed.emit()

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
