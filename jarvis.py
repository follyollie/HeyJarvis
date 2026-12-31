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

import chats
import settings
import tray
import voice
import wake
import window
import words
from settings import log
from turns import Turns

COOL_DOWN = 2  # secs to keep ignoring "hey jarvis" after a call
TALKING = 3  # speech chunks in a row that count as talking, about a quarter sec
SAME_ONE = 25  # chunks after "hey jarvis" where it's still the same one we already heard
CLICK = 0.7  # claude makes a sound when a call starts or the mic goes on or off, that's not talking
HOTKEY = ord("J")  # plus ctrl and alt
QUIT_BELL = "jarvis please quit"


class Jarvis:
    def __init__(self, config):
        self.config = config
        self.show = lambda state: None  # the icon plugs itself in here
        self.state = None
        self.model = None
        self.mic = None
        self.turns = Turns()
        self.writer = words.Writer()
        self.sentence = None  # what you're saying after "hey jarvis"
        self.talk = words.Talk()  # and what you're telling claude on a call
        self.streak = 0  # how many chunks in a row you've been talking
        self.score = 0
        self.since_heard = SAME_ONE
        self.calling = False
        self.we_muted = False
        self.clicked = 0  # when claude made its last click sound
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
                locked = window.pc_locked()
                if sound.claude_has_mic():
                    last_busy = now  # you started a call yourself, so stay out of it
            busy = now - last_busy <= COOL_DOWN + 1
            resting = self.paused or locked

            if busy:
                self.look("call")
            elif resting:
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
                self.sentence = None
                return True

            if resting:
                if not self.mic.resting:
                    if locked:
                        log.info("your pc is locked, so i'm not listening")
                    self.mic.rest()
                    wake.forget(self.model)
                time.sleep(0.1)
                continue

            if self.listen() and not busy:
                self.heard_you()
                return True
        return False

    def listen(self):
        # hears the next 80 ms and says if that was "hey jarvis"
        audio = self.mic.read()
        if audio is None:
            self.streak = 0
            return False
        # always score it, even when we ignore it, so the model stays caught up
        self.score = wake.score(self.model, audio)
        talking = wake.was_speech(self.model)
        self.streak = self.streak + 1 if talking else 0
        if self.sentence:
            self.sentence.add(audio, talking)
        elif self.calling and self.config["switch_without_hey_jarvis"]:
            self.talk.add(audio, talking)
        self.since_heard += 1
        if self.score < self.config["cutoff"] or self.since_heard < SAME_ONE:
            return False
        self.since_heard = 0
        return True

    def heard_you(self):
        # you might keep going, like "hey jarvis, switch to the minecraft one"
        log.info('heard "Hey Jarvis", score %.2f', self.score)
        turns = self.turns
        noisy = turns.echo and time.time() - turns.claude_talked < 1
        self.sentence = words.Sentence(self.mic.recent, noisy)
        self.talk.forget()
        self.writer.get_ready()

    def answer(self):
        self.look("call")
        sound.chime("heard")
        wanted = went = None
        if self.sentence:
            voice.show(self.config)  # the slow part, so do it while you're still talking
            wanted = self.hear_you_out()
        if wanted:
            went = self.switch_to(*wanted)
        if went or not wanted or not wanted[1]:
            self.calling = self.start_call(stay=bool(went))
        self.hotkey = False  # in case you got impatient and hit it while claude was opening

    def start_call(self, stay):
        started = voice.start(self.config, stay)
        self.we_muted = False
        if started:
            sound.chime("ready")
        return started

    def hear_you_out(self):
        # if you kept talking after "hey jarvis", waits to see if it's for me
        while not self.quitting and self.mic.working:
            self.listen()
            wanted = self.asked_for()
            if wanted or not self.sentence:
                return wanted
            if self.mic.chunks.empty() and not self.sentence.is_for_jarvis(self.writer):
                break  # it's for claude. if not, we'll still catch it once the call is on
        return None

    def asked_for(self):
        # the chat you want, once you're done saying it
        sentence = self.sentence
        if not sentence or not sentence.over:
            return None
        answer, chat, sure = sentence.meaning(self.writer)
        if answer == "not yet" and sentence.patience < words.LONG_WAIT:
            sentence.patience = words.LONG_WAIT
            return None
        self.sentence = None
        if answer == "yes":
            return chat, sure
        if sentence.started and self.config["switch_without_hey_jarvis"]:
            self.talk.take(sentence)
        return None

    def overheard(self):
        # you can also just say "okay, actually, can you go to the minecraft chat" to claude
        # but most of what you say isn't that, so it has to be a chat you really have
        wanted = words.in_passing(self.writer.write(self.talk.last_bit()) or "")
        if not wanted:
            return False
        chat, sure = wanted
        near = chats.nearby(self.config, chat, sure)
        if near == "here" or not near and not sure:
            return False
        self.talk.forget()
        if near:
            sound.chime("heard")
            voice.end(self.config)  # right away, claude heard that too and would answer it
        went = self.switch_to(near or chat, sure=True, quietly=True)
        return went == "opened" or bool(near)  # we hung up, so you need a new call either way

    def was_claude(self, now):
        # on speakers, claude could be reading you something like "say hey jarvis, switch to..."
        # if it was really you, claude stopped talking to listen
        turns = self.turns
        return turns.echo and now - turns.claude_talked < 1.2 and window.on_page("hey jarvis")

    def switch_to(self, chat, sure, quietly=False):
        # opens the chat you asked for, see chats.py for what comes back
        name = words.just_the_name(chat)
        went = chats.open_chat(self.config, chat)
        # if it wasn't about a chat, what you said is nobody's business. so that's not in the log
        if went:
            log.info('found "%s"', name)
        elif sure:
            log.info('claude\'s search doesn\'t have "%s"', name)
            if not quietly:
                self.say("I couldn't find " + " ".join(words.pieces(name)[:5]))
        else:
            log.info("that wasn't about a chat")
        return went

    def say(self, line):
        sound.say(line)
        self.mic.flush()  # or we'd hear ourselves

    def stay_on_call(self):
        # hangs around until the call is over, or ends it once it's been quiet too long
        # true means there's still a call, cause you switched chats or we're quitting
        self.look("call")
        if not self.sentence:
            self.mic.flush()
        if self.config["switch_without_hey_jarvis"]:
            self.writer.get_ready()
        turns = self.turns
        turns.new_call(time.time())
        self.clicked = time.time()
        claude, mixed, doing = False, False, ""
        next_check = next_look = gone = lost = 0
        while not self.quitting:
            if self.hotkey:
                self.hotkey = False
                log.info("hotkey, hanging up")
                if voice.end(self.config):
                    return False
            if window.pc_locked():
                # you left, so nobody else gets to talk to claude or me
                self.mic.rest()
                log.info("your pc is locked, hanging up")
                if voice.end(self.config) or not voice.on_call(self.config):
                    return False
                time.sleep(5)  # didn't work, so try again in a bit
                continue

            heard = self.listen()
            now = time.time()
            if heard:
                self.heard_you()
                if not turns.yours:
                    turns.give(now, yours=True, you_first=True)
                    self.new_turn("your turn")

            wanted = self.asked_for()
            if wanted and self.was_claude(now):
                log.info("claude said that, not you")
                wanted = None
            if wanted and self.switch_to(*wanted) == "opened":
                return self.start_call(stay=True)

            clicking = now - self.clicked < CLICK
            if now >= next_check and not clicking:
                next_check = now + 0.2
                claude = sound.claude_is_talking()
                # on speakers claude's words end up in what you say, so that doesn't count
                mixed = claude and turns.echo is not False
                self.talk.check(mixed)
            if self.talk.over(cut_off=mixed) and self.overheard():
                return self.start_call(stay=True)
            if mixed:
                self.talk.forget(wait=True)
            # on speakers it could be claude's voice, and right after a click we can't tell
            you = self.streak >= TALKING and not (clicking and turns.echo)
            if now >= next_look:
                # needs a few in a row, in case claude just blinked
                gone = 0 if voice.on_call(self.config) else gone + 1
                if gone >= 4:
                    log.info("call is over")
                    return False
                mic, now_doing = voice.look(self.config)
                # a really long chat takes a while to read, so look at those less often
                next_look = now + max(0.4, 5 * (time.time() - now))
                lost = 0 if mic else lost + 1
                if mic or lost > 5:
                    doing = now_doing
                if self.we_muted and turns.yours:
                    self.unmute()  # it didn't work the first time, or something broke
                elif self.we_muted and mic == "on":
                    # you turned it back on yourself, so you've got something to say
                    self.we_muted = False
                    turns.give(now, yours=True, you_first=True)
                    self.look("call")

            change = turns.update(now, you, claude, doing)
            if change:
                self.new_turn(change)

            limit = self.config["hang_up_after"]
            if turns.quiet_for(now) >= limit:
                log.info("nobody talked for %g sec, hanging up", limit)
                if voice.end(self.config):
                    return False
                turns.give(now, yours=True)  # didn't work, so try again after another quiet stretch
        return True

    def new_turn(self, change):
        # turns your mic off while claude is busy, and back on when it's your turn again
        wants_this = self.config["mic_off_while_claude_works"]
        if change == "claude's turn":
            # if you muted yourself, leave it like that
            if wants_this and voice.look(self.config)[0] == "on":
                self.we_muted = self.press_mic(on=False)
            if self.we_muted:
                self.look("claude's turn")
            return
        if not wants_this and not self.we_muted:
            return
        if change == "job done":
            self.say(self.config["done_line"])
        elif change == "claude is asking":
            self.say(self.config["asking_line"])
        if self.we_muted:
            self.unmute(quietly=change == "you kept going")

    def press_mic(self, on):
        worked = voice.set_mic(self.config, on)
        self.clicked = time.time()
        return worked

    def unmute(self, quietly=False):
        if self.press_mic(on=True):
            self.we_muted = False
            self.look("call")
            if not quietly:
                sound.chime("ready")
        else:
            log.warning("couldn't turn your mic back on in claude, trying again")

    def run(self):
        try:
            while not self.quitting:
                try:
                    if not self.mic:
                        self.look("starting")
                        words.download()
                        self.model = wake.load_model(self.config["vad_threshold"])
                        self.mic = wake.Mic(self.config)
                    if not self.calling and self.wait_for_go():
                        self.answer()
                    while self.calling and not self.quitting:
                        self.calling = self.stay_on_call()
                    if self.quitting:
                        break
                    # let the echo die down, then forget everything we heard meanwhile
                    time.sleep(COOL_DOWN)
                    self.mic.flush()
                    wake.forget(self.model)
                    self.sentence = None
                    self.talk.forget()
                    self.writer.rest()
                    if self.paused:
                        log.info("still paused")
                    elif not window.pc_locked():
                        log.info("listening again")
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
    names = window.button_names() or ["claude isn't open. open it on a normal chat and try again"]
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
