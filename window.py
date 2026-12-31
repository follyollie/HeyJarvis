# claude's window: finds it, reads what's in it and presses buttons by name
import ctypes
import os
import time
from collections import namedtuple

from pywinauto import Desktop  # has to come before comtypes or it complains
from pywinauto.findwindows import ElementNotFoundError
from pywinauto.uia_defines import IUIA, NoPatternInterfaceError, get_elem_interface
import comtypes.client
import pywintypes
import win32api
import win32con
import win32gui
import win32process
from comtypes import COMError
from comtypes.automation import VARIANT
from comtypes.gen import UIAutomationClient as uia
from win32com.shell import shell, shellcon

from settings import log

comtypes.client.GetModule("oleacc.dll")  # makes the next line work
from comtypes.gen.Accessibility import IAccessible

NEW_CHAT = "claude://claude.ai/new?surface=chat"
NEW_CODE = "claude://claude.ai/epitaxy"  # an empty claude code project
PUSH_BUTTON = 43  # what the old accessibility calls a button
SIGN_IN_INFO = 25  # who's signed in to windows, and if the pc is locked
# claude redrew while we were looking, or the button can't be pressed
OOPS = (COMError, ElementNotFoundError, NoPatternInterfaceError, pywintypes.error)

Thing = namedtuple("Thing", "depth kind name element")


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


def pc_locked():
    # is the lock screen up right now
    info, size = ctypes.c_void_p(), ctypes.c_ulong()
    windows = ctypes.windll.wtsapi32
    if not windows.WTSQuerySessionInformationW(
        None, -1, SIGN_IN_INFO, ctypes.byref(info), ctypes.byref(size)
    ):
        return False
    lock = ctypes.cast(info, ctypes.POINTER(ctypes.c_long))[4]  # the 5th number in there
    windows.WTSFreeMemory(info)
    return lock == 0  # 1 is unlocked, and -1 means windows doesn't know


def wait_for(check, seconds):
    end = time.time() + seconds
    while True:
        result = check()
        if result or time.time() > end:
            return result
        time.sleep(0.1)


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
    # every button and tab claude has right now, for when an update renames the ones we need
    names = set()
    for wait in (1.5, 0):  # the first look is usually empty
        for hwnd in claude_windows():
            names.update(t.name for t in read(hwnd) if t.kind in ("Button", "TabItem"))
        time.sleep(wait)
    return sorted(filter(None, names), key=str.lower)


def read(hwnd):
    # everything in the window, top to bottom. one big read is way faster than lots of small ones
    things = []

    def walk(element, depth):
        kind = IUIA().known_control_type_ids.get(element.CachedControlType, "")
        things.append(Thing(depth, kind, element.CachedName or "", element))
        inside = element.GetCachedChildren()
        for i in range(inside.Length if inside else 0):
            walk(inside.GetElement(i), depth + 1)

    try:
        wanted = IUIA().iuia.CreateCacheRequest()
        wanted.TreeScope = uia.TreeScope_Subtree
        wanted.AddProperty(uia.UIA_NamePropertyId)
        wanted.AddProperty(uia.UIA_ControlTypePropertyId)
        walk(IUIA().iuia.ElementFromHandleBuildCache(hwnd, wanted), 0)
    except OOPS:
        pass
    return things


def on_page(words):
    # is this written anywhere in claude right now
    return any(words in thing.name.lower() for hwnd in claude_windows() for thing in read(hwnd))


def do(element, pattern, action):
    # like do(element, "Invoke", "Invoke"). windows sorts what you can do to things into patterns
    getattr(get_elem_interface(element, pattern), action)()


def press(button, *names):
    # check the name one last time, the page can change under us
    if button.element_info.name not in names:
        return False
    try:
        button.invoke()
    except NoPatternInterfaceError:
        button.expand()  # a few of claude's buttons only answer to this
    return True


def nudge(element):
    # claude stops updating its buttons while it's minimized or covered up
    # telling it to scroll to one that's already there makes it catch up, and nothing moves
    do(element, "ScrollItem", "ScrollIntoView")


def press_quietly(hwnd, name):
    # a normal press pulls claude in front of whatever you're doing. the older kind of
    # accessibility doesn't, and it works while claude is minimized too
    top = ctypes.POINTER(IAccessible)()
    ctypes.oledll.oleacc.AccessibleObjectFromWindow(
        hwnd, win32con.OBJID_CLIENT, ctypes.byref(IAccessible._iid_), ctypes.byref(top)
    )
    # pressing also moves the cursor to the button, so if you were typing, put it back
    typing = IUIA().get_focused_element() if hwnd == win32gui.GetForegroundWindow() else None
    todo = [top]
    while todo:
        thing = todo.pop()  # bottom of the page first, that's where the voice buttons are
        try:
            if thing.accName(0) == name and thing.accRole(0) == PUSH_BUTTON:
                thing.accDoDefaultAction(0)
                if typing:
                    typing.SetFocus()
                return True
            todo += children(thing)
        except OOPS:
            pass  # that part of the page is gone already
    return False


def children(thing):
    count = thing.accChildCount
    if not count:
        return
    slots, filled = (VARIANT * count)(), ctypes.c_long()
    ctypes.oledll.oleacc.AccessibleChildren(thing, 0, count, slots, ctypes.byref(filled))
    for slot in slots[: filled.value]:
        if hasattr(slot.value, "QueryInterface"):
            yield slot.value.QueryInterface(IAccessible)
