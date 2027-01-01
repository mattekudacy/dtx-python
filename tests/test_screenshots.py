import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_screenshot_script_renders_every_screen_headless(tmp_path):
    out = tmp_path / "img"
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "make_screenshots.py"), "--no-gif", "--out", str(out)],
        capture_output=True, text=True, timeout=180, check=False,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr[-2000:]
    names = {p.name for p in out.iterdir()}
    assert names == {
        "title.png", "menu.png", "training.png", "songs.png", "intro.png", "play.png", "pause.png", "results.png", "stageclear.png", "score.png",
        "settings.png", "warmups.png",
    }  # fmt: skip
    assert all(p.stat().st_size > 10_000 for p in out.iterdir())  # not blank
