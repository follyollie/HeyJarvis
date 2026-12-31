# writes down what you say, in case it's something like "switch to the minecraft chat"
# runs on this pc, and audio never gets saved or sent
import hashlib
import json
import re
import sys
import threading
import urllib.request
from collections import deque
from difflib import SequenceMatcher
from http.client import HTTPException
from pathlib import Path

import numpy as np

from settings import log

NEW_CHAT, NEW_CODE = "a new chat", "a new project"

# moonshine, a small speech to text model. MIT license, https://github.com/moonshine-ai/moonshine
MODELS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent), "models")
WEB = (
    "https://huggingface.co/moonshine-ai/moonshine/resolve/"
    "48b4e427b587bcf67797a5be706d6ddc4a298149/onnx/merged/base/"
)
FILES = {
    # where it is on the web, and its sha256 so we know it's the right one
    "quantized/encoder_model.onnx": "1dd9ab0a7f987113d30affcba5a068d11c8f90fa0223caa3e491ade431ad9751",
    "quantized/decoder_model_merged.onnx": "cc9f3cd6698a369c6008b41aa60aa3fb3322e7f03c9bdf19d8e6b7200afca4f3",
    "float/tokenizer.json": "ad3a2ceb0e84e4da57451d86fa337f8116dcff5f5d106434f8aa0b0de89718b9",
}

# in chunks of 80 ms
TAIL = 4  # talking right after we hear "hey jarvis" is mostly just the "vis"
SHORT_WAIT = 8  # quiet this long = you only said "hey jarvis"
DONE = 9  # quiet this long = that was the whole sentence
LONG_WAIT = 25  # unless it was "switch to the...", cause then you're thinking of the name
GIVE_UP = 50  # didn't say anything else
NO_CLUE = 60  # no command yet? it's probably just noise, so start the call already
TOO_LONG = 110
# and on a call, where you don't need "hey jarvis" for it
LAST_BIT = 125  # you can talk forever there, so only the end of it counts
ENOUGH = 8  # nobody can ask for a chat any faster than this
BREAK = 6  # quiet this long = check what you said, the sooner the better cause claude hears it too
BREATH = 3  # and this is just a gap between words

# how people ask for a chat, like "can you switch over to the minecraft one"
POLITE = set("um uh so ok okay and then please now just can could would will you i we want wanna "
             "need like to let's lets let".split())
GO = set("switch change swap go get jump move hop flip take bring".split())  # these need a "to"
OPEN = set("open pull bring load resume".split())
MAKE = set("start make create begin give have".split())  # only for new chats
NEW = set("new fresh blank".split())
CHATS = set("chat chats session sessions project projects conversation thread".split())
LITTLE = set("me us it this that over back up on from a an the my our another".split())
SURE = CHATS | set("switch swap take back".split())  # you mean a chat and not something for claude
FILLER = CHATS | LITTLE | set(
    "your one some thing specific code claude called named about for please again now of in at to "
    "with it is where we were was i said you can and working talking talked ,".split()
)
# you kept talking, so the name is over
AND_THEN = set("and then so but because cause since if when while".split())
NAME_ENDS = AND_THEN | set(", i i'm i'll we can could please".split())
# "... real quick", "... right now", "... for a second"
TACKED_ON = set(
    "real really quick quickly right now again instead first next too for just a second sec minute "
    "moment bit from today yesterday earlier thanks thank you ok okay".split()
)

