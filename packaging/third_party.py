"""Write THIRD_PARTY_LICENSES.txt for what an installer actually contains.

`drumfreaks.spec` calls this with the files PyInstaller collected. Python packages
bring their own license files; native libraries are matched against `NATIVE`. A
package or library without a license text stops the build.
"""

import re
import sys
from dataclasses import dataclass
from importlib.metadata import Distribution, distribution, packages_distributions
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEXTS = HERE / "licenses"
FONTS = HERE.parent / "drumgame" / "data" / "fonts"
OUTPUT = "THIRD_PARTY_LICENSES.txt"
OUR_NAME = "drumgame"


@dataclass(frozen=True)
class Library:
    pattern: str  # matched at the start of the file name, lower case, without "lib"
    name: str
    license: str
    source: str
    texts: tuple[str, ...]  # files in licenses/native


def _lib(pattern: str, name: str, spdx: str, source: str, *texts: str) -> Library:
    return Library(pattern, name, spdx, source, texts)


LGPL21 = "lgpl-2.1.txt"
NATIVE = (
    _lib(r"sdl2[-_]image", "SDL_image", "Zlib", "github.com/libsdl-org/SDL_image", "sdl_image.txt"),
    _lib(r"sdl2[-_]mixer", "SDL_mixer", "Zlib", "github.com/libsdl-org/SDL_mixer", "sdl_mixer.txt"),
    _lib(r"sdl2[-_]ttf", "SDL_ttf", "Zlib", "github.com/libsdl-org/SDL_ttf", "sdl_ttf.txt"),
    _lib(r"sdl2", "SDL", "Zlib", "github.com/libsdl-org/SDL", "sdl.txt"),
    _lib(r"freetype", "FreeType", "FTL", "freetype.org", "freetype.txt"),
    _lib(r"harfbuzz", "HarfBuzz", "MIT", "github.com/harfbuzz/harfbuzz", "harfbuzz.txt"),
    _lib(r"png", "libpng", "libpng-2.0", "github.com/pnggroup/libpng", "libpng.txt"),
    _lib(r"jpeg", "libjpeg-turbo", "IJG AND BSD-3-Clause",
         "github.com/libjpeg-turbo/libjpeg-turbo", "libjpeg.txt", "libjpeg-ijg.txt"),
    _lib(r"tiff", "libtiff", "libtiff", "gitlab.com/libtiff/libtiff", "libtiff.txt"),
    _lib(r"(webp|sharpyuv)", "libwebp", "BSD-3-Clause", "github.com/webmproject/libwebp",
         "libwebp.txt"),
    _lib(r"brotli", "Brotli", "MIT", "github.com/google/brotli", "brotli.txt"),
    _lib(r"ogg", "libogg", "BSD-3-Clause", "github.com/xiph/ogg", "libogg.txt"),
    _lib(r"vorbis", "libvorbis", "BSD-3-Clause", "github.com/xiph/vorbis", "libvorbis.txt"),
    _lib(r"opusfile", "opusfile", "BSD-3-Clause", "github.com/xiph/opusfile", "opusfile.txt"),
    _lib(r"opus", "Opus", "BSD-3-Clause", "github.com/xiph/opus", "opus.txt"),
    _lib(r"flac", "FLAC", "BSD-3-Clause", "github.com/xiph/flac", "flac.txt"),
    _lib(r"wavpack", "WavPack", "BSD-3-Clause", "github.com/dbry/WavPack", "wavpack.txt"),
    _lib(r"mpg123", "mpg123", "LGPL-2.1", "mpg123.org", "mpg123.txt", LGPL21),
    _lib(r"fluidsynth", "FluidSynth", "LGPL-2.1", "github.com/FluidSynth/fluidsynth",
         "fluidsynth.txt"),
    _lib(r"sndfile", "libsndfile", "LGPL-2.1", "github.com/libsndfile/libsndfile",
         "libsndfile.txt"),
    _lib(r"xmp", "libxmp", "MIT", "github.com/libxmp/libxmp", "libxmp.txt"),
    _lib(r"portmidi", "PortMidi", "MIT", "github.com/PortMidi/portmidi", "portmidi.txt"),
    _lib(r"jack", "JACK client library", "LGPL-2.1", "github.com/jackaudio/jack2",
         "jack.txt", LGPL21),
    _lib(r"z[.\d]*zlib-ng", "zlib-ng", "Zlib", "github.com/zlib-ng/zlib-ng", "zlib-ng.txt"),
    _lib(r"(z\.|zlib)", "zlib", "Zlib", "zlib.net", "zlib.txt"),
    _lib(r"(crypto|ssl)\b|(crypto|ssl)[-_]", "OpenSSL", "Apache-2.0", "openssl.org",
         "openssl.txt"),
    _lib(r"ffi", "libffi", "MIT", "github.com/libffi/libffi", "libffi.txt"),
    _lib(r"sqlite3", "SQLite", "public domain", "sqlite.org", "sqlite.txt"),
    _lib(r"(vcruntime|msvcp|ucrtbase|concrt|api-ms-win)", "Microsoft C/C++ runtime",
         "Microsoft redistributable", "visualstudio.microsoft.com", "msvc.txt"),
    _lib(r"python(\d|\.dll|$)", "Python", "PSF-2.0", "python.org", "python.txt"),
)  # fmt: skip

