# opens the chat or claude code project you asked for
# finds it in claude's own search box, which lists your recent ones before you type anything
import os
import time

from pywinauto.uia_defines import get_elem_interface
import win32con
import win32gui

import voice
import words
from settings import log
from sound import claude_has_mic
from window import (
    NEW_CHAT, NEW_CODE, OOPS, bring_to_front, claude_windows, do, find_button, press, read, wait_for,
)


def open_chat(config, wanted):
    # "opened", "here" if it already was, or nothing if there's no chat like that
    windows = claude_windows()
    if not windows:
        return ""
    hwnd = windows[0]
    bring_to_front(hwnd)
    if wanted in (words.NEW_CHAT, words.NEW_CODE):
        os.startfile(NEW_CHAT if wanted == words.NEW_CHAT else NEW_CODE)
        time.sleep(0.5)  # give the empty page a sec to show up
        hang_up(config)
        return "opened"

    # the search button hides together with the sidebar
    hidden = not find_button(config["search_button"]) and press_named(config["show_sidebar_button"])
    try:
        return search(config, hwnd, wanted)
    except OOPS as error:
        log.warning("claude's search didn't answer: %r", error)
        return ""
    finally:
        close_search(config, hwnd)
        if hidden:
            press_named(config["hide_sidebar_button"])


def nearby(config, wanted, sure):
    # looks for it in the sidebar without pressing anything, so you won't notice if it's not there
    # gives its whole title, "here" if you're already in it, or nothing
    windows = claude_windows()
    if not windows:
        return ""
    menu = config["chat_menu_button"] + " "
    buttons = [t.name for t in read(windows[0]) if t.kind == "Button" and t.name.startswith(menu)]
    here = title(windows[0])
    titles = [name for name in (b[len(menu):] for b in buttons) if name != here] + [here]
    pick = words.best(wanted, titles)
    if pick is None or not sure and not words.spot_on(wanted, titles[pick]):
        return ""
    return "here" if pick == len(titles) - 1 else titles[pick]


def press_named(name):
    found = find_button(name)
    return bool(found) and press(found[0], name)


def title(hwnd):
    # the window is called "some chat — Claude"
    return win32gui.GetWindowText(hwnd).rsplit(" \u2014 ", 1)[0]


def search(config, hwnd, wanted):
    # when two fit just as well, go for the kind you said or the kind you're in now
    tabs = [config["chats_tab"], config["code_tab"]]
    coding = find_button(config["code_start_button"], config["code_stop_button"])
    if coding or {"code", "project"} & set(wanted.split()):
        tabs.reverse()

    if not wait_for(lambda: press_named(config["search_button"]), 2):
        log.warning('can\'t find the "%s" button', config["search_button"])
        return ""
    found = [(tab, item.name) for tab in tabs for item in show_tab(config, hwnd, tab)]
    here = title(hwnd)
    pick = words.best(wanted, [name for _, name in found] + [here])
    if pick is None:
        return ""
    if pick == len(found):
        return "here"

    # going back to its tab makes a new list, so find it again
    items = show_tab(config, hwnd, found[pick][0])
    pick = words.best(wanted, [item.name for item in items])
    if pick is None:
        return ""
    name = items[pick].name
    do(items[pick].element, "Invoke", "Invoke")
    # the line in the list starts with the title, so that's how we know we're there
    wait_for(lambda: title(hwnd) != here and name.startswith(title(hwnd)), 5)
    hang_up(config)
    return "opened"


def hang_up(config):
    # leaving a normal chat ends the call by itself, but a claude code call just keeps going
    if not wait_for(lambda: not claude_has_mic(), 0.5):
        voice.end(config)


def search_box(config, hwnd):
    # everything inside claude's search box, or nothing if it's closed
    things = read(hwnd)
    for n, thing in enumerate(things):
        if n and thing.kind == "Window" and thing.name == config["search_button"]:
            inside = things[n + 1:]
            end = next((i for i, t in enumerate(inside) if t.depth <= thing.depth), None)
            return inside[:end]
    return []


def tab_items(config, hwnd):
    return [thing for thing in search_box(config, hwnd) if thing.kind == "ListItem"]


def show_tab(config, hwnd, name):
    # goes to one of the tabs in the search box and comes back with what it lists
    def find():
        box = search_box(config, hwnd)
        return next((t.element for t in box if t.kind == "TabItem" and t.name == name), None)

    def names():
        return [item.name for item in tab_items(config, hwnd)]

    tab = wait_for(find, 2)
    if not tab:
        return []
    before = []
    if not get_elem_interface(tab, "SelectionItem").CurrentIsSelected:
        before = names()
        do(tab, "SelectionItem", "Select")
    wait_for(lambda: names() not in ([], before), 0.5)
    return tab_items(config, hwnd)


def close_search(config, hwnd):
    # escape goes straight to claude, and only if the box is really open
    if search_box(config, hwnd):
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, win32con.VK_ESCAPE, 0x10001)
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, win32con.VK_ESCAPE, 0xC0010001)
        wait_for(lambda: not search_box(config, hwnd), 1)
