# see how well "hey jarvis" gets heard and pick a good cutoff
#   tune_wake.py          listens and prints a score each time (ctrl+c to stop)
#   tune_wake.py --tune   say it 10 times, get a suggested cutoff
#   tune_wake.py --mics   shows your mics
import argparse
import time

import settings
import wake
import sounddevice as sd  # after wake, see the note in there

FLOOR = 0.1  # under this is just noise
GAP = 6  # quiet chunks before one "hey jarvis" counts as done, about half a sec
TRIES = 10
GOAL = 9  # how many of the 10 it has to hear
WAIT = 62  # chunks we wait on each try, about 5 sec


class Ears:
    def __init__(self, stream, model):
        self.stream = stream
        self.model = model
        self.loudest = 0

    def score(self):
        audio = self.stream.read(wake.CHUNK)[0][:, 0]
        self.loudest = max(self.loudest, int(audio.max()), -int(audio.min()))
        return wake.score(self.model, audio)

    def skip(self, chunks):
        for _ in range(chunks):
            self.score()


def show_mics():
    mics, default = wake.list_mics()
    for i, name in mics.items():
        print(f"  {name}{'   (windows default)' if i == default else ''}")


def just_listen(ears, cutoff):
    print('listening, say "Hey Jarvis" (ctrl+c to stop)')
    started = time.time()
    heard, almost = [], []
    peak = quiet = 0
    try:
        while True:
            score = ears.score()
            if score >= FLOOR:
                if peak < cutoff <= score:
                    # show it right away, the final score comes after
                    print(time.strftime("%H:%M:%S  heard it"), end="", flush=True)
                peak, quiet = max(peak, score), 0
            elif peak:
                quiet += 1
                if quiet >= GAP:
                    if peak >= cutoff:
                        heard.append(peak)
                        print(f"  {peak:.2f}")
                    else:
                        almost.append(peak)
                        print(time.strftime("%H:%M:%S  almost  ") + f"  {peak:.2f}")
                    peak = 0
    except KeyboardInterrupt:
        pass
    except sd.PortAudioError as error:
        print(f"\nlost the mic: {error}")

    minutes = (time.time() - started) / 60
    print(f"\nran {minutes:.0f} min. heard it {len(heard)} times, almost {len(almost)} times")
    if almost:
        print(f"closest almost was {max(almost):.2f}")


def one_try(ears, cutoff):
    peak = quiet = 0
    for _ in range(WAIT):
        score = ears.score()
        peak = max(peak, score)
        quiet = 0 if score >= FLOOR else quiet + 1
        if peak >= cutoff and quiet >= GAP:
            break
    return peak


def suggest(peaks, cutoff):
    def hits(at):
        return sum(p >= at for p in peaks)

    print(f"\nheard you {hits(cutoff)} out of {len(peaks)} at cutoff {cutoff}")
    options = [n / 100 for n in range(90, 25, -5)]
    print("other cutoffs: " + "  ".join(f"{c:.2f}={hits(c)}" for c in options[::2]))

    if hits(cutoff) >= GOAL:
        print(f"{cutoff} works, keep it")
        return
    lower = next((c for c in options if c < cutoff and hits(c) >= GOAL), None)
    if lower:
        print(f"try {lower:.2f}, then run this again to make sure")
    else:
        print("a lower cutoff won't fix this one. check the mic with --mics, or get closer")


def tune(ears, cutoff):
    peaks = []
    for n in range(1, TRIES + 1):
        print(f'{n:2}/{TRIES}  say "Hey Jarvis"...  ', end="", flush=True)
        peak = one_try(ears, cutoff)
        peaks.append(peak)
        print(f"{peak:.2f}  {'heard you' if peak >= cutoff else 'missed'}", flush=True)
        ears.skip(GAP)  # little breather so tries don't run together
    suggest(peaks, cutoff)
    print(f"mic level peaked at {ears.loudest / 32768:.0%}")


def main():
    config = settings.load()
    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true", help="say it 10 times, get a suggested cutoff")
    parser.add_argument("--mics", action="store_true", help="show your mics")
    parser.add_argument("--mic", default=config["mic"], help="use this mic just for now (part of its name)")
    parser.add_argument("--cutoff", type=float, default=config["cutoff"], help="try a cutoff just for now")
    args = parser.parse_args()

    if args.mics:
        show_mics()
        return

    try:
        index, name = wake.find_mic(args.mic)
    except LookupError as error:
        parser.exit(1, f"{error}. try --mics\n")
    print("loading...")
    model = wake.load_model(config["vad_threshold"])
    print(f"mic: {name}\ncutoff: {args.cutoff}")
    if args.tune:
        # mic stays off until you hit enter
        input("sit where you normally sit, then press enter ")

    with wake.open_mic(index) as stream:
        ears = Ears(stream, model)
        ears.skip(20)  # model needs a sec to warm up
        if ears.loudest < 10:
            print("this mic is dead silent. muted, or the wrong one? try --mics")
        if args.tune:
            tune(ears, args.cutoff)
        else:
            just_listen(ears, args.cutoff)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nstopped")
