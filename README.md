# Jarvis

Say "Hey Jarvis" and Claude picks up. It opens the Claude desktop app in voice mode, hands free, and then you're just talking to Claude.

The listening happens on your PC. Nothing gets recorded or sent, and it only ever presses Claude's voice start and stop buttons.

## Get it (Windows 10 or 11)

1. Get the [Claude desktop app](https://claude.ai/download) and sign in. Start voice mode by hand once, so it can ask for your mic.
2. Run `JarvisSetup.exe`. Windows doesn't know the app yet, so click **More info**, then **Run anyway**.
3. Say "Hey Jarvis".

To update, run the newer setup. To remove it, uninstall it in Windows settings.

## Use it

* The first chime means it heard you. The second one means Claude is ready for you to talk.
* **Ctrl+Alt+J** starts or ends a call by hand.
* The call ends by itself after 60 seconds of nobody talking.
* The round J by the clock is green when it's listening, blue on a call, and grey when it's paused or stuck. It might be hiding behind the little arrow.
* Right click the J for pause, sensitivity, microphone, start with Windows, the log, and quit.

## If a Claude update breaks it

Jarvis finds Claude's buttons by name, so it breaks if an update renames one. You'd hear the first chime, then an error sound about half a minute later.

1. Start voice mode in Claude yourself. If that doesn't work either, the problem is Claude, not Jarvis.
2. Right click the J and pick **Open log**. The last lines say what's missing:

   | The log says | Fix this one |
   | --- | --- |
   | can't find the "Use voice mode" button | `start_button` |
   | there's no "Stop" button next to "Turn off microphone" | `stop_button` or `mic_button` |

3. See what the buttons are called now. Open a normal chat in Claude (for the second row, start a call too), press **Win+R** and run:

   ```
   "%LOCALAPPDATA%\Programs\Jarvis\Jarvis.exe" --buttons
   ```

4. Put the new name in the settings file. Press **Win+R** and run:

   ```
   notepad %LOCALAPPDATA%\Jarvis\config.json
   ```

5. Quit Jarvis from its menu and start it again.

If the names are still the same, Claude moved things around and the code needs a fix. Open this folder in Claude Code, paste the end of the log, and point it at `find_stop` and `NEW_CHAT` in `voice.py`.

## Other problems

* **Doesn't hear you, or goes off by accident:** change the sensitivity.
* **"Can't find your mic":** pick it under Microphone, and check that Windows lets desktop apps use the mic.
* **Claude isn't in English:** the buttons have other names, so do steps 3 to 5 above for all four.
* **Hangs up too soon:** change `hang_up_after` in the settings file from step 4. It's in seconds.

## Run it from the code

You need Python 3.11 to 3.13.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Then double click `Start Jarvis.bat`. This version keeps `config.json` and `jarvis.log` in this folder. Some tools for when something's off:

* `.\.venv\Scripts\python.exe tune_wake.py --tune` tests how well it hears you
* `.\.venv\Scripts\python.exe try_voice.py --seconds 5` starts a call and hangs up
* `.\.venv\Scripts\python.exe try_voice.py buttons` lists Claude's buttons

To make your own `JarvisSetup.exe` (if Claude renamed a button, change it in `settings.py` first so everyone gets it):

```powershell
winget install JRSoftware.InnoSetup
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe installer\build.py
```

## Credits

The wake word comes from [openWakeWord](https://github.com/dscripka/openWakeWord). Its model is free to share, but [not for making money](https://creativecommons.org/licenses/by-nc-sa/4.0/). Jarvis isn't made by Anthropic.
