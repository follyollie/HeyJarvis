# chimes, plus who's using the mic and speakers right now
import sys
import types
import winsound
from pathlib import Path

# pywinauto wants win32ui for taking screenshots. we never do that, and a lot of pcs can't load it
sys.modules["win32ui"] = types.ModuleType("win32ui")
import pywinauto  # not used here, but it has to load before comtypes or it complains
import psutil
import pywintypes
import win32com.client
from comtypes import CLSCTX_ALL, COMError
from pycaw.constants import DEVICE_STATE, EDataFlow
from pycaw.pycaw import (
    AudioSession,
    AudioUtilities,
    IAudioMeterInformation,
    IAudioSessionControl2,
    IAudioSessionManager2,
)

from settings import log

CHIMES = Path(__file__).with_name("sounds")  # swap these for your own if you want


def chime(name, wait=False):
    how = winsound.SND_FILENAME | winsound.SND_NODEFAULT
    if not wait:
        how |= winsound.SND_ASYNC
    try:
        winsound.PlaySound(str(CHIMES / f"{name}.wav"), how)
    except RuntimeError:
        log.warning("couldn't play %s.wav", name)


def say(words):
    # windows' own voice, it waits until it's done talking
    try:
        win32com.client.Dispatch("SAPI.SpVoice").Speak(words)
    except pywintypes.com_error as error:
        log.warning("windows couldn't say that out loud: %s", error)


def default_mic():
    # windows' own id for the default mic, so we can tell when it changes
    try:
        return AudioUtilities.GetMicrophone().GetId()
    except COMError:
        return None  # no mics at all


def mic_names():
    mics = AudioUtilities.GetAllDevices(EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
    return [mic.FriendlyName for mic in mics]


def claude_audio(direction):
    # claude's live audio streams, on any mic or any speaker
    devices = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(
        direction.value, DEVICE_STATE.ACTIVE.value
    )
    for d in range(devices.GetCount()):
        try:
            manager = devices.Item(d).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None)
            streams = manager.QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
            for s in range(streams.GetCount()):
                app = AudioSession(streams.GetSession(s).QueryInterface(IAudioSessionControl2))
                if app.State == 1 and app.Process and app.Process.name().lower() == "claude.exe":
                    yield app
        except (COMError, psutil.Error):
            pass  # device got unplugged or the app closed while we looked


def claude_has_mic():
    # asks windows, not claude's buttons. those go stale while it's minimized
    return any(True for _ in claude_audio(EDataFlow.eCapture))


def claude_is_talking():
    for app in claude_audio(EDataFlow.eRender):
        if app._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue() > 0.001:
            return True
    return False