# on a call it works without "hey jarvis" too. most of what you say is for claude though, so it has
# to sound like you want it right now. this is what can come right before the "switch to..."
SMALL_TALK = (
    "so|ok|okay|and|but|then|now|well|oh|hey|yeah|yes|yep|no|nah|wait|alright|all right|right|sure|"
    "cool|nice|great|sweet|perfect|awesome|good|thanks|thank you|actually|anyway|also|just|like|"
    "please|maybe|real quick|go ahead and|claude|jarvis"
)
ASKING = re.compile(
    r"(?:^|, |\b(?:(?:can|could|would|will) (?:you|we)|(?:want|need|like) (?:you )?to|wanna|gotta|"
    rf"let's|lets|please) )(?:(?:{SMALL_TALK}),? )*$"
)
# you can just skip these
UMS = re.compile(
    r"[,.]* *\b(?:um+|uh+|you know|i mean|what's it called|"
    r"if (?:you (?:can|could|don't mind)|that's (?:ok|okay|fine))(?=[,.?!]|$))\b[,.]*"
)
FRESH_START = re.compile(r"\b(?:ok|okay|alright|all right|actually|anyway)\b")
A_STORY = re.compile(r"\b(?:say|says|said|saying|asked|(?:be|was|were|i'm) like)\b")
NOT_YET = set("if when whenever once after until".split())
NOT_REALLY = NOT_YET | set("case how why whether instead never don't didn't doesn't".split())
LATER = NOT_YET | {"later", "tomorrow", "tonight"}
FORGET_IT = re.compile(r"\b(?:never ?mind|forget (?:it|that)|hold on|it (?:didn't|doesn't))\b")
NO_NAME = set("other another different next last previous same first second new old main "
              "whole".split())


def download():
    # only the first time, and the exe has them built in
    for name, fingerprint in FILES.items():
        file = MODELS / Path(name).name
        if file.exists():
            continue
        log.info("downloading %s, only this once", file.name)
        try:
            with urllib.request.urlopen(WEB + name, timeout=30) as web:
                data = web.read()
            if hashlib.sha256(data).hexdigest() != fingerprint:
                raise ValueError("that's not the file we wanted")
            MODELS.mkdir(exist_ok=True)
            copy = file.with_suffix(".tmp")
            copy.write_bytes(data)
            copy.replace(file)
        except (OSError, HTTPException, ValueError) as error:
            log.warning("switching chats by voice won't work, the download failed: %s", error)
            return


