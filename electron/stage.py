"""Stage everything the Electron app bundles into electron/build/stage (shipped as resources/fb).

Run with the project's venv Python (npm run stage does this):
    ..\\backend\\.venv\\Scripts\\python.exe stage.py [--skip-ui]

Layout produced (the ._pth file puts app/backend on the import path):
    build/stage/python/            private, isolated Python runtime + the venv's packages
    build/stage/app/backend/       FastAPI backend (run.py + app/)
    build/stage/app/frontend/dist/ built React UI
    build/icon.ico                 app icon for electron-builder
"""
from __future__ import annotations

import compileall
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / "build"
STAGE = BUILD / "stage"


# Parts of the standard library a server app never needs.
LIB_SKIP = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "site-packages",
            "venv", "__pycache__", "turtle.py"}
DLL_SKIP = {"_tkinter.pyd", "tcl86t.dll", "tk86t.dll"}
PKG_SKIP = {"pip", "__pycache__", "_virtualenv.py", "_virtualenv.pth", "distutils-precedence.pth", "_distutils_hack"}
# Microsoft C++ runtime, deployed app-locally (allowed by the Visual C++ redistributable licence) so
# Python packages and the downloaded engines run even on PCs without the redistributable installed.
VC_DLLS = ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll",
           "vcomp140.dll", "concrt140.dll"]



def make_icon(path: Path) -> None:
    """App icon: orange-to-pink rounded square with a white feather (matches the UI logo)."""
    import math
    from PIL import Image, ImageDraw

    S = 1024
    grad = Image.new("RGBA", (S, S))
    px = grad.load()
    a, b = (255, 122, 26), (255, 61, 127)
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * (S - 1))
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)) + (255,)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=230, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    # Feather drawn on its own layer along a gently curved diagonal axis (base bottom-left, tip top-right).
    feather = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fd = ImageDraw.Draw(feather)
    p0, p1 = (285.0, 800.0), (775.0, 225.0)
    ax, ay = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(ax, ay)
    ux, uy = ax / length, ay / length          # along the shaft
    nx, ny = -uy, ux                           # across the shaft

    def at(t: float, off: float) -> tuple[float, float]:
        bend = 38 * math.sin(math.pi * t)      # slight curve, like a real feather
        return (p0[0] + ax * t + nx * (off + bend), p0[1] + ay * t + ny * (off + bend))

    ts = [0.2 + 0.8 * k / 80 for k in range(81)]
    left = [at(t, 150 * math.sin(math.pi * (t - 0.2) / 0.82) ** 0.75) for t in ts]
    right = [at(t, -118 * math.sin(math.pi * (t - 0.2) / 0.82) ** 0.75) for t in ts]
    fd.polygon(left + right[::-1], fill=(255, 255, 255, 255))
    # two notches in the vane, then the shaft cut through it so the background shows as a thin line
    for t, side in ((0.47, 1), (0.66, -1)):
        edge = at(t, side * 150 * math.sin(math.pi * (t - 0.2) / 0.82) ** 0.75 * (1 if side > 0 else 118 / 150))
        inner = at(t - 0.05, side * 20)
        fd.polygon([edge, at(t + 0.035, side * 160), inner], fill=(0, 0, 0, 0))
    shaft = [at(t, 0) for t in [k / 60 for k in range(57)]]
    fd.line(shaft[12:], fill=(0, 0, 0, 0), width=18)          # shaft inside the vane: a gradient-coloured line
    fd.line(shaft[:14], fill=(255, 255, 255, 255), width=26)  # quill below the vane: solid white
    fd.ellipse((shaft[0][0] - 13, shaft[0][1] - 13, shaft[0][0] + 13, shaft[0][1] + 13), fill=(255, 255, 255, 255))
    img.alpha_composite(feather)
    sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.resize((256, 256), Image.LANCZOS).save(path, sizes=sizes)


def copytree(src: Path, dst: Path, skip: set[str]) -> None:
    shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if n in skip or n.endswith(".pyc")])


