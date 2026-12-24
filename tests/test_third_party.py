"""The license notices that go into the installers."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("third_party", ROOT / "packaging/third_party.py")
assert _spec and _spec.loader
third_party = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(third_party)


@pytest.mark.parametrize(
    ("filename", "library"),
    [
        # Linux wheels
        ("pygame_ce.libs/libSDL2_image-2-d6906c81.0.so.0.800.12", "SDL_image"),
        ("pygame_ce.libs/libSDL2-2-50d19f93.0.so.0.3200.10", "SDL"),
        ("pygame_ce.libs/libsharpyuv-f86ac02c.so.0.1.2", "libwebp"),
        ("pygame_ce.libs/libopusfile-96d7a9c0.so.0.4.5", "opusfile"),
        ("python_rtmidi./libjack-5305d520.so.0.1.0", "JACK client library"),
        ("libz.so.1", "zlib"),
        ("libpython3.12.so.1.0", "Python"),
        # Windows
        ("pygame/SDL2_mixer.dll", "SDL_mixer"),
        ("pygame/libjpeg-62.dll", "libjpeg-turbo"),
        ("pygame/portmidi.dll", "PortMidi"),
        ("pygame/freetype.dll", "FreeType"),
        ("python312.dll", "Python"),
        ("libcrypto-3-x64.dll", "OpenSSL"),
        ("libffi-8.dll", "libffi"),
        ("sqlite3.dll", "SQLite"),
        ("VCRUNTIME140_1.dll", "Microsoft C/C++ runtime"),
        ("api-ms-win-crt-heap-l1-1-0.dll", "Microsoft C/C++ runtime"),
        # macOS
        ("pygame/.dylibs/libz.1.3.1.zlib-ng.dylib", "zlib-ng"),
        ("pygame/.dylibs/libbrotlidec.1.2.0.dylib", "Brotli"),
        ("pygame/.dylibs/libfluidsynth.3.5.6.dylib", "FluidSynth"),
        ("libpython3.12.dylib", "Python"),
        ("Python", "Python"),
    ],
)
def test_the_libraries_the_wheels_carry_are_all_recognised(filename, library):
    assert third_party.library_for(filename).name == library


def test_every_text_a_rule_names_is_in_the_repository():
    named = {text for lib in third_party.NATIVE for text in lib.texts}
    named |= set(third_party.PYTHON_PARTS)
    for name in named:
        assert (third_party.TEXTS / "native" / name).stat().st_size > 50, name


def test_an_unknown_library_is_reported(tmp_path):
    entry = ("libsurprise.so.1", str(tmp_path / "libsurprise.so.1"), "BINARY")
    _, _, unknown = third_party.bundled([entry])
    assert len(unknown) == 1 and "libsurprise" in unknown[0]


def test_numpys_own_libraries_come_under_its_license(tmp_path):
    path = tmp_path / "site-packages/numpy/.dylibs/libgfortran.5.dylib"
    packages, _, unknown = third_party.bundled(
        [("numpy/.dylibs/libgfortran.5.dylib", str(path), "BINARY")]
    )
    assert "numpy" in packages and not unknown


def test_pygame_ce_has_a_license_text_although_its_wheel_has_none():
    from importlib.metadata import distribution

    texts = third_party.package_texts(distribution("pygame-ce"))
    assert any("GNU LESSER GENERAL PUBLIC LICENSE" in text for _, text in texts)


def test_the_file_names_each_package_and_carries_the_font_licenses(monkeypatch):
    sdl = third_party.library_for("libSDL2.so")
    found = (["mido", "pygame-ce"], [sdl], [])
    monkeypatch.setattr(third_party, "bundled", lambda entries: found)
    text = third_party.notices([], linux=True)
    for part in ("MIT License", "mido 1.", "pygame-ce 2.", "SDL: Zlib", "AppImage runtime",
                 "SIL OPEN FONT LICENSE", "Kanit"):  # fmt: skip
        assert part in text, part


def test_the_build_stops_when_a_package_has_no_license_text(monkeypatch):
    monkeypatch.setattr(third_party, "bundled", lambda entries: (["mido"], [], []))
    monkeypatch.setattr(third_party, "package_texts", lambda dist: [])
    with pytest.raises(RuntimeError, match="mido has no license file"):
        third_party.notices([])
