# Sneaky Heist

A 2D top-down cartoon stealth game made with **Python, Pygame and OpenGL**.

## 1. The game

You play a thief sneaking through three buildings. In each level you must collect
enough loot, then reach the exit without being caught.

- **Guards** patrol each level with flashlights. Their light is blocked by walls and
  furniture, so you can only be seen inside the lit area.
- When a guard sees you, its light turns red and it **chases** you. If you get out of
  sight, it searches where it last saw you, then goes back to its patrol.
- If a guard reaches you while it can see you, you are **caught** and the level restarts.
- You can **hide** behind some furniture. Hiding is cover, not invisibility: a guard
  with a clear view can still spot you.
- **Chico** is your AI sidekick. You can type or speak orders to him ("Chico, go to the
  kitchen and collect the loot"). He uses Google Gemini to understand you, and the game
  plans and carries out the steps safely, hiding from guards and then carrying on.

**Levels**

| Level | Name | Rooms |
|---|---|---|
| 1 | The House | 5 |
| 2 | The Townhouse | 7 |
| 3 | The Apartment | 9 |

Finish level 3 to win.

There is also a **Generated Level**: a new building designed by Gemini each time
(needs a Gemini key, see Setup).

## 2. How to play

**Main menu**

| Button | What it does |
|---|---|
| Start | Play from level 1 |
| Select Level | Choose level 1, 2 or 3 |
| Generated Level | Ask Gemini for a new level, then play it (Esc cancels while it is being made) |
| Settings | Change the game settings (see section 3) |
| Quit | Close the game |

| Key | Action |
|---|---|
| Up / Down or W / S, or the mouse | Choose an option |
| Enter or mouse click | Select |
| Left / Right or A / D | Change a setting |
| Esc | Back from Settings or Select Level; on the main menu, quit |

**In the game**

| Key | Action |
|---|---|
| W A S D or arrow keys | Move the thief |
| Left mouse click | Walk to that spot automatically (a route is drawn) |
| E | Collect loot, hide / leave a hiding spot, or use the exit |
| Enter | Open Chico's chat and type an order or question |
| H | Ask Chico for advice (the game pauses until you press Esc) |
| V | Mute or unmute the microphone |
| + / - or the mouse wheel | Zoom in / out (only with Camera: Follow) |
| M | Show / hide the minimap (only with Camera: Follow) |
| R | Play again after being caught or after finishing a level |
| Enter (level complete) | Go to the next level (after level 1 or 2) |
| G (generated level over) | Make a new generated level |
| Esc | Close the chat; otherwise go back to the main menu |

While the chat is open, every key is typed into it (H, M, R, ... are just letters).
Only **Esc** closes the chat.

Moving with the keyboard or clicking always cancels whatever Chico is doing.

**Talking to Chico**

- Start every spoken order with **"Chico"**, for example:
  - "Chico, go to the living room and collect the loot there"
  - "Chico, collect enough money and then escape"
  - "Chico, hide" / "Chico, stop" / "Chico, advice"
- Short typed commands work instantly without the internet: `exit`, `hide`, `loot`,
  a room name, `heist`, `explore`, `escape`, `stop`, `resume`, `help`.
- Longer sentences are sent to Gemini.
- **Tip:** use headphones when using voice, so game sounds don't reach the microphone.

## 3. Game settings

Open **Settings** from the main menu. Settings are **not saved**: they go back to the
defaults every time the game starts.

| Setting | Choices (default first) | What it changes |
|---|---|---|
| Difficulty | **Normal**, Easy, Hard | How far guards see, how fast they chase and how long they keep chasing after losing sight of you. Applies when a level starts or restarts. |
| Voice | **On**, Off | Off mutes the microphone, so Chico ignores spoken orders. |
| Sound | **On**, Off | The sound effects (spotted, caught, loot, ...). |
| Darkness | **Off**, On | On: the house is dark, lit only by the thief's small light, the guards' flashlights and lamps. Shows "not supported" if the graphics card can't do it. |
| Camera | **Full map**, Follow | Follow: the camera zooms in and follows the thief, shakes when you are spotted or caught, and shows a minimap of the whole house in the top-right corner. |

Difficulty in numbers (compared to Normal):

| | Easy | Normal | Hard |
|---|---|---|---|
| Guard vision range | 85% | 100% | 110% |
| Guard chase speed | 85% | 100% | 112% |
| How long a guard keeps chasing after losing sight of you (2 s on Normal) | 75% | 100% | 150% |

**Advanced settings.** All numbers (speeds, colours, sound volume, zoom limits, minimap
size, ...) are constants in `game/settings.py`. You can change them there, for example
`SOUND_VOLUME`, `CAMERA_DEFAULT_ZOOM` or `MINIMAP_WIDTH`.

**Environment variables** (set in PowerShell before starting the game):

| Variable | Example | Effect |
|---|---|---|
| `SNEAKY_LEVEL` | `$env:SNEAKY_LEVEL = "2"` | Skip the menu and start that level (1-3), for testing |
| `CHICO_VOICE` | `$env:CHICO_VOICE = "off"` | Turn voice off completely (the microphone is never opened) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | see below | Chico's Gemini key and model (normally in `.env`) |
| `LEVEL_GEN_MODEL` | see below | A different Gemini model for the Generated Level (optional) |

Remove a variable again with, for example, `Remove-Item Env:SNEAKY_LEVEL`.

## 4. Setup (Windows, PowerShell)

Requirements: **Python 3.10 or newer** and a graphics card with OpenGL support.

Run these from the project folder (the one containing `main.py`):

```powershell
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

This installs Pygame, PyOpenGL, pytest, numpy and the voice libraries (Vosk,
faster-whisper, sounddevice). The speech models are downloaded separately (see below).

**Run the game**

```powershell
venv\Scripts\python.exe main.py
```

To start directly on a level (for testing): `$env:SNEAKY_LEVEL = "2"`, then run the game.
Remove it again with `Remove-Item Env:SNEAKY_LEVEL`.

If the window does not open or stays black, update your graphics card driver:
the game needs OpenGL.

**Run the tests**

```powershell
venv\Scripts\python.exe -m pytest
```

The tests need no window, microphone or internet.

**Chico's Gemini key (optional)**

Without a key the game still works, but Chico only understands the short commands
and the Generated Level can only replay a level that was saved before.

1. Create a key at https://aistudio.google.com/apikey
2. Create a file named `.env` in the project folder (next to `main.py`).
3. Put your key and the model in `.env`:
   ```
   GEMINI_API_KEY=your-key-here
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```
   Optionally add `LEVEL_GEN_MODEL=...` to use a different model for generated levels.
4. Check it works: `venv\Scripts\python.exe -m game.gemini_client --check`
5. Try a generated level outside the game (prints each attempt's problems, never the key):
   `venv\Scripts\python.exe -m game.world.level_designer --try`

`.env` is ignored by git, so your key is never committed. Never share it or paste it
into code. Good generated levels are saved in `generated_levels/` (also ignored by git);
if Gemini fails, the newest saved one is played instead.

**Voice control (optional)**

Voice needs a microphone and two speech models in the `models/` folder (ignored by git).
If anything is missing, voice turns itself off and the game still works.

1. **Vosk** (detects "Chico"): download `vosk-model-small-en-us-0.15` from
   https://alphacephei.com/vosk/models and unzip it to `models/vosk-model-small-en-us-0.15`.
2. **Whisper** (understands the order): download the `base.en` model once into `models/whisper`:
   ```powershell
   venv\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('base.en', download_root='models/whisper')"
   ```

To turn voice off completely, set `$env:CHICO_VOICE = "off"` or choose Voice: Off in Settings.

## 5. Project files

**Project root**
- `main.py`: Starts the game by creating the `Game` object and running it.

**`game/`**
- `game.py`: The main game loop that handles input, updates the world and draws each frame, and switches between the menu, settings and playing.
- `settings.py`: Holds all the game's constants, such as window size, speeds, colors, timings, guard and difficulty numbers, and voice and sound settings.
- `input.py`: Turns keyboard keys (WASD and arrows) into a movement direction and checks whether any movement key is held.
- `player.py`: Defines the thief, with his position, movement, speed and hiding state.
- `collision.py`: Moves a collision box in small steps and stops it at walls and solid furniture.
- `guard.py`: Defines the guards and their states: patrolling waypoints, chasing, searching, returning to patrol, and looking for the thief.
- `vision.py`: Calculates what a guard can see by ray casting against walls and furniture, and builds the flashlight's visibility shape.
- `pathfinding.py`: Finds the shortest walkable route between two tiles with the A* algorithm, without cutting diagonal corners.
- `autowalk.py`: Turns a mouse click into a map tile, plans a route with A*, and walks the thief along it (click-to-walk).
- `interaction.py`: Handles the E key (collect loot, hide, leave hiding, exit), the feedback messages, and the per-frame world update with guards and catching.
- `mission.py`: Tracks the loot, the hiding spots, the required loot value, and whether the mission is complete.
- `levels.py`: Defines the three levels and builds each level's map, guards and mission from its data.
- `camera.py`: The Follow camera: smooth following, zoom, screen shake, and converting between screen and map positions.
- `difficulty.py`: Applies Easy, Normal or Hard by scaling the guards' vision range, chase speed and lost-sight time.
- `menu.py`: Contains the logic for the start menu and the settings screen (selection, keys and mouse clicks).
- `sound.py`: Generates the sound effects in code with numpy and plays them for game events.
- `chat_ui.py`: Holds Chico's chat box and its message log (typing, opening, closing and advice mode).
- `chico.py`: Controls Chico: it handles quick commands locally, sends other requests to Gemini in a background thread, and carries out the replies.
- `chico_actions.py`: Reads and checks Gemini's JSON replies (chat, advice, move, objective, plan, stop) and rejects invalid ones.
- `chico_context.py`: Builds the game snapshot sent to Gemini (thief, guards, loot, rooms) and the list of places Chico may go.
- `chico_autopilot.py`: Carries out Chico's plans and objectives step by step, avoiding guards by hiding, waiting and resuming.
- `gemini_client.py`: Sends requests to Google's Gemini API using only Python's standard library, and handles errors and timeouts.
- `voice.py`: Connects voice to the game, turning heard commands into Chico requests, handling muting, and showing the voice status.
- `voice_listener.py`: Runs the microphone listening in a background thread and passes wake-ups and commands to the game.
- `voice_engines.py`: Wraps the real microphone, the Vosk wake-word recognizer and the Whisper speech-to-text engine.
- `voice_wake.py`: Decides whether a heard phrase really starts with "Chico", including the sound-alike and "she could" rules.

**`game/render/`**
- `renderer.py`: Draws everything with OpenGL: the map, furniture, thief, guards, flashlight cones, loot, HUD, chat, overlays and menus.
- `route_drawing.py`: Draws the click-to-walk route dots and the destination marker with OpenGL.
- `lighting.py`: Calculates the light shapes for darkness mode (the thief's light, guard glows and lamps).
- `minimap.py`: Calculates where the minimap sits on screen and converts map positions to it.

**`game/world/`**
- `tilemap.py`: Stores the map as data (rooms, doors, walls, furniture, markers) and answers questions such as whether a tile is walkable.
- `house_layout.py`: Defines the level 1 house: its five rooms, doors, furniture, exit and player start.
- `guard_layout.py`: Defines level 1's guards and their patrol routes, and builds the guards safely.
- `loot_layout.py`: Defines level 1's loot items, hiding spots and required loot value.
- `level2_layout.py`: Defines all the data for level 2, "The Townhouse" (7 rooms, guards, loot and hiding spots).
- `level3_layout.py`: Defines all the data for level 3, "The Apartment" (9 rooms, 5 guards, loot and hiding spots).
- `room_layout.py`: Makes a random room layout (rooms and doors) for a generated level.
- `level_designer.py`: Asks Gemini to fill the rooms with furniture, loot and guards, retries on mistakes, and saves good levels.
- `level_repair.py`: Fixes small mistakes in a generated design (for example guard routes through furniture).
- `level_validator.py`: Checks a generated design is playable before it is used.
- `generated_level.py`: Turns a checked design into a playable level, and saves and loads designs.
