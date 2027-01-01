import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows hardware rendering")
@pytest.mark.parametrize("audio_duration", [62, 64])
def test_native_playback_from_requested_frame_and_through_replay(tmp_path, audio_duration):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is needed to generate the synthetic color and audio fixture")
    media = tmp_path / "素材"
    media.mkdir()
    clip = media / "試験 動画.mp4"
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=red:s=320x180:r=10:d=60",
        "-f", "lavfi", "-i", "color=blue:s=320x180:r=10:d=2",
        "-f", "lavfi", "-i", f"sine=frequency=617:sample_rate=48000:duration={audio_duration},volume=0.02",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(clip),
    ], check=True, capture_output=True, timeout=30)

    environment = dict(os.environ, QT_QPA_PLATFORM="windows", QT_MEDIA_BACKEND="ffmpeg", PYTHONIOENCODING="utf-8")
    environment.pop("QT_QUICK_BACKEND", None)
    probe = Path(__file__).with_name("playback_desktop_probe.py")
    result = subprocess.run(
        [sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv.pop(1), run_name='__main__')",
         str(probe), str(clip), str(tmp_path / "settings.json")],
        env=environment, capture_output=True, encoding="utf-8", errors="replace", timeout=35,
    )
    assert result.returncode == 0, result.stderr + result.stdout
