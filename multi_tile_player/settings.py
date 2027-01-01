import json
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLockFile


@dataclass(frozen=True)
class Settings:
    video_folder: str = ""
    filter_text: str = ""
    cols: int = 4
    rows: int = 4
    start_mode: str = "random"
    minutes: int = 0
    seek_seconds: int = 10
    wheel_seconds: int = 10
    filter_history: tuple[str, ...] = ()
    show_seek_bars: bool = False
    show_operation_bar: bool = False


def valid_filter(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        re.compile(value)
    except (re.error, OverflowError, RecursionError):
        return False
    return True


def integer(value: object) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return int(value)
    raise ValueError("整数を入力してください。")


def positive_seconds(value: str) -> int | None:
    try:
        seconds = integer(value)
    except ValueError:
        return None
    return seconds if seconds > 0 else None


def normalized(raw: dict[str, Any], *, legacy: bool = False) -> Settings:
    defaults = Settings()
    values: dict[str, Any] = {}
    for name in ("cols", "rows", "minutes", "seek_seconds", "wheel_seconds"):
        if name not in raw:
            continue
        value = raw[name]
        try:
            number = int(value) if legacy and isinstance(value, str) else value
        except ValueError:
            continue
        minimum = 0 if name == "minutes" else 1
        if type(number) is int and number >= minimum:
            values[name] = number
    if "wheel_seconds" not in raw and "seek_seconds" in values:
        values["wheel_seconds"] = values["seek_seconds"]
    if isinstance(raw.get("video_folder"), str):
        values["video_folder"] = raw["video_folder"]
    expression = raw.get("filter_text")
    if valid_filter(expression):
        values["filter_text"] = expression
    if raw.get("start_mode") in ("random", "from_start", "from_end"):
        values["start_mode"] = raw["start_mode"]
    for name in ("show_seek_bars", "show_operation_bar"):
        if type(raw.get(name)) is bool:
            values[name] = raw[name]
    history = raw.get("filter_history")
    entries = list(history) if isinstance(history, (list, tuple)) else []
    if legacy and expression and valid_filter(expression):
        entries.insert(0, expression)
    values["filter_history"] = tuple(dict.fromkeys(
        entry for entry in entries if entry and valid_filter(entry)
    ))
    return replace(defaults, **values)


def validate(settings: Settings) -> None:
    sanitized = normalized(asdict(settings))
    # Equality alone considers booleans and integers with the same value equal.
    if any(type(value) is not type(getattr(sanitized, name)) or value != getattr(sanitized, name)
           for name, value in asdict(settings).items()):
        raise ValueError("有効な設定値を入力してください。")


def read_settings(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return None
    return raw if isinstance(raw, dict) else None


class SettingsStore:
    def __init__(self, path: Path, legacy_path: Path | None = None):
        self.path = path
        self.legacy_path = legacy_path

    def load(self) -> Settings:
        try:
            return normalized(read_settings(self.path) or {})
        except FileNotFoundError:
            pass
        except OSError:
            return Settings()
        if self.legacy_path is None:
            return Settings()
        try:
            raw = read_settings(self.legacy_path)
        except OSError:
            return Settings()
        if raw is None:
            return Settings()

        migrated = normalized(raw, legacy=True)
        try:
            with self._write_lock():
                try:
                    return normalized(read_settings(self.path) or {})
                except FileNotFoundError:
                    self._write(migrated)
        except OSError:
            # Keep the read-only legacy source available for the next attempt.
            pass
        return migrated

    def save(self, settings: Settings) -> None:
        validate(settings)
        with self._write_lock():
            self._write(settings)

    def update(self, fallback: Settings, edit: Callable[[Settings], Settings]) -> Settings:
        """Apply an edit to the latest settings while holding the write lock."""
        with self._write_lock():
            try:
                current = normalized(read_settings(self.path) or {})
            except FileNotFoundError:
                current = fallback
            updated = edit(current)
            validate(updated)
            if updated != current:
                self._write(updated)
            return updated

    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.path) + ".lock")
        if not lock.tryLock(250):
            raise OSError("Unable to lock settings file")
        try:
            yield
        finally:
            lock.unlock()

    def _write(self, settings: Settings) -> None:
        data = json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n"
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=f".{self.path.name}.", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
