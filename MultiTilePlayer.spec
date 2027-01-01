# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path, PureWindowsPath

root = Path(SPECPATH)
package = root / "multi_tile_player"


def used_runtime(entry):
    destination = PureWindowsPath(entry[0])
    # The Qt QML hook gathers every installed module. The player only uses
    # QtQuick and QtMultimedia and never loads a browser or web view.
    web_modules = {"qtwebengine", "qtwebview"}
    web_prefixes = ("qt6webengine", "qt6webview")
    return not (
        web_modules.intersection(part.lower() for part in destination.parts)
        or destination.name.lower().startswith(web_prefixes)
    )


a = Analysis(
    [str(package / "__main__.py")],
    pathex=[str(root)],
    hiddenimports=["win32timezone"],
    datas=[
        (str(package / "Main.qml"), "multi_tile_player"),
        (str(package / "MultiTilePlayer.ico"), "multi_tile_player"),
    ],
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MultiTilePlayer",
    icon=str(package / "MultiTilePlayer.ico"),
    console=False,
    upx=False,
)

bundle = COLLECT(
    exe,
    [entry for entry in a.binaries if used_runtime(entry)],
    [entry for entry in a.datas if used_runtime(entry)],
    upx=False,
    name="MultiTilePlayer",
)
