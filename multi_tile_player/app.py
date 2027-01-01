import argparse
import os
import random
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Property, QStandardPaths, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from .candidates import CandidateScan, scan_candidates
from .playback import TilePlayback
from .settings import Settings, SettingsStore, integer, valid_filter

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

    def __init__(self, store: SettingsStore, parent: QObject | None = None):
        super().__init__(parent)
        self._store = store
        self._settings = store.load()
        self._error = ""
        self.candidate_scan = CandidateScan()
        self._candidate_status = ""
        self.playback = TilePlayback(self)

    @Property("QVariantMap", notify=changed)  # type: ignore[arg-type]
    def values(self) -> dict[str, Any]:
        values = asdict(self._settings)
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
        summary = [f"候補 {len(result.candidates)} 件"]
        summary.extend(f"{reason.value} {count} 件" for reason, count in counts.items())
        self._candidate_status = " ／ ".join(summary)
        self.candidateStatusChanged.emit()
        return True

    @Slot()
    def play_candidate(self) -> None:
        if self.playback.state not in ("empty", "failed") or not self.candidate_scan.candidates:
            return
        candidate = random.choice(self.candidate_scan.candidates)
        self.playback.open_media(
            candidate.path, candidate.entry_name, self._settings.start_mode, self._settings.minutes,
        )

    def _set_error(self, message: str) -> None:
        if message != self._error:
            self._error = message
            self.errorChanged.emit()

    @Slot(str, "QVariant", result=bool)  # type: ignore[arg-type]
    def update(self, name: str, value: Any) -> bool:
        if name not in self._settings.__dataclass_fields__ or name == "filter_history":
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


def create_engine(store: SettingsStore) -> QQmlApplicationEngine:
    engine = QQmlApplicationEngine()
    controller = SettingsController(store, engine)
    engine.setInitialProperties({"settings": controller, "playback": controller.playback})
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().with_name("Main.qml"))))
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
    engine = create_engine(store)
    if not engine.rootObjects():
        return 1
    return app.exec()
