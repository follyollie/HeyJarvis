# start with windows, just a shortcut in your startup folder
import sys
from pathlib import Path

import pythoncom
from win32com.shell import shell, shellcon

import settings


def shortcut():
    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, None, 0)) / "Jarvis.lnk"


def is_on():
    return shortcut().exists()


def turn_on():
    if settings.IS_EXE:
        program, extra = Path(sys.executable), ""
    else:
        # pythonw is python without the black window
        program = Path(sys.executable).with_name("pythonw.exe")
        extra = f'"{Path(__file__).with_name("jarvis.py")}"'
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    link.SetPath(str(program))
    link.SetArguments(extra)
    link.SetWorkingDirectory(str(program.parent))
    link.SetDescription("Hey Jarvis, for Claude")
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(shortcut()), 0)


def turn_off():
    shortcut().unlink(missing_ok=True)
