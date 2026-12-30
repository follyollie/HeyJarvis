# makes dist/JarvisSetup.exe, the one file people run to get jarvis
#   .venv\Scripts\python.exe installer\build.py
# needs pyinstaller (pip install pyinstaller) and inno setup (winget install JRSoftware.InnoSetup)
import os
import shutil
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD, DIST = ROOT / "build", ROOT / "dist"
sys.path.insert(0, str(ROOT))

import settings
import tray
import wake
import window  # makes the button finders for the exe, see the hidden imports below
import words

import openwakeword
import PyInstaller.__main__
from PIL import Image

# in the venv but not in the exe
NOT_USED = {
    "pip", "setuptools", "scipy", "scikit-learn", "joblib", "narwhals", "threadpoolctl",
    "altgraph", "pefile", "pywin32-ctypes", "pyinstaller-hooks-contrib",
}

# what windows shows when you check the exe's properties
DETAILS = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers})),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("FileDescription", "Jarvis"),
      StringStruct("ProductName", "Jarvis"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("ProductVersion", "{version}"),
    ])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])]),
  ],
)"""


def make_exe():
    # grabs the wake word and speech to text models if they're not here yet
    wake.load_model(0.5)
    words.download()
    if not all((words.MODELS / Path(name).name).exists() for name in words.FILES):
        sys.exit("can't make the exe without the speech to text model")
    models = Path(openwakeword.__file__).parent / "resources" / "models"

    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    logo = tray.draw(tray.GREEN, 256)
    logo.save(BUILD / "jarvis.ico", sizes=sizes)
    # the pictures in the setup window, a small one up top and a tall one on the last page
    for name, size in {"top": (320, 320), "side": (492, 942)}.items():
        picture = Image.new("RGBA", size)
        picture.paste(logo, ((size[0] - 256) // 2, (size[1] - 256) // 2))
        picture.save(BUILD / f"{name}.png")
    numbers = ", ".join((settings.VERSION.split(".") + ["0"] * 4)[:4])
    details = DETAILS.format(numbers=numbers, version=settings.VERSION)
    (BUILD / "details.txt").write_text(details)

    PyInstaller.__main__.run([
        str(ROOT / "jarvis.py"),
        "--name=Jarvis",
        "--windowed",  # no black window
        "--noconfirm",
        "--clean",
        "--log-level=WARN",
        f"--distpath={DIST}",
        f"--workpath={BUILD}",
        f"--specpath={BUILD}",
        f"--icon={BUILD / 'jarvis.ico'}",
        f"--version-file={BUILD / 'details.txt'}",
        f"--add-data={ROOT / 'sounds'};sounds",
        *(f"--add-data={model};openwakeword/resources/models" for model in models.glob("*.onnx")),
        f"--add-data={words.MODELS};models",
        # the button finders, normally python makes these the first time you run it
        "--hidden-import=comtypes.gen.UIAutomationClient",
        "--hidden-import=comtypes.gen.Accessibility",
        # the training thing, see wake.py
        "--exclude-module=openwakeword.custom_verifier_model",
        # we never use these either, see sound.py for win32ui
        "--exclude-module=win32ui",
        "--exclude-module=PIL._avif",
        "--exclude-module=setuptools",
    ])


def add_licenses():
    # other people's code is in the exe, so their licenses come along
    folder = DIST / "Jarvis" / "licenses"
    folder.mkdir()
    shutil.copy(HERE / "third party.txt", folder / "READ ME FIRST.txt")
    shutil.copy(Path(sys.base_prefix, "LICENSE.txt"), folder / "python.txt")
    for package in distributions():
        name = package.metadata["Name"].lower()
        if name in NOT_USED:
            continue
        texts = [
            file.locate().read_text(encoding="utf-8", errors="replace")
            for file in package.files or ()
            if file.name.lower().startswith(("licen", "copying", "notice"))
        ]
        if texts:
            (folder / f"{name}.txt").write_text("\n\n\n".join(texts), encoding="utf-8")


def make_setup():
    spots = [
        os.environ.get("ISCC", ""),
        Path(os.environ["LOCALAPPDATA"], "Programs", "Inno Setup 6", "ISCC.exe"),
        Path(os.environ["ProgramFiles(x86)"], "Inno Setup 6", "ISCC.exe"),
    ]
    iscc = next((spot for spot in spots if Path(spot).is_file()), None)
    if not iscc:
        sys.exit("can't find inno setup, get it with: winget install JRSoftware.InnoSetup")
    subprocess.run([iscc, "/Qp", f"/DVersion={settings.VERSION}", HERE / "jarvis.iss"], check=True)


if __name__ == "__main__":
    BUILD.mkdir(exist_ok=True)
    make_exe()
    add_licenses()
    make_setup()
    setup = DIST / "JarvisSetup.exe"
    print(f"done: {setup} ({setup.stat().st_size / 1e6:.0f} MB)")