class Moonshine:
    def __init__(self):
        import onnxruntime  # slow import, so it waits until we actually need it

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        self.encoder, self.decoder = (
            onnxruntime.InferenceSession(
                str(MODELS / f"{name}.onnx"), options, providers=["CPUExecutionProvider"]
            )
            for name in ("encoder_model", "decoder_model_merged")
        )
        pieces = json.loads((MODELS / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
        self.pieces = {number: piece for piece, number in pieces.items()}
        self.space = pieces["\u2581"]
        # it remembers what it wrote so far, and this is what an empty memory looks like
        self.blank = {
            part.name: np.zeros((0, part.shape[1], 1, part.shape[3]), np.float32)
            for part in self.decoder.get_inputs()
            if part.name.startswith("past")
        }

    def write(self, sound):
        # writes one piece of a word at a time, feeding it the last one until it says it's done
        start, stop = 1, 2
        heard = self.encoder.run(None, {"input_values": sound.astype(np.float32)[None] / 32768})[0]
        memory, piece, pieces = dict(self.blank), start, []
        for step in range(int(len(sound) / 16000 * 6.5) + 1):  # nobody talks faster than this
            guesses, *new_memory = self.decoder.run(None, {
                "input_ids": np.array([[piece]], np.int64),
                "encoder_hidden_states": heard,
                "use_cache_branch": np.array([step > 0]),
                **memory,
            })
            if step == 0:
                # if it starts with just a space, it goes on in chinese. no idea why
                guesses[0, -1, self.space] = -np.inf
            piece = int(guesses[0, -1].argmax())
            if piece == stop:
                break
            pieces.append(piece)
            for name, part in zip(memory, new_memory):
                if step == 0 or "decoder" in name:
                    memory[name] = part
        return "".join(self.pieces.get(p, "") for p in pieces).replace("\u2581", " ").strip()


class Writer:
    # the model takes 200 mb of memory but loads in half a sec, so it only sticks around when needed
    def __init__(self):
        self.model = None
        self.lock = threading.Lock()

    def get_ready(self):
        threading.Thread(target=self.load, daemon=True).start()

    def load(self):
        with self.lock:
            if self.model is None:
                try:
                    self.model = Moonshine()
                except Exception as error:  # onnx has its own kinds of errors for everything
                    log.warning("can't write down what you say: %s", error)
                    self.model = False  # so it won't try again all the time
            return self.model

    def rest(self):
        with self.lock:
            self.model = None

    def write(self, chunks):
        model = self.load()
        return model.write(np.concatenate(chunks)) if model else None


class Sentence:
    # the first thing you say after "hey jarvis", it's gone as soon as we know what it was
    def __init__(self, sound, noisy=False):
        self.sound = list(sound)  # has the "hey jarvis" in it too
        self.noisy = noisy  # claude was talking on your speakers, so some of it is in here
        self.said = self.quiet = 0
        self.patience = DONE
        self.peeked = 0  # how much we'd heard the last time we checked
        self.for_jarvis = False

    def add(self, audio, talking):
        self.sound.append(audio)
        self.said += talking
        self.quiet = 0 if talking else self.quiet + 1
        if talking:
            self.patience = DONE

    @property
    def started(self):
        return self.said > TAIL

    @property
    def over(self):
        if not self.started:
            return self.quiet > GIVE_UP
        return self.quiet >= self.patience or len(self.sound) > TOO_LONG

    def is_for_jarvis(self, writer):
        # while you're still talking: does this look like it's for me, or for claude
        if not self.started:
            return self.quiet < SHORT_WAIT
        if self.for_jarvis or len(self.sound) - self.peeked < 5:
            return True  # we already know, or there's not much new to check
        self.peeked = len(self.sound)
        text = writer.write(self.sound)
        if text is None:
            return False  # can't tell, so don't make you wait
        words = after_jarvis(text)
        if not self.quiet:
            words = words[:-1]  # you're in the middle of that one
        answer, _, sure = understand(words)
        self.for_jarvis = answer == "yes"
        waiting = sure or len(self.sound) < NO_CLUE
        return self.for_jarvis or answer == "not yet" and waiting

    def meaning(self, writer):
        # what it was once it's over, see understand
        if not self.started:
            return NOPE
        words = after_jarvis(writer.write(self.sound) or "")
        if self.noisy:
            # "hey jarvis, [bit of claude] open the..." so skip to the part that counts
            words = words[next((n for n, w in enumerate(words[:6]) if w in GO | OPEN | MAKE), 0):]
        return understand(words)


class Talk:
    # what you're telling claude on a call, in case you ask for another chat somewhere in there
    # it's only ever the last few secs, and they're gone once you stop talking
    def __init__(self):
        self.sound = deque(maxlen=LAST_BIT)  # each one is some audio and if there's talking in it
        self.unsure = []  # the newest ones. on speakers those could still turn out to be claude
        self.forget()

    def forget(self, wait=False):
        # wait = until there's a gap, or we'd start in the middle of a word
        self.sound.clear()
        self.unsure.clear()
        self.older = 0  # how many of the unsure ones were already there at the last check
        self.quiet = 0
        self.wait = wait
        self.looked = False

    def add(self, audio, talking):
        self.quiet = 0 if talking else self.quiet + 1
        if self.quiet > LONG_WAIT:
            self.forget()
        self.wait = self.wait and self.quiet < BREATH
        if not self.wait:
            self.unsure.append((audio, talking))
        if talking:
            self.looked = False

    def take(self, sentence):
        # that "hey jarvis" was for claude, but there could still be something further in
        if self.wait:
            return  # claude was talking too, maybe claude even said it
        self.forget()
        self.sound.extend((audio, True) for audio in sentence.sound)
        self.quiet = min(sentence.quiet, BREAK - 1)

    def check(self, claude):
        # is claude talking right now? if not, and it wasn't last time either, then that was you
        if claude:
            self.unsure.clear()
        self.sound.extend(self.unsure[:self.older])
        del self.unsure[:self.older]
        self.older = len(self.unsure)
        while len(self.sound) > 5 and not any(talking for _, talking in self.sound):
            self.sound.popleft()  # keeps a bit from before you start, words can begin really quiet

    def over(self, cut_off):
        # did you just stop? only says yes once. cut_off = claude started, so that's all we get
        stopped = self.quiet >= BREAK and not any(talking for _, talking in self.unsure)
        if self.looked or not (stopped or cut_off):
            return False
        self.looked = True
        return sum(talking for _, talking in self.sound) >= ENOUGH

    def last_bit(self):
        # when it's full, the start got cut off. it writes a lot better if that's not in a word
        gap = 0
        if len(self.sound) == LAST_BIT:
            gap = next((n for n, (_, talking) in enumerate(self.sound) if not talking), 0)
        return [audio for audio, _ in self.sound][gap:]


def sounds_like_jarvis(word):
    # it gets written in funny ways, like travis or hrvis
    return SequenceMatcher(None, word, "jarvis").ratio() > 0.6


def after_jarvis(text):
    # all the words after "hey jarvis"
    words = re.findall(r"\w[\w'&+-]*", text.lower())
    for n, word in enumerate(words[:5]):
        if sounds_like_jarvis(word):
            words = words[n + 1:]
            break
    # you said it twice cause nothing happened
    return after_jarvis(" ".join(words)) if words[:1] == ["hey"] and words[1:] else words


NOPE = "no", None, False


def understand(words):
    # are you asking for a chat? says yes, no or not yet, then which one, and if that's for sure
    # "open the garage" could be for claude, and an "um" could turn into anything
    left, asked = list(words), set()

    def skip(some):
        while left and left[0] in some:
            asked.add(left.pop(0))

    skip(POLITE)
    verb = left[0] if left else ""
    if verb not in GO | OPEN | MAKE:
        verb = re.sub("(ed|ing)$", "", verb)  # "opening the..."
    if verb in GO | OPEN | MAKE:
        asked.add(verb)
        left.pop(0)
        skip(LITTLE | CHATS if verb in GO else LITTLE)
    going = verb in GO and left[:1] in (["to"], ["into"])
    if going:
        left.pop(0)
    skip(LITTLE)

    if left and left[0] in NEW:
        # "a new chat" or "a new claude code project", but not "a new project plan"
        n = next((n for n, word in enumerate(left) if word not in NEW | {"claude", "code"}), None)
        if n is None:
            return "not yet", None, True
        if left[n] in CHATS and is_chat(left[n:n + 2]):
            code = {"code", "project"} & set(left[:n + 1])
            return "yes", NEW_CODE if code else NEW_CHAT, True
    if left and not going and verb not in OPEN:
        return NOPE
    n = next((n for n, word in enumerate(left) if word not in NO_NAME), 0)
    if left and left[n] in CHATS and is_chat(left[n:n + 2]):
        # "a different chat real quick, the minecraft one"
        rest = next((i for i in range(n + 1, len(left)) if left[i] not in TACKED_ON), len(left))
        if n or left[rest:rest + 1] == [","]:
            asked.update(left[:n + 1])
            del left[:rest]
            skip(LITTLE | {","})
    chat = " ".join(left)
    name = just_the_name(chat)
    if not pieces(name):
        return "not yet", None, verb in GO | OPEN | MAKE  # no name yet
    return "yes", chat, bool(SURE & asked) or is_chat(name.split())


def in_passing(text):
    # the same, but for when you didn't say "hey jarvis". so this one's picky, it has to be like
    # "yeah looks good. okay, actually, can you switch over to the minecraft chat"
    # gives the name and if you're sure to mean a chat, or nothing if you're just talking to claude
    text = UMS.sub("", text.lower())
    words = re.findall(r"\w[\w'&+-]*|[,.]", re.sub("[?!]", ".", re.sub("[;:]", ",", text)))

    for n in reversed(range(len(words))):
        begin = max((i + 1 for i in range(n) if words[i] == "."), default=0)
        before = " ".join(words[begin:n] + [""]).replace(" ,", ",").lstrip(", ")
        after = ["," if w == "." else w for w in words[n:]]
        verb = words[n]
        named = any(map(sounds_like_jarvis, re.findall(r"\bhey,? ([\w'-]+)", before)))
        if re.search(r"\bhey,? $", before) and sounds_like_jarvis(verb):
            # you did say it, we just didn't catch it
            answer, chat, _ = understand([w for w in after[1:] if w != ","])
            if answer == "yes" and not A_STORY.search(before):
                return chat, True
        if verb not in GO | OPEN or not right_now(before):
            continue
        if verb in ("move", "take", "bring", "get") and {"it", "this", "that"} & set(after[1:3]):
            continue  # that's moving a file or something

        answer, chat, _ = understand(after)
        if answer != "yes" or chat in (NEW_CHAT, NEW_CODE):
            continue
        name = just_the_name(chat)
        rest = chat[len(name):].replace(",", " ").split()
        if LATER & set(rest[:1]) or FORGET_IT.search(" ".join(rest)):
            continue  # "... once you're done", "... never mind"
        name_words = name.split()
        start = after[:len(after) - len(chat.split())]  # "switch chats to", "go to this chat, the"
        called_chat = is_chat(name_words) or bool({"chat", "chats"} & set(start))
        left = set(pieces(name)) - NO_NAME
        if left and (called_chat or verb in GO and (len(left) > 1 or "one" in name_words)):
            # "open the homework project" could be about a folder
            sure = named or called_chat and (verb in GO or "chat" in name_words)
            return name.replace(" ,", ""), sure
    return None


def right_now(before):
    # what came before it is a "can you..." or an "okay, now...", and not a "when i said..."
    asking = ASKING.search(before)
    if not asking:
        return False
    lead = before[:asking.start()]
    if A_STORY.search(" ".join(lead.split()[-12:])):
        return False
    return not NOT_REALLY & set(FRESH_START.split(lead)[-1].replace(",", " ").split())


def is_chat(words):
    # "minecraft chat" or "chat about taxes", but not "project file"
    return any(
        word in CHATS and (n + 1 == len(words) or words[n + 1] in FILLER | TACKED_ON)
        for n, word in enumerate(words)
    )


def just_the_name(chat):
    # without what you said after it, like "minecraft chat and ask it how it's going"
    words = chat.split()
    for n, word in enumerate(words):
        if word == "and" and CHATS & set(words[n + 2:n + 4]) and words[n + 1] not in GO | OPEN:
            continue  # "the salt and pepper chat"
        if word in NAME_ENDS and pieces(" ".join(words[:n])) or (
            # "that chat but i want it to...", "that chat from last week"
            word in AND_THEN | {"from"} and n and words[n - 1] in CHATS
        ):
            # but "... thing i was working on, that chat" is still part of it
            end = next((i for i in range(n, len(words)) if words[i] not in FILLER), len(words))
            words = words[:end] if CHATS & set(words[n:end]) else words[:n]
            break
    while words and words[-1] in TACKED_ON:
        words.pop()
    return " ".join(words)


def pieces(text):
    # just the words that say which chat it is
    return [w for w in re.findall(r"\w+", text.lower().replace("'", "")) if w not in FILLER]


def closeness(wanted, title):
    # how much of what you said is in the title, from 0 to 1
    said, has = pieces(wanted), pieces(title)
    if not said or not has:
        return 0
    size = sum(map(len, said))
    hits = sum(
        len(word) for word in said
        if any(SequenceMatcher(None, word, other).ratio() >= 0.8 for other in has)
    )
    # "wakeword" is the same thing as "wake word", so try it without the spaces too
    together = SequenceMatcher(None, "".join(said), "".join(has), autojunk=False)
    overlap = sum(part.size for part in together.get_matching_blocks() if part.size >= 4)
    return max(hits, overlap) / size


def best(wanted, titles):
    # the title that fits best, or none if nothing really does. when it's a tie the first one wins
    name = just_the_name(wanted)
    scores = []
    for title in titles:
        everything = closeness(wanted, title)
        scores.append((max(everything, closeness(name, title)), everything))
    top = max(scores, default=(0, 0))
    return scores.index(top) if top[0] >= 0.7 else None


def spot_on(wanted, title):
    # you said most of the title and nothing else, or all of it and maybe something else
    # "dark mode" isn't enough for "dark mode toggle bug"
    whole, only = closeness(title, wanted), closeness(wanted, title)
    return whole >= 0.6 and only >= 0.9 or whole >= 0.9 and len(pieces(title)) > 2
