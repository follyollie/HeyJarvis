# starts, mutes and ends claude's voice mode by pressing its own buttons
# never types, and never presses anything except the voice buttons
import os
import time

import win32gui

from settings import log
from sound import chime, claude_has_mic, say
from window import (
    NEW_CHAT, OOPS, bring_to_front, claude_installed, claude_windows, find_button, nudge, pc_locked,
    press, press_quietly, read, wait_for,
)

TRIES = 3  # first go + 2 retries


def find_mic(config):
    return find_button(config["mic_button"], config["muted_button"])


def find_stop(config):
    # the stop we want sits in a tiny group with the mic button
    # any other stop just stops a text reply, so those get left alone
    found = find_mic(config)
    if not found:
        return None
    names = config["stop_button"], config["code_stop_button"]
    group, hwnd = found
    try:
        for _ in range(3):
            group = group.parent()
            buttons = group.descendants(control_type="Button")
            stops = [b for b in buttons if b.element_info.name in names]
            if len(buttons) > 4 or len(stops) > 1:
                return None
            if stops:
                return stops[0], hwnd
    except OOPS:
        pass
    return None


def on_call(config):
    # claude might let go of the mic when you mute yourself, so check for that too
    return claude_has_mic() or bool(find_button(config["muted_button"]))


def look(config):
    # one look at the call. says if your mic is on in claude, and what claude is up to
    names = {config["mic_button"]: "on", config["muted_button"]: "off"}
    for hwnd in claude_windows():
        things = read(hwnd)
        button = next((t for t in things if t.kind == "Button" and t.name in names), None)
        if button:
            break
    else:
        return None, ""

    if hwnd != win32gui.GetForegroundWindow():
        try:
            nudge(button.element)  # so the next look is up to date
        except OOPS:
            pass
    texts = {t.name for t in things if t.kind == "Text"}
    if config["asking_text"] in texts:
        doing = "asking"
    elif config["working_text"] in texts:
        doing = "working"
    elif still_thinking(config, things):
        doing = "thinking"
    else:
        doing = ""
    return names[button.name], doing


def still_thinking(config, things):
    # claude code says when it's working but a normal chat doesn't. its last message gives it away:
    # it's yours, or it's claude's and ends with a step like "searched the web" instead of words
    if any(t.kind == "Button" and t.name == config["code_stop_button"] for t in things):
        return False
    messages = config["your_text"], config["claude_text"]
    last = max((n for n, t in enumerate(things) if t.name.startswith(messages)), default=None)
    if last is None:
        return False
    if things[last].name.startswith(config["your_text"]):
        return True
    step = None
    unfinished = False
    for thing in things[last + 1:]:
        if thing.kind == "ToolBar":
            break  # copy, retry and all that, so the message is over
        if thing.kind == "Button":
            step, unfinished = thing.name, False
        elif thing.kind == "Text":
            # a step has its own name written on it, other buttons and cards don't
            unfinished = bool(step) and thing.name == step
    return unfinished


def set_mic(config, on):
    # turns your mic on or off in claude, and says if that worked
    names = config["muted_button"], config["mic_button"]  # what it says while it's off, and on
    want, other = names[on], names[not on]

    def now():
        nudge(find_mic(config)[0].element_info.element)
        time.sleep(0.05)
        return find_mic(config)[0].element_info.name

    try:
        if now() == want:
            return True
        press_quietly(find_mic(config)[1], other)
        return wait_for(lambda: now() == want, 1)
    except (*OOPS, TypeError):
        return False  # the button isn't there, or it left while we looked


def look_twice(check):
    # claude turns its accessibility info on late, so the first look can come back empty
    return check() or time.sleep(1.5) or check()


def asleep():
    # before that info is on, there's only minimize, maximize and close
    return all(sum(t.kind == "Button" for t in read(hwnd)) <= 3 for hwnd in claude_windows())