# Built into Python itself on some systems, so no file of their own shows them.
PYTHON_PARTS = (
    "python.txt", "python-incorporated.rst", "openssl.txt", "libffi.txt", "zlib.txt",
    "bzip2.txt", "xz.txt", "sqlite.txt",
)  # fmt: skip

Entry = tuple[str, str, str]  # name in the build, file it came from, kind


def library_for(filename: str) -> Library | None:
    stem = Path(filename).name.lower().removeprefix("lib")
    return next((lib for lib in NATIVE if re.match(lib.pattern, stem)), None)


def _inside_packages(path: str) -> list[str]:
    """The parts of `path` below site-packages, or nothing if it is not there."""
    parts = path.replace("\\", "/").split("/")
    for marker in ("site-packages", "dist-packages"):
        if marker in parts:
            return parts[parts.index(marker) + 1 :]
    return []


def bundled(entries: list[Entry]) -> tuple[list[str], list[Library], list[str]]:
    """The packages and native libraries in the build, and whatever is unknown."""
    owners = packages_distributions()
    packages = {"pyinstaller"}  # its bootloader is the program that starts
    libraries: dict[str, Library] = {}
    unknown: list[str] = []
    for name, path, kind in entries:
        below = _inside_packages(path)
        if below:
            top = below[0]
            if top.endswith(".dist-info"):
                packages.add(top.split("-")[0])
                continue
            # "numpy.libs" and "pygame/.dylibs" hold libraries of that package
            module = top.split(".")[0]
            found = owners.get(module)
            if found:
                packages.update(found)
            elif not top.endswith((".libs", ".")) and not (TEXTS / "packages" / top).is_dir():
                unknown.append(f"{name} (from site-packages/{top})")
        if kind != "BINARY":
            continue
        library = library_for(name)
        if library:
            libraries[library.name] = library
        elif below and below[0].split(".")[0] in ("numpy", "scipy_openblas64"):
            continue  # numpy's license file covers what its wheel carries
        else:
            unknown.append(f"{name} (from {path})")
    ours = {OUR_NAME, "drumfreaks"}
    names = sorted({p.lower().replace("_", "-") for p in packages} - ours)
    return names, sorted(libraries.values(), key=lambda lib: lib.name.lower()), unknown


def package_texts(dist: Distribution) -> list[tuple[str, str]]:
    """(file name, text) for every license file of an installed package."""
    wanted = re.compile(r"(licen[cs]e|copying|notice)", re.IGNORECASE)
    found = []
    for f in dist.files or []:
        if wanted.search(f.name) and f.suffix not in (".py", ".pyc"):
            path = Path(str(dist.locate_file(f)))
            if path.is_file():
                found.append((str(f), path.read_text(encoding="utf-8", errors="replace")))
    if found:
        return found
    supplied = TEXTS / "packages" / dist.metadata["Name"].lower()
    return [(p.name, p.read_text(encoding="utf-8")) for p in sorted(supplied.glob("*"))]


