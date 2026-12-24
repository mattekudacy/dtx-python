"""Entry point of the installed app (PyInstaller freezes this file).

It differs from the `drumgame` command in two ways: secure downloads use the
certificates shipped in the app, and `--self-check` tests the finished build.
"""

import os
import sys
import traceback
from pathlib import Path


def use_bundled_certificates() -> None:
    """Python looks for certificates where they were on the build machine, which
    is not where a player has them. Windows keeps its own store and needs no help."""
    if sys.platform != "win32" and "SSL_CERT_FILE" not in os.environ:
        import certifi

        os.environ["SSL_CERT_FILE"] = certifi.where()


def self_check() -> None:
    """Raise if this build lacks something the game needs to start."""
    import ssl

    import check_package
    import miniaudio  # noqa: F401  (imported to prove the native library loads)
    import pygame
    import rtmidi

    from drumgame import main

    notices = Path(getattr(sys, "_MEIPASS", ".")) / "THIRD_PARTY_LICENSES.txt"
    if not notices.is_file() or "pygame-ce" not in notices.read_text(encoding="utf-8"):
        raise RuntimeError("the third-party license notices are missing from the build")
    if check_package.main() != 0:
        raise RuntimeError("data files are missing from the build")
    if main.version() == "dev":
        raise RuntimeError("the build does not know its version")
    if not rtmidi.get_compiled_api():
        raise RuntimeError("the MIDI library was built with no system support")
    if not ssl.create_default_context().get_ca_certs():
        raise RuntimeError("no certificates: song downloads would fail")

    from drumgame.game import svg
    from drumgame.game.display import open_display

    main.init_pygame()
    open_display(960, 540, False)
    svg.load("emblem", (64, 64))
    pygame.display.flip()
    pygame.quit()


def run() -> int:
    use_bundled_certificates()
    if "--self-check" not in sys.argv:
        from drumgame.main import main

        return main()
    # The Windows app has no console, so the result can also go to a file.
    report = os.environ.get("DRUMFREAKS_CHECK_REPORT")
    try:
        self_check()
        text, code = "self-check ok", 0
    except Exception:
        text, code = traceback.format_exc(), 1
    print(text)
    if report:
        with open(report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return code


if __name__ == "__main__":
    sys.exit(run())
