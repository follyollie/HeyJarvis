# Jarvis

Say "Hey Jarvis" and Claude picks up. It opens the Claude desktop app in voice mode, hands free, and then you're just talking to Claude. Say "Hey Jarvis, switch to my Minecraft chat" and it goes there first.

The listening happens on your PC. Audio never gets saved or sent, and only the chat names you ask for end up in the log. On a call it also writes down the last few seconds of what you say, to catch you asking for another chat, and forgets them right after. Jarvis just presses Claude's voice buttons and opens the chat you want. It never types, and never answers Claude's questions for you.

## Get it (Windows 10 or 11)

1. Get the [Claude desktop app](https://claude.ai/download) and sign in. Start voice mode by hand once, so it can ask for your mic.
2. Run `JarvisSetup.exe`. Windows doesn't know the app yet, so click **More info**, then **Run anyway**.
3. Say "Hey Jarvis".

To update, run the newer setup. To remove it, uninstall it in Windows settings.

## Use it

* The first chime means it heard you. The second one means it's your turn to talk.
* While Claude is working or talking, your mic is off. When Claude is done, you hear the chime and your mic is back on.
* If Claude Code finishes a long job or needs an answer and doesn't say so itself, Jarvis tells you.
* Want to jump in sooner? Say "Hey Jarvis" and your mic comes right back on.
* The call ends by itself after 60 seconds of nobody talking, but not while Claude is still working.
* **Ctrl+Alt+J** starts or ends a call by hand.
* When you lock your PC, Jarvis hangs up and stops listening until you unlock it, so nobody else can use it.

Pick a chat with your voice, before or during a call. It works for normal chats and Claude Code projects, and a few words from the title are enough:

* "Hey Jarvis, switch to the Minecraft chat"
* "Hey Jarvis, open the homework project"
* "Hey Jarvis, new chat" or "new project"

On a call you don't even need the "Hey Jarvis" to switch. Say it like you'd tell a person, and say "chat" or the whole title so Jarvis knows it's not for Claude:

* "Okay, actually, can you switch over to the Minecraft chat?"
* "Alright, let's go back to the homework project"

You still need the "Hey Jarvis" for new chats and projects, and for switching while Claude talks on your speakers.

Just "Hey Jarvis" talks to whatever is open in Claude right now.

The round J by the clock is green when it's listening, blue on a call, pale blue when it's Claude's turn, and grey when it's paused or stuck. It might be hiding behind the little arrow. Right click it for pause, sensitivity, microphone, the settings for your mic and for switching chats, start with Windows, the log, and quit.

## If a Claude update breaks it

Jarvis finds Claude's buttons by name, so it breaks if an update renames one. You'd hear the first chime, then an error sound about half a minute later.

1. Start voice mode in Claude yourself. If that doesn't work either, the problem is Claude, not Jarvis.
2. Find what broke. Right click the J and pick **Open log**, the last lines usually say it.

   | What's wrong | Fix this one |
   | --- | --- |
   | can't find the "Use voice mode" or "Talk to Claude" button | `start_button`, or `code_start_button` for Claude Code |
   | there's no "Stop" or "End call" button | `stop_button`, `code_stop_button` or `mic_button` |
   | can't find the "Search" button | `search_button` |
   | It never finds your chats | `chats_tab` or `code_tab`, the tabs in the search box |
   | Switching only works with "Hey Jarvis" | `chat_menu_button`, the little menu next to a chat in the sidebar |
   | Your mic doesn't come back on | `muted_button` |

3. See what the buttons are called now. Open the part that has the problem in Claude, like a call or the search box, press **Win+R** and run:

   ```
   "%LOCALAPPDATA%\Programs\Jarvis\Jarvis.exe" --buttons
   ```

4. Put the new name in the settings file. Press **Win+R** and run:

   ```
   notepad %LOCALAPPDATA%\Jarvis\config.json
   ```

5. Quit Jarvis from its menu and start it again.

If the names are still the same, or your mic just stays on while Claude works, the code needs a fix. Open this folder in Claude Code, paste the end of the log, and point it at `voice.py` for calls and the mic, or `chats.py` for switching chats.

## Other problems

* **Doesn't hear you, or goes off by accident:** change the sensitivity. If it's only while Claude talks, turn your speakers down a bit.
* **"Can't find your mic":** pick it under Microphone, and check that Windows lets desktop apps use the mic.
* **Can't find your chat:** it only looks through your recent ones, the same list you see when you press Search in Claude.
* **Claude isn't in English:** the buttons have other names, so do steps 3 to 5 above for all of them.
* **Hangs up too soon:** change `hang_up_after` in the settings file from step 4. It's in seconds.
* **It switches chats when you didn't ask:** right click the J and untick **Switch chats without "Hey Jarvis"**.
* **You don't want your mic to turn off:** right click the J and untick **Mic off while Claude works**.
* **Claude asks about voice requests while your PC is locked:** Jarvis doesn't need that, so pick **Not now**. If it's on already, turn off **Allow while this computer is locked** in Claude's settings under Capabilities.

## Run it from the code

You need Python 3.11 to 3.13.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Then double click `Start Jarvis.bat`. The first start takes a bit, it downloads the speech models (about 70 MB). This version keeps `config.json` and `jarvis.log` in this folder. Some tools for when something's off:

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

The wake word comes from [openWakeWord](https://github.com/dscripka/openWakeWord). Its model is free to share, but [not for making money](https://creativecommons.org/licenses/by-nc-sa/4.0/). What you say gets written down by [Moonshine](https://github.com/moonshine-ai/moonshine). Jarvis isn't made by Anthropic.