def _native_text(name: str) -> str:
    return (TEXTS / "native" / name).read_text(encoding="utf-8", errors="replace")


def _section(title: str, body: str) -> str:
    return f"\n\n{'=' * 78}\n{title}\n{'=' * 78}\n\n{body.strip()}\n"


PREAMBLE = """\
THIRD-PARTY LICENSES

DrumFreaks is under the MIT License (below) and includes the software and fonts
listed here, each under its own license.

Libraries under the GNU Lesser General Public License
  pygame-ce, mpg123, FluidSynth, libsndfile and, on Linux, the JACK client library
  are under LGPL 2.1; PyGuitarPro is under LGPL 3.0. You may replace any of them
  with your own version. They are separate files in the game's "_internal" folder
  (on macOS, inside DrumFreaks.app/Contents), with PyGuitarPro and pygame's Python
  code as plain source files:
    Windows  %LOCALAPPDATA%\\Programs\\DrumFreaks\\_internal
    Linux    run the AppImage with --appimage-extract, then edit squashfs-root
    macOS    after a change, sign again: codesign --force --deep -s - DrumFreaks.app
  You may modify DrumFreaks for your own use and reverse engineer it to debug
  such changes. The whole game, with the scripts that build these installers, is
  at https://github.com/mattekudacy/dtx-python
  The source of each library is at the address given with it below.
"""


def notices(entries: list[Entry], linux: bool = sys.platform.startswith("linux")) -> str:
    """The whole file. Raises if anything in the build has no license text."""
    packages, libraries, unknown = bundled(entries)
    sections = [_section("DrumFreaks", (HERE.parent / "LICENSE").read_text(encoding="utf-8"))]
    index = []
    for name in packages:
        dist = distribution(name)
        texts = package_texts(dist)
        if not texts:
            unknown.append(f"the package {name} has no license file")
            continue
        meta = dist.metadata
        spdx = meta.get("License-Expression") or (meta.get("License") or "").split("\n")[0]
        title = f"{meta['Name']} {dist.version}"
        source = f"https://pypi.org/project/{meta['Name']}/{dist.version}/#files"
        index.append(f"{title}: {spdx or 'see below'}")
        body = "\n\n".join(f"--- {file} ---\n\n{text.strip()}" for file, text in texts)
        sections.append(_section(f"{title}\nSource: {source}", body))
    if unknown:
        raise RuntimeError(
            "no license text for what the build contains (see packaging/licenses/README.md):\n  "
            + "\n  ".join(unknown)
        )
    index += [f"{lib.name}: {lib.license}" for lib in libraries if lib.name != "Python"]

    used = list(PYTHON_PARTS)
    index.append("Python: PSF-2.0, with the libraries built into it")
    for lib in libraries:
        used += lib.texts
    used += ["lgpl-2.1.txt", "lgpl-3.0.txt", "gpl-3.0.txt"]
    if any(Path(name).name == "freesansbold.ttf" for name, _, _ in entries):
        index.append("FreeSans Bold (font): GPL-3.0 with font exception")
        used.append("freesansbold.txt")
    if linux:
        index.append("AppImage runtime: MIT")
        used.append("appimage.txt")
    index += ["Barlow Semi Condensed (font): OFL-1.1", "Kanit (font): OFL-1.1"]

    listed = "\n".join(f"- {line}" for line in index)
    natives = "\n".join(f"{lib.name}: https://{lib.source}" for lib in libraries)
    body = [PREAMBLE, "\nContents\n" + listed + "\n", *sections]
    body.append(_section("Where the native libraries come from", natives))
    body += [_section(name, _native_text(name)) for name in dict.fromkeys(used)]
    body += [_section(f, (FONTS / f).read_text(encoding="utf-8"))
             for f in ("OFL.txt", "OFL-Kanit.txt")]  # fmt: skip
    return "".join(body)


def write(entries: list[Entry], folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / OUTPUT
    path.write_text(notices(entries), encoding="utf-8")
    return path
