# listens to what you say right after "hey jarvis", in case it's something like
# "switch to the minecraft chat". runs on this pc, and audio never gets saved or sent
import hashlib
import json
import re
import sys
import threading
import urllib.request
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
    "with it is where we were was i said you can and".split()
)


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
            if not self.model:
                try:
                    self.model = Moonshine()
                except Exception as error:  # onnx has its own kinds of errors for everything
                    log.warning("can't write down what you say: %s", error)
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


def after_jarvis(text):
    # all the words after "hey jarvis". it gets written in funny ways, so go by what it looks like
    words = re.findall(r"[\w'&+-]+", text.lower())
    for n, word in enumerate(words[:5]):
        if SequenceMatcher(None, word, "jarvis").ratio() > 0.6:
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
    chat = " ".join(left)
    if not pieces(chat):
        return "not yet", None, verb in GO | OPEN | MAKE  # no name yet
    return "yes", chat, bool(SURE & asked) or is_chat(left)


def is_chat(words):
    # "minecraft chat" or "chat about taxes", but not "project file"
    return any(
        word in CHATS and (n + 1 == len(words) or words[n + 1] in FILLER)
        for n, word in enumerate(words)
    )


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
    # you might say more after the name, like "... and ask it how it's going", so try without that too
    ways = [wanted, re.split(r"\s+(?:and|then|so)\s+", wanted)[0]]
    scores = [max(closeness(way, title) for way in ways) for title in titles]
    top = max(scores, default=0)
    return scores.index(top) if top >= 0.7 else None
