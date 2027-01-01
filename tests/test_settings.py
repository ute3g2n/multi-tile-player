import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def settings_types():
    from multi_tile_player.settings import Settings, SettingsStore

    return Settings, SettingsStore


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "qt" / "settings.json", tmp_path / "config.json"


def test_defaults_and_round_trip(settings_types, paths):
    settings, store_type = settings_types
    path, legacy = paths
    store = store_type(path, legacy)
    defaults = store.load()
    assert asdict(defaults) == {
        "video_folder": "", "filter_text": "", "cols": 4, "rows": 4,
        "start_mode": "random", "minutes": 0, "seek_seconds": 10,
        "wheel_seconds": 10, "filter_history": (), "show_seek_bars": False, "show_operation_bar": False,
    }
    assert not path.exists()
    changed = settings("動画 空白", "#", 2, 3, "from_end", 5, 7, 13, ("#",), True, show_operation_bar=True)
    store.save(changed)
    assert store_type(path, legacy).load() == changed
    assert json.loads(path.read_text(encoding="utf-8"))["filter_history"] == ["#"]


def test_legacy_migration_and_new_file_precedence(settings_types, paths):
    settings, store_type = settings_types
    path, legacy = paths
    old = {
        "video_folder": "動画", "cols": "3", "rows": "2", "filter_text": "#",
        "seek_seconds": "17", "screen_width": "4096", "screen_height": "2160",
        "recent_video": "old.mp4", "position": 123, "show_seek_bars": "invalid",
        "filter_history": ["foo", "#", "[", ""],
    }
    legacy.write_text(json.dumps(old), encoding="utf-8")
    before = legacy.read_bytes()
    store = store_type(path, legacy)
    expected = replace(settings(), video_folder="動画", filter_text="#", cols=3,
                       rows=2, seek_seconds=17, wheel_seconds=17, filter_history=("#", "foo"))
    assert store.load() == expected
    assert store_type(path).load() == expected
    assert legacy.read_bytes() == before
    assert set(json.loads(path.read_text(encoding="utf-8"))) == set(asdict(expected))
    store.save(replace(expected, rows=5))
    assert store_type(path, legacy).load().rows == 5


@pytest.mark.parametrize("payload", [b'{"rows":', b'null', b'[]', b'\xff'])
def test_bad_file_is_left_intact(settings_types, paths, payload):
    settings, store_type = settings_types
    path, legacy = paths
    path.parent.mkdir()
    path.write_bytes(payload)
    legacy.write_text('{"rows": "2"}', encoding="utf-8")
    assert store_type(path, legacy).load() == settings()
    assert path.read_bytes() == payload


def test_invalid_fields_use_defaults_independently(settings_types, paths):
    settings, store_type = settings_types
    path, _ = paths
    path.parent.mkdir()
    path.write_text(json.dumps({
        "cols": 0, "rows": -2, "minutes": -1, "seek_seconds": True,
        "wheel_seconds": 0, "start_mode": "bad", "show_seek_bars": 1, "show_operation_bar": "true",
        "filter_text": "[", "video_folder": "valid", "filter_history": ["#", "#", "A", 1],
        "unexpected": "ignored",
    }), encoding="utf-8")
    assert store_type(path).load() == replace(settings(), video_folder="valid", filter_history=("#", "A"))


@pytest.mark.parametrize("change", [
    {"cols": 0}, {"rows": -1}, {"minutes": -1}, {"seek_seconds": 0},
    {"wheel_seconds": -1}, {"show_seek_bars": "true"}, {"filter_text": "["},
    {"start_mode": "bad"}, {"filter_history": ("[",)},
])
def test_invalid_save_preserves_last_settings(settings_types, paths, change):
    settings, store_type = settings_types
    path, _ = paths
    store = store_type(path)
    original = replace(settings(), rows=2)
    store.save(original)
    with pytest.raises(ValueError):
        store.save(replace(original, **change))
    assert store.load() == original


@pytest.mark.parametrize("operation", ["replace", "fsync"])
def test_interrupted_or_failed_save_preserves_last_settings(settings_types, paths, monkeypatch, operation):
    settings, store_type = settings_types
    path, _ = paths
    store = store_type(path)
    original = replace(settings(), rows=2)
    store.save(original)

    def fail(*_args):
        raise OSError("test failure")

    with monkeypatch.context() as patch:
        patch.setattr(f"multi_tile_player.settings.os.{operation}", fail)
        with pytest.raises(OSError, match="test failure"):
            store.save(replace(original, rows=3))
    assert store.load() == original
    assert list(path.parent.iterdir()) == [path]


def test_load_can_retry_migration_after_write_failure(settings_types, paths, monkeypatch):
    _, store_type = settings_types
    path, legacy = paths
    legacy.write_text('{"rows": "2"}', encoding="utf-8")
    store = store_type(path, legacy)

    def fail(*_args):
        raise PermissionError("test failure")

    with monkeypatch.context() as patch:
        patch.setattr("multi_tile_player.settings.os.replace", fail)
        assert store.load().rows == 2
    assert not path.exists()
    assert store.load().rows == 2
    assert store_type(path).load().rows == 2


def test_default_and_explicit_settings_paths_are_separate(settings_types, paths, monkeypatch, tmp_path):
    from multi_tile_player.app import settings_store

    path, legacy = paths
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "application-data"))
    monkeypatch.chdir(tmp_path)
    default = settings_store()
    explicit = settings_store(path)
    assert default.path == tmp_path / "application-data" / "MultiTilePlayer" / "settings.json"
    assert default.legacy_path == legacy
    assert explicit.path == path
    assert explicit.legacy_path is None
    assert isinstance(explicit.path, Path)


def test_legacy_grid_accepts_strings_the_old_integer_parser_used(settings_types, paths):
    _, store_type = settings_types
    path, legacy = paths
    legacy.write_text('{"rows": " +3 ", "cols": " 2 "}', encoding="utf-8")
    settings = store_type(path, legacy).load()
    assert (settings.cols, settings.rows) == (2, 3)


def test_settings_edits_from_two_instances_merge(settings_types, paths):
    from multi_tile_player.app import SettingsController

    _, store_type = settings_types
    path, _ = paths
    first = SettingsController(store_type(path))
    second = SettingsController(store_type(path))
    assert first.update("rows", "3")
    assert second.update("cols", "2")
    settings = store_type(path).load()
    assert (settings.cols, settings.rows) == (2, 3)


def test_blocked_write_lock_preserves_saved_settings(settings_types, paths):
    from PySide6.QtCore import QLockFile

    settings, store_type = settings_types
    path, _ = paths
    store = store_type(path)
    original = replace(settings(), rows=2)
    store.save(original)
    lock = QLockFile(str(path) + ".lock")
    assert lock.tryLock(0)
    try:
        with pytest.raises(OSError):
            store.save(replace(original, rows=3))
        assert store.load() == original
    finally:
        lock.unlock()


def test_controller_retains_saved_value_and_reports_write_failure(settings_types, paths, monkeypatch):
    from multi_tile_player.app import SettingsController

    _, store_type = settings_types
    path, _ = paths
    controller = SettingsController(store_type(path))
    assert controller.update("rows", "3")

    def fail(*_args):
        raise OSError("test failure")

    with monkeypatch.context() as patch:
        patch.setattr("multi_tile_player.settings.os.replace", fail)
        assert not controller.update("rows", "2")
        assert controller.values["rows"] == "3"
        assert controller.error
        assert store_type(path).load().rows == 3

    assert controller.update("rows", "2")
    assert controller.error == ""
    assert store_type(path).load().rows == 2
