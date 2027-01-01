"""Read-only candidate discovery for the in-app players."""

import os
import re
import stat
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

EXTENSIONS = (".mp4", ".mkv", ".avi", ".mov", ".lnk")
LinkResolver = Callable[[Path], Path | None]


class InvalidFilter(ValueError):
    pass


class IssueReason(StrEnum):
    EMPTY_LINK = "リンク先なし"
    BROKEN_LINK = "壊れたリンク"
    ACCESS_DENIED = "アクセス拒否"
    MISSING_TARGET = "対象が見つからない"
    UNREADABLE_TARGET = "対象を読み込めない"


@dataclass(frozen=True)
class Candidate:
    source_id: str
    path: Path
    entry_name: str


@dataclass(frozen=True)
class CandidateIssue:
    entry_name: str
    reason: IssueReason


@dataclass(frozen=True)
class CandidateScan:
    candidates: tuple[Candidate, ...] = ()
    issues: tuple[CandidateIssue, ...] = ()


def _read_shell_link(path: Path) -> str:
    import pythoncom  # type: ignore[import-not-found, import-untyped]
    from win32com.shell import shell  # type: ignore[import-not-found, import-untyped]

    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink,
    )
    link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
    # Read the Windows path without tracking a moved target or saving the link.
    # Let Shell Link expand Windows environment variables in the target.
    target, _ = link.GetPath(0)
    return str(target)


def windows_link_target(path: Path) -> Path | None:
    if sys.platform != "win32":
        raise OSError("Windows のショートカット解決には Windows が必要です。")

    import pythoncom  # type: ignore[import-not-found, import-untyped]

    pythoncom.CoInitialize()
    try:
        target = _read_shell_link(path.absolute())
    except pythoncom.com_error as error:
        if error.hresult & 0xFFFFFFFF in (0x80070005, 0x80030005):
            raise PermissionError(path) from error
        raise ValueError("ショートカットを読み込めませんでした。") from error
    finally:
        pythoncom.CoUninitialize()
    if not target:
        return None
    return path.absolute().parent / Path(target)


def _read_candidate(entry: Path, resolver: LinkResolver) -> Candidate | IssueReason | None:
    is_link = entry.name.lower().endswith(".lnk")
    try:
        if not stat.S_ISREG(entry.stat().st_mode):
            return None
        target = resolver(entry) if is_link else entry
    except PermissionError:
        return IssueReason.ACCESS_DENIED
    except (OSError, ValueError):
        return IssueReason.BROKEN_LINK if is_link else IssueReason.UNREADABLE_TARGET
    if target is None:
        return IssueReason.EMPTY_LINK

    try:
        path = target.resolve(strict=True)
        if not stat.S_ISREG(path.stat().st_mode):
            return IssueReason.UNREADABLE_TARGET
        # Access is checked read-only; format and decoder checks belong to playback.
        with path.open("rb"):
            pass
    except FileNotFoundError:
        return IssueReason.MISSING_TARGET
    except PermissionError:
        return IssueReason.ACCESS_DENIED
    except (OSError, RuntimeError, ValueError):
        return IssueReason.UNREADABLE_TARGET
    return Candidate(os.path.normcase(str(path)), path, entry.name)


def scan_candidates(
    folder: Path, expression: str, resolver: LinkResolver = windows_link_target,
) -> CandidateScan:
    try:
        pattern = re.compile(expression)
    except (re.error, OverflowError, RecursionError) as error:
        raise InvalidFilter("正規表現の構文が正しくありません。") from error

    candidates: dict[str, Candidate] = {}
    issues: list[CandidateIssue] = []
    for entry in sorted(folder.iterdir(), key=lambda item: (item.name.casefold(), item.name)):
        if not entry.name.lower().endswith(EXTENSIONS) or not pattern.search(entry.name):
            continue
        result = _read_candidate(entry, resolver)
        if isinstance(result, Candidate):
            candidates.setdefault(result.source_id, result)
        elif isinstance(result, IssueReason):
            issues.append(CandidateIssue(entry.name, result))
    return CandidateScan(tuple(candidates.values()), tuple(issues))
