import os
import sys

import pytest


@pytest.mark.unit
@pytest.mark.parametrize(("expression", "names"), [
    ("", {".mp4", "Clip.MP4", "small.mkv", "old.avi", "wide.mov", "名前 リンク.LNK"}),
    ("Clip", {"Clip.MP4"}), ("clip", set()), ("(?i)clip", {"Clip.MP4"}),
    ("名前", {"名前 リンク.LNK"}), ("target", set()),
])
def test_scan_filters_direct_files_by_entry_name(tmp_path, expression, names):
    from multi_tile_player.candidates import scan_candidates

    folder = tmp_path / "library"
    folder.mkdir()
    target = tmp_path / "the target.bin"
    target.touch()
    for name in (".mp4", "Clip.MP4", "small.mkv", "old.avi", "wide.mov", "名前 リンク.LNK", "text.txt"):
        (folder / name).touch()
    (folder / "folder.mp4").mkdir()
    (folder / "folder.mp4" / "nested.mp4").touch()
    calls = []

    def resolve(path):
        calls.append(path.name)
        return target

    result = scan_candidates(folder, expression, resolve)
    assert {candidate.entry_name for candidate in result.candidates} == names
    assert calls == (["名前 リンク.LNK"] if "名前 リンク.LNK" in names else [])
    assert not result.issues


@pytest.mark.unit
def test_invalid_pattern_fails_before_resolving_links(tmp_path):
    from multi_tile_player.candidates import InvalidFilter, scan_candidates

    (tmp_path / "test.lnk").touch()

    def unexpected(_path):
        pytest.fail("invalid pattern must stop enumeration")

    with pytest.raises(InvalidFilter):
        scan_candidates(tmp_path, "[", unexpected)


@pytest.mark.unit
def test_scan_deduplicates_resolved_paths_and_keeps_distinct_copies(tmp_path):
    from multi_tile_player.candidates import scan_candidates

    target = tmp_path / "元 動画.mp4"
    target.touch()
    (tmp_path / "duplicate-copy.mp4").touch()
    (tmp_path / "a.lnk").touch()
    (tmp_path / "b.lnk").touch()
    (tmp_path / "sub").mkdir()
    case_alias = target.with_name("元 動画.MP4") if os.name == "nt" else target
    links = {"a.lnk": case_alias, "b.lnk": tmp_path / "sub" / ".." / target.name}
    result = scan_candidates(tmp_path, "", lambda path: links[path.name])
    assert len(result.candidates) == 2
    assert {item.path for item in result.candidates} == {target.resolve(), tmp_path / "duplicate-copy.mp4"}
    assert len({item.source_id for item in result.candidates}) == 2
    assert not result.issues


@pytest.mark.unit
def test_scan_classifies_link_and_target_failures(tmp_path):
    from multi_tile_player.candidates import IssueReason, scan_candidates

    targets = tmp_path / "targets"
    targets.mkdir()
    for name in ("empty", "bad", "denied", "gone", "directory"):
        (tmp_path / f"{name}.lnk").touch()

    def resolve(path):
        match path.stem:
            case "empty":
                return None
            case "bad":
                raise ValueError("test malformed link")
            case "denied":
                raise PermissionError("test denied")
            case "gone":
                return targets / "missing.avi"
            case _:
                return targets

    result = scan_candidates(tmp_path, "", resolve)
    assert not result.candidates
    assert {issue.entry_name: issue.reason for issue in result.issues} == {
        "empty.lnk": IssueReason.EMPTY_LINK,
        "bad.lnk": IssueReason.BROKEN_LINK,
        "denied.lnk": IssueReason.ACCESS_DENIED,
        "gone.lnk": IssueReason.MISSING_TARGET,
        "directory.lnk": IssueReason.UNREADABLE_TARGET,
    }


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Shell Link")
def test_windows_shell_link_reads_only_local_unicode_target(tmp_path, monkeypatch):
    import pythoncom
    from win32com.shell import shell

    from multi_tile_player.candidates import IssueReason, scan_candidates, windows_link_target

    monkeypatch.setenv("STEP2_LINK_LITERAL", "unrelated")
    target = tmp_path / "元 $STEP2_LINK_LITERAL.mkv"
    target.write_bytes(b"synthetic test data")
    alias = tmp_path / "別 名.lnk"
    missing = tmp_path / "失効.lnk"
    empty = tmp_path / "空.lnk"
    broken = tmp_path / "破損.lnk"
    broken.write_bytes(b"invalid shortcut")

    def save_link(link, target_path):
        shortcut = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink,
        )
        if target_path is not None:
            shortcut.SetPath(str(target_path))
        shortcut.QueryInterface(pythoncom.IID_IPersistFile).Save(str(link), True)

    pythoncom.CoInitialize()
    try:
        save_link(alias, target)
        save_link(missing, tmp_path / "missing.mkv")
        save_link(empty, None)
    finally:
        pythoncom.CoUninitialize()

    before = alias.read_bytes()
    assert windows_link_target(alias) == target
    assert windows_link_target(empty) is None
    result = scan_candidates(tmp_path, "")
    assert len(result.candidates) == 1
    assert result.candidates[0].path == target
    assert {issue.entry_name: issue.reason for issue in result.issues} == {
        "失効.lnk": IssueReason.MISSING_TARGET, "破損.lnk": IssueReason.BROKEN_LINK,
        "空.lnk": IssueReason.EMPTY_LINK,
    }
    assert alias.read_bytes() == before
    assert target.read_bytes() == b"synthetic test data"


@pytest.mark.unit
def test_open_commits_unbounded_history_and_preserves_last_valid_scan(tmp_path):
    from multi_tile_player.app import SettingsController
    from multi_tile_player.settings import Settings, SettingsStore

    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "entry-123.mp4").touch()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(video_folder=str(folder)))
    controller = SettingsController(store)
    for i in range(125):
        assert controller.update("filter_text", f"entry-{i}")
    assert controller.open_candidates("entry-123")
    assert controller.candidate_scan.candidates[0].entry_name == "entry-123.mp4"
    valid_scan = controller.candidate_scan
    assert not controller.open_candidates("[")
    assert controller.candidate_scan == valid_scan
    assert controller.open_candidates("")
    saved = store.load()
    assert saved.filter_history[0] == "entry-123"
    assert len(saved.filter_history) == 125
    assert "" not in saved.filter_history and "[" not in saved.filter_history


@pytest.mark.unit
@pytest.mark.parametrize(("error", "message"), [
    (PermissionError, "動画フォルダーへのアクセスが拒否されました。"),
    (FileNotFoundError, "動画フォルダーを指定してください。"),
    (OSError, "動画フォルダーを読み込めませんでした。"),
])
def test_open_displays_folder_error_and_can_retry(tmp_path, monkeypatch, error, message):
    from multi_tile_player.app import SettingsController
    from multi_tile_player.settings import Settings, SettingsStore

    library = tmp_path / "library"
    library.mkdir()
    (library / "entry.mp4").touch()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(video_folder=str(library)))
    controller = SettingsController(store)

    def fail(*_args):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr("multi_tile_player.app.scan_candidates", fail)
        assert not controller.open_candidates("entry")
        assert controller.error == message
        assert not controller.candidate_scan.candidates
    assert controller.open_candidates("entry")
    assert not controller.error
    assert controller.candidate_scan.candidates[0].entry_name == "entry.mp4"
