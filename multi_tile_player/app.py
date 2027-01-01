import argparse
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Property, QStandardPaths, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from .settings import SettingsStore, integer, valid_filter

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

    def __init__(self, store: SettingsStore, parent: QObject | None = None):
        super().__init__(parent)
        self._store = store
        self._settings = store.load()
        self._error = ""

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

    def _set_error(self, message: str) -> None:
        if message != self._error:
            self._error = message
            self.errorChanged.emit()

    @Slot(str, "QVariant", result=bool)  # type: ignore[arg-type]
    def update(self, name: str, value: Any) -> bool:
        if name not in self._settings.__dataclass_fields__ or name == "filter_history":
            return False
        try:
            if name in NUMERIC_FIELDS:
                value = integer(value)
            updated = replace(self._settings, **{name: value})
            if name == "filter_text" and value and valid_filter(value):
                history = tuple(entry for entry in updated.filter_history if entry != value)
                updated = replace(updated, filter_history=(value, *history))
            if updated != self._settings or type(value) is not type(getattr(self._settings, name)):
                self._store.save(updated)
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
    engine.setInitialProperties({"settings": controller})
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
