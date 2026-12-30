# starts and ends claude's voice mode by pressing its own buttons
# never types, and never presses anything except voice start and stop
import os
import time

from pywinauto import Desktop  # has to come before comtypes or it complains
from pywinauto.findwindows import ElementNotFoundError
from pywinauto.uia_defines import NoPatternInterfaceError
import pywintypes
import win32api
import win32con
import win32gui
import win32process
from comtypes import COMError
from win32com.shell import shell, shellcon

from settings import log
from sound import chime, claude_has_mic

NEW_CHAT = "claude://claude.ai/new?surface=chat"
TRIES = 3  # first go + 2 retries
# claude redrew while we were looking, or the button can't be pressed
OOPS = (COMError, ElementNotFoundError, NoPatternInterfaceError, pywintypes.error)


def claude_installed():
    # is there any app here that opens claude:// links
    links = shell.AssocCreate()
    try:
        links.Init(0, "claude")
        return bool(links.GetString(0, shellcon.ASSOCSTR_FRIENDLYAPPNAME))
    except pywintypes.com_error:
        return False


def exe_name(hwnd):
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    return os.path.basename(win32process.GetModuleFileNameEx(process, 0)).lower()


def claude_windows():
    # front to back. checks the exe because a browser tab can be called claude too
    found = []

    def check(hwnd, _):
        try:
            if (
                win32gui.IsWindowVisible(hwnd)
                and win32gui.GetWindowText(hwnd)
                and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"
                and exe_name(hwnd) == "claude.exe"
            ):
                found.append(hwnd)
        except pywintypes.error:
            pass  # window closed on us or won't say what it is
        return True

    win32gui.EnumWindows(check, None)
    return found


def bring_to_front(hwnd):
    try:
        # only if minimized, or this would shrink a maximized window
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        front = win32gui.GetForegroundWindow()
        if front == hwnd:
            return
        # windows only lets the app in front switch windows, so team up with it for a sec
        me = win32api.GetCurrentThreadId()
        them = win32process.GetWindowThreadProcessId(front)[0] if front else me
        if them != me:
            win32process.AttachThreadInput(me, them, True)
        try:
            win32gui.SetForegroundWindow(hwnd)
        finally:
            if them != me:
                win32process.AttachThreadInput(me, them, False)
    except pywintypes.error as error:
        # it does this when a menu is open somewhere. pressing the button brings claude up anyway
        log.info("windows wouldn't switch to claude yet: %s", error.strerror)


def find_button(*names):
    # returns the button and the window it's in
    for hwnd in claude_windows():
        for name in names:
            try:
                window = Desktop(backend="uia").window(handle=hwnd)
                for button in window.descendants(title=name, control_type="Button"):
                    if button.is_enabled():
                        return button, hwnd
            except OOPS:
                pass
    return None


def button_names():
    # every button claude has right now, for when an update renames the ones we need
    names = set()
    for wait in (1.5, 0):  # the first look is usually empty
        for hwnd in claude_windows():
            try:
                window = Desktop(backend="uia").window(handle=hwnd)
                for button in window.descendants(control_type="Button"):
                    names.add(button.element_info.name)
            except OOPS:
                pass
        time.sleep(wait)
    return sorted(filter(None, names), key=str.lower)


def find_mic(config):
    return find_button(config["mic_button"], config["muted_button"])


def find_stop(config):
    # the stop we want sits in a tiny group with the mic button
    # any other stop just stops a text reply, so those get left alone
    found = find_mic(config)
    if not found:
        return None
    group, hwnd = found
    try:
        for _ in range(3):
            group = group.parent()
            buttons = group.descendants(control_type="Button")
            stops = [b for b in buttons if b.element_info.name == config["stop_button"]]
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


def press(button, name):
    # check the name one last time, the page can change under us
    if button.element_info.name != name:
        return False
    try:
        button.invoke()
    except NoPatternInterfaceError:
        button.expand()  # a few of claude's buttons only answer to this
    return True


def wait_for(check, seconds):
    end = time.time() + seconds
    while True:
        result = check()
        if result or time.time() > end:
            return result
        time.sleep(0.1)


def look_twice(check):
    # claude turns its accessibility info on late, so the first look can come back empty
    return check() or time.sleep(1.5) or check()


def find_start(config):
    def look():
        return find_button(config["start_button"])

    windows = claude_windows()
    if windows:
        bring_to_front(windows[0])
        found = look_twice(look)
        if found:
            return found

    # claude is closed, or there's no chat on screen
    log.info("opening a new chat" if windows else "claude is closed, opening it")
    os.startfile(NEW_CHAT)
    return wait_for(look, 10 if windows else 40)


def try_start(config):
    # returns what went wrong, or nothing if it worked
    try:
        if not claude_windows() and not claude_installed():
            return "the claude app isn't on this pc, get it at claude.ai/download"
        found = find_start(config)
        if not found:
            return f'can\'t find the "{config["start_button"]}" button'
        button, hwnd = found
        bring_to_front(hwnd)
        if not press(button, config["start_button"]):
            return "the voice button changed before we could press it"
        if not wait_for(lambda: find_stop(config), 8):
            if not claude_has_mic():
                return "pressed the voice button but no call started"
            # can't hang this one up ourselves, so go to a new chat, that ends it
            os.startfile(NEW_CHAT)
            wait_for(lambda: not claude_has_mic(), 5)
            stop, mic = config["stop_button"], config["mic_button"]
            return f'a call started, but there\'s no "{stop}" button next to "{mic}"'
    except OOPS as error:
        return f"claude didn't answer: {error!r}"
    return None


def start(config):
    if claude_has_mic():
        log.info("claude is already using the mic")
        return bool(find_stop(config))

    began = time.time()
    for n in range(1, TRIES + 1):
        problem = try_start(config)
        if not problem:
            log.info("voice mode on after %.1f sec", time.time() - began)
            if find_button(config["muted_button"]):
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
            log.warning('claude has the mic but there\'s no "%s" button next to it', config["stop_button"])
        else:
            log.info("no call to end")
        return False

    stop, hwnd = found
    try:
        press(stop, config["stop_button"])
    except OOPS as error:
        log.warning("couldn't press stop: %r", error)

    def is_over():
        # a minimized window never updates its buttons, so only trust the mic there
        return not claude_has_mic() and (win32gui.IsIconic(hwnd) or not find_mic(config))

    ended = wait_for(is_over, 5)
    # pressing stop pulls claude to the front, so put back whatever was there
    if front and front not in claude_windows():
        bring_to_front(front)

    if ended:
        log.info("voice mode off")
    else:
        log.warning("pressed stop but the call is still going")
    return ended
