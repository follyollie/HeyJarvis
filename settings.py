# settings and the log file, shared by everything
import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

VERSION = "1.3"  # only the setup exe cares, make it bigger when you share a new one
IS_EXE = getattr(sys, "frozen", False)  # installed from the setup exe, no python files

# the exe keeps its settings in your user folder, cause updates replace the app folder
FOLDER = Path(os.environ["LOCALAPPDATA"], "Jarvis") if IS_EXE else Path(__file__).parent
FOLDER.mkdir(exist_ok=True)
CONFIG_FILE = FOLDER / "config.json"
LOG_FILE = FOLDER / "jarvis.log"

BUTTONS = {
    # what claude calls its buttons, change these in config.json if an update renames them
    "start_button": "Use voice mode",
    "stop_button": "Stop",
    "code_start_button": "Talk to Claude",
    "code_stop_button": "End call",
    "mic_button": "Turn off microphone",
    "muted_button": "Turn on microphone",
    "search_button": "Search",
    "chats_tab": "Sessions",
    "code_tab": "Code",
    "show_sidebar_button": "Show sidebar",
    "hide_sidebar_button": "Hide sidebar",
    "chat_menu_button": "More options for",  # and then the chat's name
    # and what it writes on the page
    "working_text": "Claude is responding",
    "asking_text": "Needs your input",
    "your_text": "You said:",
    "claude_text": "Claude responded:",
}
# if claude renames one, change it up there and put the old name in here
# then everybody who still has the old one in their config.json gets the new one
OLD_NAMES = set()

DEFAULTS = {
    "mic": "",  # part of the mic's name, blank = whatever windows uses
    "cutoff": 0.6,
    "vad_threshold": 0.5,
    "hang_up_after": 60,  # secs of nobody talking
    "mic_off_while_claude_works": True,
    "switch_without_hey_jarvis": True,  # on a call, "okay, go to the minecraft chat" is enough
    # what jarvis says when claude code finished or needs you but didn't say so itself
    "done_line": "Hey, I finished that. Anything else we can work on?",
    "asking_line": "Hey, I need an answer from you. It's on the screen.",
    **BUTTONS,
}

log = logging.getLogger("jarvis")


def read_file():
    if not CONFIG_FILE.exists():
        return {}
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))


def write_file(config):
    # write a copy first, so a crash halfway can't wreck the real one
    copy = CONFIG_FILE.with_suffix(".tmp")
    copy.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    copy.replace(CONFIG_FILE)


def load():
    try:
        saved = read_file()
    except ValueError as error:
        log.error("config.json has a typo, using the normal settings instead: %s", error)
        return dict(DEFAULTS)
    config = {**DEFAULTS, **saved}
    for key, normal in DEFAULTS.items():
        right_kind = str if isinstance(normal, str) else (int, float)
        if not isinstance(config[key], right_kind):
            log.error("%s in config.json should look like %s", key, json.dumps(normal))
            config[key] = normal
        elif config[key] in OLD_NAMES:
            config[key] = normal
    if config != saved:
        write_file(config)  # so there's always a full file to look at and edit
    return config


def save(key, value):
    # only changes that one line, so whatever you edited by hand stays
    try:
        config = read_file()
    except ValueError as error:
        log.error("config.json has a typo, so that change won't be saved: %s", error)
        return
    config[key] = value
    write_file(config)


def setup_log():
    # goes to jarvis.log, and to the screen if there is one (pythonw doesn't have one)
    log.setLevel(logging.INFO)
    handlers = [RotatingFileHandler(LOG_FILE, maxBytes=500_000, backupCount=1, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    else:
        # no screen, and some libraries crash when they can't print
        sys.stdout = sys.stderr = open(os.devnull, "w")
    # on the root logger, so warnings from the libraries end up in there too
    logging.basicConfig(
        format="%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S", handlers=handlers
    )
