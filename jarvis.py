# say "hey jarvis" and claude picks up
#   --buttons   shows the names of all of claude's buttons, for when an update breaks us
#   --quit      closes the jarvis that's running, the installer uses it
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import sound  # goes first, see the note in there
import psutil
import pywintypes
import win32api
import win32con
import win32event
import win32gui
import winerror

import settings
import tray
import voice
import wake
from settings import log

COOL_DOWN = 2  # secs to keep ignoring "hey jarvis" after a call
TALKING = 3  # speech chunks in a row that count as talking, about a quarter sec
HOTKEY = ord("J")  # plus ctrl and alt
QUIT_BELL = "jarvis please quit"


class Jarvis:
    def __init__(self, config):
        self.config = config
        self.show = lambda state: None  # the icon plugs itself in here
        self.state = None
        self.model = None
        self.mic = None
        self.calling = False
        # the menu and the hotkey flip these, we check them as we go
        self.paused = False
        self.hotkey = False
        self.quitting = False

    def look(self, state):
        # only bother the icon when something changed
        if state != self.state:
            self.state = state
            self.show(state)

    def wait_for_go(self):
        # comes back when you say "hey jarvis" or hit the hotkey
        last_busy = last_check = 0
        while not self.quitting:
            now = time.time()
            if now - last_check >= 1:
                last_check = now
                if sound.claude_has_mic():
                    last_busy = now  # you started a call yourself, so stay out of it
            busy = now - last_busy <= COOL_DOWN + 1

            if busy:
                self.look("call")
            elif self.paused:
                self.look("paused")
            elif self.mic.working is False:
                self.look("no mic")
            else:
                self.look("listening")

            if self.hotkey:
                self.hotkey = False
                if voice.on_call(self.config) and voice.end(self.config):
                    continue
                log.info("hotkey, starting a call")
                return True

            if self.paused:
                if not self.mic.resting:
                    self.mic.rest()
                    wake.forget(self.model)
                time.sleep(0.1)
                continue

            audio = self.mic.read()
            if audio is None:
                continue
            # always score it, even when we ignore it, so the model stays caught up
            score = wake.score(self.model, audio)
            if score >= self.config["cutoff"] and not busy:
                log.info('heard "Hey Jarvis", score %.2f', score)
                return True
        return False

    def answer(self):
        self.look("call")
        sound.chime("heard")
        self.calling = voice.start(self.config)
        self.hotkey = False  # in case you got impatient and hit it while claude was opening
        if self.calling:
            sound.chime("ready")

    def stay_on_call(self):
        # hangs around until the call is over, or ends it once it's been quiet too long
        # true means it's over, false means we're quitting
        self.mic.flush()
        last_talk = last_check = time.time()
        streak = gone = 0
        while not self.quitting:
            if self.hotkey:
                self.hotkey = False
                log.info("hotkey, hanging up")
                if voice.end(self.config):
                    return True

            audio = self.mic.read()
            now = time.time()
            streak = streak + 1 if audio is not None and wake.is_speech(self.model, audio) else 0
            if streak >= TALKING:
                last_talk = now

            if now - last_check >= 0.5:
                last_check = now
                if sound.claude_is_talking():
                    last_talk = now
                # needs a few in a row, in case claude just blinked
                gone = 0 if voice.on_call(self.config) else gone + 1
                if gone >= 3:
                    log.info("call is over")
                    return True

            limit = self.config["hang_up_after"]
            if now - last_talk >= limit:
                log.info("nobody talked for %g sec, hanging up", limit)
                if voice.end(self.config):
                    return True
                last_talk = now  # didn't work, so try again after another quiet stretch
        return False

    def run(self):
        try:
            while not self.quitting:
                try:
                    if not self.model:
                        self.look("starting")
                        self.model = wake.load_model(self.config["vad_threshold"])
                        self.mic = wake.Mic(self.config)
                    if not self.calling and self.wait_for_go():
                        self.answer()
                    if self.calling and self.stay_on_call():
                        self.calling = False
                    if self.quitting:
                        break
                    # let the echo die down, then forget everything we heard meanwhile
                    time.sleep(COOL_DOWN)
                    self.mic.flush()
                    wake.forget(self.model)
                    log.info("listening again" if not self.paused else "still paused")
                except Exception:
                    # if we were on a call, the next loop goes right back to watching it
                    log.exception("something broke, trying again in 5 sec")
                    self.look("broken")
                    time.sleep(5)
        finally:
            if self.calling:
                voice.end(self.config)  # don't leave the mic open with nobody watching it
            if self.mic:
                self.mic.close()


def watch_hotkey(jarvis):
    # windows sends hotkeys to whichever thread asked, so this one just sits here waiting
    no_repeat = 0x4000  # holding it down only counts once
    try:
        win32gui.RegisterHotKey(None, 1, win32con.MOD_CONTROL | win32con.MOD_ALT | no_repeat, HOTKEY)
    except pywintypes.error:
        log.warning("ctrl+alt+j won't work, another app already uses it")
        return
    while True:
        message = win32gui.GetMessage(None, 0, 0)[1]
        if message[1] == win32con.WM_HOTKEY:
            jarvis.hotkey = True


def watch_quit_bell(jarvis):
    bell = win32event.CreateEvent(None, True, False, QUIT_BELL)
    win32event.WaitForSingleObject(bell, win32event.INFINITE)
    jarvis.quitting = True


def close_running_one():
    # ask nicely, so it hangs up and tidies up first
    win32event.SetEvent(win32event.CreateEvent(None, True, False, QUIT_BELL))
    if not settings.IS_EXE:
        return  # everything here is called python, so don't go closing things by name
    me = psutil.Process()
    others = [p for p in psutil.process_iter(["exe"]) if p.info["exe"] == me.exe() and p != me]
    for stuck in psutil.wait_procs(others, timeout=15)[1]:
        stuck.kill()


def show_buttons():
    file = Path(tempfile.gettempdir(), "claude buttons.txt")
    names = voice.button_names() or ["claude isn't open. open it on a normal chat and try again"]
    file.write_text("\n".join(names), encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(file)])


def main():
    if "--quit" in sys.argv:
        return close_running_one()
    if "--buttons" in sys.argv:
        return show_buttons()

    settings.setup_log()
    # two of these would fight over the same button
    lock = win32event.CreateMutex(None, False, "jarvis wake word")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        log.info("jarvis is already running")
        win32api.MessageBox(
            0,
            "Jarvis is already running.\n\nLook for the round J by the clock. "
            "It might be hiding behind the little arrow.",
            "Jarvis",
        )
        return

    log.info("starting up")
    first_time = not settings.CONFIG_FILE.exists()
    jarvis = Jarvis(settings.load())
    icon = tray.Tray(jarvis)
    jarvis.show = icon.show_state
    icon.start()
    if first_time:
        icon.say('Say "Hey Jarvis" to talk to Claude. Right click me for the settings.')
    for watcher in (watch_hotkey, watch_quit_bell):
        threading.Thread(target=watcher, args=(jarvis,), daemon=True).start()
    try:
        jarvis.run()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("bye")
        jarvis.quitting = True
        icon.stop()
        lock.Close()


if __name__ == "__main__":
    main()