def msvc_runtime_dlls() -> dict[str, bytes]:
    """Microsoft C++ runtime DLLs from the msvc-runtime wheel on PyPI (downloaded, never installed)."""
    import tempfile
    import zipfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-I", "-m", "pip", "download", "msvc-runtime", "--no-deps",
                        "--only-binary=:all:", "--platform", "win_amd64", "-d", tmp, "-q"], check=True)
        whl = next(Path(tmp).glob("msvc_runtime-*.whl"))
        with zipfile.ZipFile(whl) as z:
            return {Path(n).name.lower(): z.read(n) for n in z.namelist()
                    if n.lower().endswith(".dll") and "/scripts/" in n.lower()}


def stage_python(dst: Path) -> None:
    base = Path(sys.base_prefix)
    venv_pkgs = ROOT / "backend/.venv/Lib/site-packages"
    dst.mkdir(parents=True)
    for f in ["python.exe", "pythonw.exe", "python3.dll", f"python{sys.version_info.major}{sys.version_info.minor}.dll",
              "LICENSE.txt"]:
        shutil.copy2(base / f, dst / f)
    copytree(base / "DLLs", dst / "DLLs", DLL_SKIP)
    copytree(base / "Lib", dst / "Lib", LIB_SKIP)
    copytree(venv_pkgs, dst / "Lib" / "site-packages", PKG_SKIP | {n for n in os.listdir(venv_pkgs) if n.startswith("pip-")})
    sys32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
    wheel_dlls: dict[str, bytes] | None = None
    for dll in VC_DLLS:
        src = base / dll if (base / dll).exists() else sys32 / dll
        if src.exists():
            shutil.copy2(src, dst / dll)
            continue
        # Not on this build PC (vcomp140.dll, the OpenMP runtime the image/text engines need, often isn't):
        # take Microsoft's signed copy from the msvc-runtime wheel. Shipping it is what makes the engines
        # start on PCs without the Visual C++ redistributable.
        if wheel_dlls is None:
            wheel_dlls = msvc_runtime_dlls()
        if dll not in wheel_dlls:
            sys.exit(f"{dll} not found on this PC or in the msvc-runtime wheel: the engines would fail to start.")
        (dst / dll).write_bytes(wheel_dlls[dll])
        print(f"   {dll}: from the msvc-runtime wheel")
    # A ._pth file makes this an isolated runtime: it ignores PYTHONPATH, user site-packages and any
    # other Python installed on the PC, and puts the backend on the import path.
    tag = f"python{sys.version_info.major}{sys.version_info.minor}"
    (dst / f"{tag}._pth").write_text("Lib\nDLLs\nLib\\site-packages\n..\\app\\backend\nimport site\n", "utf-8")


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def main() -> None:
    if not (ROOT / "backend/.venv/Lib/site-packages").is_dir():
        sys.exit("backend/.venv is missing: run start.bat once first (it creates the Python environment).")
    shutil.rmtree(STAGE, ignore_errors=True)
    BUILD.mkdir(parents=True, exist_ok=True)

    step("Icon")
    icon = BUILD / "icon.ico"
    make_icon(icon)
    public = ROOT / "frontend/public"
    public.mkdir(exist_ok=True)
    shutil.copy2(icon, public / "favicon.ico")

    if "--skip-ui" not in sys.argv:
        step("Web UI (npm run build)")
        subprocess.run("npm install", cwd=ROOT / "frontend", shell=True, check=True)
        subprocess.run("npm run build", cwd=ROOT / "frontend", shell=True, check=True)
    if not (ROOT / "frontend/dist/index.html").exists():
        sys.exit("frontend/dist is missing: run without --skip-ui.")

    step("Python runtime + packages")
    stage_python(STAGE / "python")

    step("App files")
    copytree(ROOT / "backend/app", STAGE / "app/backend/app", {"__pycache__"})
    shutil.copy2(ROOT / "backend/run.py", STAGE / "app/backend/run.py")
    shutil.copytree(ROOT / "frontend/dist", STAGE / "app/frontend/dist")
    shutil.copy2(ROOT / "LICENSE", STAGE / "app/LICENSE.txt")

    step("Pre-compiling Python files (faster first start)")
    compileall.compile_dir(STAGE / "python/Lib", quiet=2, workers=0)
    compileall.compile_dir(STAGE / "app/backend", quiet=2, workers=0)

    size = sum(p.stat().st_size for p in STAGE.rglob("*") if p.is_file())
    print(f"\nStaged {size / 2**20:.0f} MB into {STAGE}")


if __name__ == "__main__":
    main()
