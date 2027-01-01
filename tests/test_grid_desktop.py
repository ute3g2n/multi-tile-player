import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires the Windows interactive desktop")
@pytest.mark.parametrize("side", [2, 4])
def test_native_tiles_have_independent_audio_and_refill(tmp_path, side):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is needed to generate synthetic video and a test tone")
    media = tmp_path / "synthetic"
    media.mkdir()
    clip = media / "synthetic-0.mp4"
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=blue:s=160x90:r=10:d=20",
        "-f", "lavfi", "-i", "sine=frequency=643:sample_rate=48000:duration=20,volume=0.01",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip),
    ], check=True, capture_output=True, timeout=25)
    for index in range(1, side * side + 2):
        shutil.copyfile(clip, media / f"synthetic-{index}.mp4")

    environment = dict(os.environ, QT_QPA_PLATFORM="windows", QT_MEDIA_BACKEND="ffmpeg")
    environment.pop("QT_QUICK_BACKEND", None)
    probe = Path(__file__).with_name("grid_desktop_probe.py")
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", "import runpy, sys; runpy.run_path(sys.argv.pop(1), run_name='__main__')",
         str(probe), str(media), str(tmp_path / "settings.json"), str(side)],
        env=environment, capture_output=True, encoding="utf-8", errors="replace", timeout=45,
    )
    assert result.returncode == 0, result.stderr + result.stdout
