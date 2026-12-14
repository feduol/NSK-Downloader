"""Build and smoke-test the release artifact on the target operating system."""
from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
MAC = sys.platform == "darwin"
WINDOWS = sys.platform == "win32"


def icon(path):
    im = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((94, 94, 930, 930), radius=182, fill="#07695e")
    for direction in (1, -1):
        for offset, color in [(42, "#7abfaf"), (0, "#fcfff8")]:
            points = [(18,359), (120,313), (185,300), (268,300),
                      (268,643), (185,643), (120,657), (18,703)]
            draw.polygon([(512 + direction*x, y+offset) for x, y in points], fill=color)
    draw.polygon([(616,315), (683,302), (683,485), (650,459), (616,500)], fill="#e1ae61")
    im.save(path)


def notices(out):
    """Include license and notice files shipped by the Python distributions."""
    out.mkdir(exist_ok=True, parents=True)
    packages = ("requests", "Pillow", "img2pdf", "pikepdf", "lxml", "certifi",
                "charset-normalizer", "idna", "urllib3", "packaging", "Deprecated",
                "wrapt", "pyinstaller")
    for pkg in packages:
        try:
            dist = importlib.metadata.distribution(pkg)
        except importlib.metadata.PackageNotFoundError:
            continue
        for rel in dist.files or []:
            if ".." in rel.parts or not rel.name.lower().startswith(("license", "copying", "notice")):
                continue
            src = Path(dist.locate_file(rel))
            if src.is_file():
                dest = out / (pkg + "-" + dist.version) / Path(str(rel))
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
    for path in [Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE.txt"]:
        if path.is_file():
            shutil.copyfile(path, out / "Python-LICENSE.txt")
            break


def run(*args, **kw):
    subprocess.run([str(a) for a in args], check=True, **kw)


def main():
    os.chdir(ROOT)
    if not (MAC or WINDOWS or sys.platform.startswith("linux")):
        raise SystemExit("Build on macOS, Windows or Linux.")
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower())
    platform_name = "macOS" if MAC else "Windows" if WINDOWS else "Linux"
    name = "NSK Downloader" if MAC else "NSK-Downloader"
    suffix = f"NSK-Downloader-{platform_name}-{arch}"
    out = ROOT / "release"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        notices(tmp / "licenses")
        command = [
            sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--noupx",
            "--name", name, "--windowed", "--onedir" if MAC else "--onefile",
            "--distpath", tmp/"dist", "--workpath", tmp/"build", "--specpath", tmp,
            "--collect-all", "pikepdf", "--collect-data", "certifi",
            "--hidden-import", "PIL._tkinter_finder",
            "--add-data", f"{tmp / 'licenses'}:licenses",
        ]
        if MAC or WINDOWS:
            path = tmp / ("Book.icns" if MAC else "Book.ico")
            icon(path)
            command.extend(["--icon", path])
        if MAC:
            command.extend(["--osx-bundle-identifier", "org.nskdownloader.desktop"])
        run(*command, ROOT/"desktop.py")
        executable = tmp/"dist"/(name + (".exe" if WINDOWS else ""))
        if MAC:
            bundle = tmp/"dist"/(name + ".app")
            executable = bundle/"Contents"/"MacOS"/name
            run("codesign", "--verify", "--deep", "--strict", bundle)
        run(executable, "--self-test", cwd=tmp, timeout=120)
        if MAC:
            target = out / (suffix + ".zip")
            run("ditto", "-c", "-k", "--norsrc", "--keepParent", bundle, target)
        elif WINDOWS:
            target = out / (suffix + ".exe")
            shutil.copy2(executable, target)
        else:
            target = out / (suffix + ".tar.gz")
            with tarfile.open(target, "w:gz") as archive:
                archive.add(executable, arcname=name)
        print(f"Tested and packaged {target.name} ({target.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
