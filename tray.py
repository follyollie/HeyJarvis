# the icon by the clock and its right click menu
import subprocess
import threading
import time

import pystray
import pywintypes
import win32con
import win32gui
from PIL import Image, ImageDraw
from pystray import Menu, MenuItem
from pystray._util import win32

import settings
import sound
import startup
from settings import log

GREEN, BLUE, PALE_BLUE, GREY = "#1fa85a", "#2f7df6", "#8fbaf7", "#8a8f98"
LOOKS = {
    # state: color, and what it says when you hover
    "listening": (GREEN, "Jarvis is listening"),
    "call": (BLUE, "Jarvis is on a call"),
    "claude's turn": (PALE_BLUE, "Claude is busy, so your mic is off"),
    "paused": (GREY, "Jarvis is paused"),
    "starting": (GREY, "Jarvis is waking up"),
    "no mic": (GREY, "Jarvis can't find your mic"),
    "broken": (GREY, "Jarvis hit a problem, check the log"),
}
# lower cutoff = hears you easier, but goes off by accident more
SENSITIVITY = {"Highest": 0.3, "High": 0.45, "Normal": 0.6, "Low": 0.75, "Lowest": 0.9}


def draw(color, size=64):
    # colored dot with a white J, drawn big and shrunk so it stays smooth
    image = Image.new("RGBA", (256, 256))
    pen = ImageDraw.Draw(image)
    pen.ellipse((4, 4, 252, 252), fill=color)
    pen.line((152, 66, 152, 150), fill="white", width=32)
    pen.arc((78, 104, 168, 196), 0, 180, fill="white", width=32)
    for x, y in ((152, 66), (94, 150)):
        pen.ellipse((x - 16, y - 16, x + 16, y + 16), fill="white")
    return image.resize((size, size), Image.LANCZOS)


def option(text, picked, action, radio=True):
    return MenuItem(text, action, checked=lambda item: picked, radio=radio)


class Tray(pystray.Icon):
    def __init__(self, jarvis):
        super().__init__("jarvis", draw(GREY), "Jarvis")  # windows keeps this one as its name
        self.jarvis = jarvis

    def start(self):
        ready = threading.Event()

        def appear(icon):
            icon.visible = True
            ready.set()
            # right after you log in the taskbar can be too busy to listen, so keep trying
            while not icon.on_taskbar() and not self.jarvis.quitting:
                time.sleep(2)
                icon._show()

        self.run_detached(appear)
        ready.wait(5)

    def on_taskbar(self):
        # pystray never checks, so ask windows if our icon is really there
        # the 0 is the icon's id, pystray uses 0 for all of them
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, (self._hwnd, 0))
            return True
        except pywintypes.error:
            return False

    def say(self, words):
        # a bubble by the clock, 0x10 is the flag for no windows ding
        self._message(
            win32.NIM_MODIFY, win32.NIF_INFO, szInfoTitle="Jarvis", szInfo=words, dwInfoFlags=0x10
        )

    def show_state(self, state):
        color, words = LOOKS[state]
        try:
            self.icon = draw(color)
            self.title = words
        except OSError as error:
            log.warning("couldn't change the icon: %s", error)  # not worth stopping for

    def _on_notify(self, wparam, lparam):
        # pystray makes the menu ahead of time, so redo it on right click
        # otherwise a mic you just plugged in wouldn't be there
        if lparam == win32con.WM_RBUTTONUP:
            self.menu = self.make_menu()
        return super()._on_notify(wparam, lparam)

    def make_menu(self):
        return Menu(
            MenuItem("Resume" if self.jarvis.paused else "Pause", self.toggle_pause),
            MenuItem("Sensitivity", self.sensitivity_menu()),
            MenuItem("Microphone", self.mic_menu()),
            self.switch_option("Mic off while Claude works", "mic_off_while_claude_works"),
            self.switch_option('Switch chats without "Hey Jarvis"', "switch_without_hey_jarvis"),
            option("Start with Windows", startup.is_on(), self.toggle_startup, radio=False),
            Menu.SEPARATOR,
            MenuItem("Open log", self.open_log),
            MenuItem("Quit", self.quit),
        )

    def sensitivity_menu(self):
        now = self.jarvis.config["cutoff"]
        levels = dict(SENSITIVITY)
        if now not in levels.values():
            levels["Custom"] = now  # you typed your own number in config.json
        return Menu(*(
            option(f"{name} ({cutoff:g})", cutoff == now, self.setter("cutoff", cutoff))
            for name, cutoff in levels.items()
        ))

    def mic_menu(self):
        now = self.jarvis.config["mic"]
        names = sound.mic_names()
        # same rule as wake.find_mic, part of the name is enough
        match = next((n for n in names if now and now.lower() in n.lower()), None)
        items = [option("Windows default", not now, self.setter("mic", ""))]
        items += [option(name, name == match, self.setter("mic", name)) for name in names]
        if now and not match:
            items.append(option(f"{now} (not plugged in)", True, self.setter("mic", now)))
        return Menu(*items)

    def switch_option(self, text, key):
        on = self.jarvis.config[key]
        return option(text, on, self.setter(key, not on), radio=False)

    def setter(self, key, value):
        def change():
            log.info("%s is now %s", key, "the windows default" if value == "" else value)
            self.jarvis.config[key] = value
            settings.save(key, value)
        return change

    def toggle_pause(self):
        self.jarvis.paused = not self.jarvis.paused
        log.info("paused" if self.jarvis.paused else "back from pause")

    def toggle_startup(self):
        if startup.is_on():
            startup.turn_off()
        else:
            startup.turn_on()
        log.info("start with windows is %s", "on" if startup.is_on() else "off")

    def open_log(self):
        subprocess.Popen(["notepad.exe", str(settings.LOG_FILE)])

    def quit(self):
        self.jarvis.quitting = True
