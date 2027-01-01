import argparse
import os
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Property, QStandardPaths, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from .candidates import CandidateScan, scan_candidates
from .grid import TileGrid
from .playback import TilePlayback
from .presentation import Taskbar, WindowPresentation
from .settings import Settings, SettingsStore, integer, positive_seconds, valid_filter
from .taskbar import WindowsTaskbar
from .transport_keys import TransportKeys

NUMERIC_FIELDS = {"cols", "rows", "minutes", "seek_seconds", "wheel_seconds"}


def settings_store(path: Path | None = None, legacy_path: Path | None = None) -> SettingsStore:
    if path is None:
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            path = Path(local_app_data) / "MultiTilePlayer" / "settings.json"
        else:
            location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
            path = Path(location) / "MultiTilePlayer" / "settings.json"
        if legacy_path is None:
            legacy_path = Path.cwd() / "config.json"
    return SettingsStore(path, legacy_path)


class SettingsController(QObject):
    changed = Signal()
    errorChanged = Signal()
    candidateStatusChanged = Signal()
    openingChanged = Signal()
    reopenSucceeded = Signal()

    def __init__(
        self, store: SettingsStore, parent: QObject | None = None,
        tile_factory: Callable[[QObject], TilePlayback] = TilePlayback,
    ):
        super().__init__(parent)
        self._store = store
        self._settings = store.load()
        self._error = ""
        self.candidate_scan = CandidateScan()
        self._candidate_status = ""
        self._opening = False
        self._open_cancelled = False
        self._pending_reopen: str | None = None
        self._reopen_preview = False
        self.grid = TileGrid(self, player_factory=tile_factory)
        self.grid.dimensionsChanged.connect(self.changed.emit)
        self._armed_move_generation = 0

    def _dimensions(self) -> tuple[int, int]:
        return self.grid.dimensions or (self._settings.cols, self._settings.rows)

    @Property("QVariantMap", notify=changed)  # type: ignore[arg-type]
    def values(self) -> dict[str, Any]:
        values = asdict(self._settings)
        values["cols"], values["rows"] = self._dimensions()
        # Let QML display integers exactly even outside the range of a JS Number.
        for field in NUMERIC_FIELDS:
            values[field] = str(values[field])
        values["filter_history"] = list(values["filter_history"])
        return values

    @Property(str, notify=errorChanged)
    def error(self) -> str:
        return self._error

    @Property(str, notify=candidateStatusChanged)
    def candidateStatus(self) -> str:
        return self._candidate_status

    @Slot(result=QUrl)
    def video_folder_location(self) -> QUrl:
        saved = self._settings.video_folder
        if saved.strip():
            folder = Path(saved)
            try:
                if folder.is_dir():
                    return QUrl.fromLocalFile(str(folder.absolute()))
            except OSError:
                pass
        return QUrl.fromLocalFile(str(Path.home()))

    @Slot(QUrl, result=bool)
    def select_video_folder(self, folder: QUrl) -> bool:
        local_path = folder.toLocalFile()
        if not local_path:
            return False
        return self.update("video_folder", str(Path(local_path)))

    @Slot(str, result=bool)
    def open_candidates(self, expression: str) -> bool:
        if not self.update("filter_text", expression):
            return False
        try:
            if not self._settings.video_folder.strip():
                raise FileNotFoundError
            result = scan_candidates(Path(self._settings.video_folder), expression)
        except PermissionError:
            self._set_error("動画フォルダーへのアクセスが拒否されました。")
            return False
        except (FileNotFoundError, NotADirectoryError):
            self._set_error("動画フォルダーを指定してください。")
            return False
        except (OSError, ValueError):
            self._set_error("動画フォルダーを読み込めませんでした。")
            return False
        self.candidate_scan = result
        counts = Counter(issue.reason for issue in result.issues)
        self._candidate_status = " ／ ".join(f"{reason.value} {count} 件" for reason, count in counts.items())
        self.candidateStatusChanged.emit()
        return True

    @Slot(str, result=bool)
    def filter_valid(self, expression: str) -> bool:
        return valid_filter(expression)

    @Slot(str, result=bool)
    def seconds_valid(self, draft: str) -> bool:
        return positive_seconds(draft) is not None

    @Slot(str, result=bool)
    def minutes_valid(self, draft: str) -> bool:
        try:
            return integer(draft) >= 0
        except ValueError:
            return False

    @Slot(str, str, int, result=bool)
    def step_seconds(self, field: str, draft: str, direction: int) -> bool:
        if field not in ("seek_seconds", "wheel_seconds") or direction not in (-1, 1):
            return False
        seconds = positive_seconds(draft)
        if seconds is None:
            seconds = getattr(self._settings, field)
        return self.update(field, max(1, seconds + direction * 5))

    @Property(bool, notify=openingChanged)
    def opening(self) -> bool:
        return self._opening

    @Property(bool, notify=openingChanged)
    def reopenPreview(self) -> bool:
        return self._reopen_preview

    @Slot(str, result=bool)
    def request_reopen(self, expression: str) -> bool:
        if self._opening or self.grid.busy or self.grid.moving or not self.grid.hasReadyTiles:
            return False
        self._opening = True
        self._open_cancelled = False
        self._pending_reopen = expression
        self._reopen_preview = True
        self.openingChanged.emit()
        return True

    @Slot()
    def finish_reopen_preview(self) -> None:
        expression, self._pending_reopen = self._pending_reopen, None
        if expression is not None and self._complete_open(expression, reopen=True):
            self.reopenSucceeded.emit()

    def arm_loading_previews(self, window: QQuickWindow) -> None:
        if self._pending_reopen is None and not self.grid.movePreview:
            return
        # afterAnimating runs on the GUI thread before syncing this frame.
        # Start media work on the GUI thread only after drawing this frame.
        delivery = Qt.ConnectionType(
            Qt.ConnectionType.QueuedConnection.value | Qt.ConnectionType.SingleShotConnection.value
            | Qt.ConnectionType.UniqueConnection.value,
        )
        if self._pending_reopen is not None:
            window.afterFrameEnd.connect(self.finish_reopen_preview, delivery)
        if self.grid.movePreview:
            self._arm_move_frame(window)

    def _arm_move_frame(self, window: QQuickWindow) -> None:
        generation = self.grid.move_preview_generation
        if generation == self._armed_move_generation:
            return
        self._armed_move_generation = generation
        once = Qt.ConnectionType(Qt.ConnectionType.QueuedConnection.value | Qt.ConnectionType.SingleShotConnection.value)

        def after_sync() -> None:
            if generation != self.grid.move_preview_generation or not self.grid.movePreview:
                return
            # A previous frame cannot release the move. If the synchronized
            # frame has already ended by now, ask Qt to draw another one.
            window.afterFrameEnd.connect(lambda: self._finish_rendered_move(generation), once)
            window.update()

        window.afterSynchronizing.connect(after_sync, once)

    @Slot(int)
    def _finish_rendered_move(self, generation: int) -> None:
        if generation == self.grid.move_preview_generation:
            self.grid.finish_move_preview()

    @Slot(str, result=bool)
    def open_tiles(self, expression: str) -> bool:
        return self._open_tiles(expression, reopen=False)

    @Slot(str, result=bool)
    def reopen_tiles(self, expression: str) -> bool:
        return self._open_tiles(expression, reopen=True)

    def _open_tiles(self, expression: str, *, reopen: bool) -> bool:
        if self._opening or self.grid.moving:
            return False
        cols, rows = self._dimensions()
        if reopen:
            if self.grid.busy or not self.grid.hasReadyTiles:
                return False
        elif not self.grid.can_fill(cols * rows):
            return False
        self._opening = True
        self._open_cancelled = False
        self.openingChanged.emit()
        return self._complete_open(expression, reopen=reopen)

    def _complete_open(self, expression: str, *, reopen: bool) -> bool:
        try:
            if self._open_cancelled:
                return False
            scanned = self.open_candidates(expression)
            if not scanned or self._open_cancelled:
                return False
            cols, rows = self._dimensions()
            candidates = self.candidate_scan.candidates
            settings = self._settings
            if reopen:
                if self.grid.busy or not self.grid.hasReadyTiles:
                    return False
                self.grid.close_all()
                if self._open_cancelled:
                    return False
            self.grid.fill(candidates, cols, rows, settings.start_mode, settings.minutes)
            return not self._open_cancelled
        finally:
            self._opening = False
            self._reopen_preview = False
            self.openingChanged.emit()

    @Slot()
    def close_all(self) -> None:
        self._open_cancelled = self._opening
        if self._pending_reopen is not None:
            self._pending_reopen = None
            self._opening = False
            self._reopen_preview = False
            self.grid.close_all()
            self.openingChanged.emit()
        else:
            self.grid.close_all()

    def _set_error(self, message: str) -> None:
        if message != self._error:
            self._error = message
            self.errorChanged.emit()

    @Slot(str, "QVariant", result=bool)  # type: ignore[arg-type]
    def update(self, name: str, value: Any) -> bool:
        if name not in self._settings.__dataclass_fields__ or name == "filter_history":
            return False
        if name in ("cols", "rows") and self.grid.dimensions is not None:
            self._set_error("分割数を変更するには、動画をすべて閉じてください。")
            return False
        if name == "filter_text" and not valid_filter(value):
            self._set_error("正規表現の構文が正しくありません。")
            return False

        def edit(current: Settings) -> Settings:
            updated = replace(current, **{name: value})
            if name == "filter_text" and value:
                history = tuple(entry for entry in updated.filter_history if entry != value)
                return replace(updated, filter_history=(value, *history))
            return updated

        try:
            if name in NUMERIC_FIELDS:
                value = integer(value)
            updated = self._store.update(self._settings, edit)
        except ValueError as error:
            self._set_error(str(error))
            return False
        except OSError:
            self._set_error("設定を保存できませんでした。")
            return False
        self._set_error("")
        if updated != self._settings:
            self._settings = updated
            self.changed.emit()
        return True


