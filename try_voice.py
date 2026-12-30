# starts and ends voice mode by hand, no wake word
#   try_voice.py           starts it, hangs up after 20 seconds
#   try_voice.py start     just starts it
#   try_voice.py end       just ends it
#   try_voice.py buttons   lists claude's buttons, presses nothing
import argparse
import time

import settings
import voice
import window


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", default="both", choices=["both", "start", "end", "buttons"])
    parser.add_argument("--seconds", type=float, default=20, help="how long to stay on the call")
    args = parser.parse_args()

    if args.action == "buttons":
        for name in window.button_names():
            print(" ", name.encode("ascii", "replace").decode())
        return

    settings.setup_log()
    config = settings.load()
    if args.action == "end":
        voice.end(config)
        return
    if voice.start(config) and args.action == "both":
        print(f"talk to claude, hanging up in {args.seconds:g} seconds")
        try:
            time.sleep(args.seconds)
        finally:
            voice.end(config)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("stopped")
