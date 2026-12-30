# the ears: mic + "hey jarvis" model
# all of it runs on this pc, audio never gets saved or sent
import queue
import sys
import time
from collections import deque
from types import SimpleNamespace

import sound  # has to load before sounddevice, they're picky about who goes first
import sounddevice as sd
from settings import IS_EXE, log

WORD = "hey_jarvis"
RATE = 16000
CHUNK = 1280  # 80 ms, the size the model wants


def list_mics():
    # only wasapi, the others just repeat the same mics with the names cut off
    api = next((a for a in sd.query_hostapis() if "WASAPI" in a["name"]), None)
    if not api:
        raise LookupError("windows says there's no audio at all")
    mics = {}
    for i in api["devices"]:
        device = sd.query_devices(i)
        if device["max_input_channels"] > 0:
            mics[i] = device["name"]
    return mics, api["default_input_device"]


def find_mic(name=""):
    mics, default = list_mics()
    if not name:
        if default not in mics:
            raise LookupError("windows doesn't have a default mic right now")
        return default, mics[default]
    for i, full_name in mics.items():
        if name.lower() in full_name.lower():
            return i, full_name
    raise LookupError(f'no mic with "{name}" in its name')


def open_mic(index, callback=None):
    # auto_convert = windows turns whatever the mic gives into 16k mono
    return sd.InputStream(
        device=index,
        samplerate=RATE,
        channels=1,
        dtype="int16",
        blocksize=CHUNK,
        callback=callback,
        extra_settings=sd.WasapiSettings(auto_convert=True),
    )


def load_model(vad_threshold):
    # openwakeword drags in scipy and scikit-learn for a training thing we never use
    # skipping that starts twice as fast and saves a ton of memory
    sys.modules["openwakeword.custom_verifier_model"] = SimpleNamespace(train_custom_verifier=None)
    # slow imports, so they wait until we actually need them
    from openwakeword.model import Model
    from openwakeword.utils import download_models

    if not IS_EXE:
        download_models([WORD])  # only downloads the first time, the exe has them built in
    model = Model(
        wakeword_models=[WORD],
        inference_framework="onnx",
        vad_threshold=vad_threshold,
    )
    model.before = 0
    return model


def score(model, audio):
    # singing can set it off for a split second, but a real "hey jarvis" lasts longer
    # so this gives the lower one of the last two scores
    now = float(model.predict(audio)[WORD])
    lower, model.before = min(now, model.before), now
    return lower


def was_speech(model):
    # scoring already checked if somebody's talking, so this just looks it up
    return bool(model.vad.prediction_buffer[-1] >= model.vad_threshold)


def forget(model):
    model.reset()
    model.before = 0
    model.vad.reset_states()
    model.vad.prediction_buffer.clear()


class Mic:
    # keeps the mic running, and gets it back if it gets unplugged or the pc sleeps
    def __init__(self, config):
        self.config = config
        self.chunks = queue.Queue()
        self.recent = deque(maxlen=20)  # the last sec and a half, so it has all of "hey jarvis"
        self.stream = None
        self.working = None  # don't know yet
        self.open()

    def open(self):
        self.close()
        self.flush()
        self.resting = False
        self.name = self.config["mic"]  # blank = follow the windows default
        self.default = sound.default_mic()
        self.last_check = time.time()
        try:
            # portaudio only notices new or missing mics when it restarts
            if sd._initialized:
                sd._terminate()
            sd._initialize()
            index, self.full_name = find_mic(self.name)
            self.stream = open_mic(index, self.hear)
            self.stream.start()
        except (LookupError, sd.PortAudioError) as error:
            self.lost(error)

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None

    def rest(self):
        # lets go of the mic completely, reading again picks it back up
        self.close()
        self.flush()
        self.resting = True
        self.working = None

    def flush(self):
        while not self.chunks.empty():
            self.chunks.get()
        self.recent.clear()
        self.last_heard = time.time()

    def hear(self, audio, frames, when, status):
        self.chunks.put((time.time(), audio[:, 0].copy()))

    def lost(self, why):
        if self.working is not False:  # only say it once
            log.warning("lost the mic (%s), trying to get it back", why)
        self.working = False

    def read(self):
        # next 80 ms of sound, or nothing if the mic is gone right now
        if self.resting:
            self.open()
        elif self.config["mic"] != self.name:
            self.working = None
            self.open()  # you picked another one in the menu
        try:
            when, audio = self.chunks.get(timeout=2)
        except queue.Empty:
            self.lost("it went quiet")
            self.open()
            return None

        gap, self.last_heard = when - self.last_heard, when
        if gap > 5:
            log.info("the pc was probably asleep, reopening the mic")
            self.open()
            return None
        if not self.name and when - self.last_check > 5:
            self.last_check = when
            if sound.default_mic() != self.default:
                log.info("windows switched to another mic, following it")
                self.working = None
                self.open()
                return None

        if not self.working:
            log.info("listening on %s", self.full_name)
            self.working = True
        self.recent.append(audio)
        return audio