def create_engine(store: SettingsStore, *, taskbar: Taskbar | None = None) -> QQmlApplicationEngine:
    engine = QQmlApplicationEngine()
    controller = SettingsController(store, engine)
    if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
        # Keep hardware decoding available while avoiding a stall during 16-tile seeks.
        os.environ.setdefault("QT_DISABLE_HW_TEXTURES_CONVERSION", "1")
        if taskbar is None:
            taskbar = WindowsTaskbar()
    presentation = WindowPresentation(engine, controller.close_all, taskbar)
    engine.setInitialProperties({"settings": controller, "grid": controller.grid, "presentation": presentation})
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().with_name("Main.qml"))))
    for window in engine.rootObjects():
        if isinstance(window, QQuickWindow):
            TransportKeys(window, controller.grid)
            presentation.attach(window)

            window.afterAnimating.connect(lambda window=window: controller.arm_loading_previews(window))
    return engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-Tile Player (Qt)")
    parser.add_argument("--settings", type=Path, help="Qt settings file")
    parser.add_argument("--legacy-settings", type=Path, help="read-only legacy config.json")
    args = parser.parse_args(argv)
    store = settings_store(args.settings, args.legacy_settings)
    if store.legacy_path is not None and store.path.resolve() == store.legacy_path.resolve():
        parser.error("Qt and legacy settings must use different files.")
    app = QGuiApplication([sys.argv[0]])
    app.setApplicationName("MultiTilePlayer")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("MultiTilePlayer.ico"))))
    engine = create_engine(store)
    if not engine.rootObjects():
        return 1
    return app.exec()