def find_start(config, stay=False):
    # brings claude up and finds its voice button. stay = only in the chat that's open now
    def look():
        return find_button(config["start_button"], config["code_start_button"])

    windows = claude_windows()
    if windows:
        bring_to_front(windows[0])
        found = wait_for(look, 5 if stay else 0.6) or asleep() and wait_for(look, 2)
        if found or stay:
            return found

    # claude is closed, or there's no chat on screen
    log.info("opening a new chat" if windows else "claude is closed, opening it")
    os.startfile(NEW_CHAT)
    return wait_for(look, 10 if windows else 40)


def show(config):
    # brings claude up with its voice button ready. that's the slow part of starting
    try:
        return bool((claude_windows() or claude_installed()) and find_start(config))
    except OOPS:
        return False


def try_start(config, stay=False):
    # returns what went wrong, or nothing if it worked
    names = config["start_button"], config["code_start_button"]
    try:
        if not claude_windows() and not claude_installed():
            return "the claude app isn't on this pc, get it at claude.ai/download"
        found = find_start(config, stay)
        if not found:
            return f'can\'t find the "{names[0]}" or "{names[1]}" button'
        button, hwnd = found
        bring_to_front(hwnd)
        if not press(button, *names):
            return "the voice button changed before we could press it"
        if wait_for(lambda: find_stop(config), 8) or answered_first(config, hwnd):
            return None
        if not claude_has_mic():
            return "pressed the voice button but no call started"
        # can't hang this one up ourselves, so go to a new chat, that ends it
        os.startfile(NEW_CHAT)
        wait_for(lambda: not claude_has_mic(), 5)
        stops = f'"{config["stop_button"]}" or "{config["code_stop_button"]}"'
        return f'a call started, but there\'s no {stops} button next to "{config["mic_button"]}"'
    except OOPS as error:
        return f"claude didn't answer: {error!r}"


def answered_first(config, hwnd):
    # your first claude code call pops up a question over everything. that one's yours to answer
    if not claude_has_mic() or not any(t.kind == "Window" for t in read(hwnd)[1:]):
        return False
    log.info("claude is asking you something first")
    say("Claude is asking you something on the screen.")
    wait_for(lambda: find_stop(config) or not claude_has_mic(), 60)
    return bool(find_stop(config))


def start(config, stay=False):
    if claude_has_mic():
        log.info("claude is already using the mic")
        return bool(find_stop(config))

    began = time.time()
    for n in range(1, TRIES + 1):
        problem = try_start(config, stay)
        if not problem:
            log.info("voice mode on after %.1f sec", time.time() - began)
            # it can still be off from last time, but now you want to talk
            if find_button(config["muted_button"]) and not set_mic(config, on=True):
                log.warning("your mic is muted in claude, so it can't hear you")
            return True
        log.warning("try %d of %d: %s", n, TRIES, problem)

    log.error("voice mode didn't start")
    chime("error", wait=True)
    return False


def end(config):
    found = look_twice(lambda: find_stop(config))
    if not found and not claude_has_mic():
        log.info("no call to end")
        return False

    front = win32gui.GetForegroundWindow()
    if not found or not claude_has_mic():
        # the buttons and windows disagree, so the buttons are probably stale
        # showing claude wakes them up
        windows = claude_windows()
        if windows:
            bring_to_front(windows[0])
            time.sleep(0.5)
        found = look_twice(lambda: find_stop(config))
    if not found:
        if claude_has_mic():
            log.warning("claude has the mic but there's no stop button next to it")
        else:
            log.info("no call to end")
        return False

    stop, hwnd = found
    try:
        press(stop, config["stop_button"], config["code_stop_button"])
    except OOPS as error:
        log.warning("couldn't press stop: %r", error)

    def is_over():
        # claude's buttons don't update while it's minimized or the pc is locked
        # so only trust the mic then
        stale = win32gui.IsIconic(hwnd) or pc_locked()
        return not claude_has_mic() and (stale or not find_mic(config))

    ended = wait_for(is_over, 5)
    # pressing stop pulls claude to the front, so put back whatever was there
    if front and front not in claude_windows():
        bring_to_front(front)

    if ended:
        log.info("voice mode off")
    else:
        log.warning("pressed stop but the call is still going")
    return ended
