# Changelog

What changed in each version, newest first. Versions after 2.9.4 are on the
[releases page](https://github.com/marsh4200/ar_remote/releases).

## 2.9.4

- **New Watch screen.** Picture area (artwork with the title when the source reports it, else the activity's icon
  or logo), a Playing / Paused / On badge, big round transport keys, one volume pill (minus, level, plus, mute),
  shortcuts to Lights, Comfort and Switch source that come back to Watch, labelled colour keys and a one-line
  note of which device the hard keys drive. The D-pad, OK, Back, transport and volume keys work as before.
- **Watch on the room home while already watching** goes straight to the running activity's screen — nothing is
  sent, so nothing re-runs. Another source from *Switch* only changes sources.

## 2.9.3

- **Room Off only when something is on.** The room home hides the Room Off button when no activity runs, no light
  is on, the aircon is off and no TV / amp of the room is on. The power key still turns the room off.

## 2.9.2

- **Realistic icons (C4-style).** 56 full-colour icons built into the remote: TV, projector, projector screen,
  Blu-ray, media box, satellite dish, black floor speaker, ceiling speaker, soundbar, subwoofer, amplifier,
  turntable, glowing bulb, downlight, pendant, floor lamp, wall aircon, thermostat, fireplace, wooden blinds,
  curtains, garage, gate, door, lock, doorbell, rooms (lounge, bedroom, kitchen, pool, garden, bar, gym) and a red
  Room Off button. *Home screen icons → Standard icons: Realistic* (the default) uses them for every home icon you
  don't pick yourself; *Line* keeps the white outline icons.
- **Icon library.** Any home icon, and any activity without a logo (*Icon (built-in library)*), can be set from the
  library: the realistic icons plus 84 line icons. Realistic icons keep their colours; line icons take the accent
  colour when active. Your own image or logo always wins.
- Adding icons: realistic ones are SVG in `tools/realistic/icons.svg.html` → `node tools/realistic/render.js`;
  line ones in `tools/make_icon_library.py`; then run `python3 tools/make_icon_library.py`.

## 2.9.1

- **Icons only, really.** Uploaded home icons and activity logos have their plain background cut away (a white
  square, a black square, an app-icon tile with rounded corners, holes inside the icon too) and are trimmed to the
  icon. A plain black or grey icon is drawn white so it shows on the dark screen; coloured logos keep their colours.
  The Watch / Listen picker shows the logos this way too (bigger, nothing behind them, in *Icons only*).

## 2.9.0

- **No more re-triggering.** Pressing an activity that's already playing (Watch → Lights → back → Netflix) just
  opens its screen; nothing runs again. Switching between two Watch (or two Listen) activities only changes
  sources: missing devices power on, inputs switch, devices only the old one used go off. The lights, scene,
  start and off steps are left alone. Per activity, *Coming from another activity of the same type* can be set to
  *Run everything again*. Watch → Listen still runs the full start. If the TV was switched off with another
  remote, pressing the activity again starts it properly.
- **Activity overview.** *Open an activity* shows it on one page: ① what turns on, ② which sources / volume /
  sound mode, ③ the scene, what happens when it's switched off — and edits each part from there.
- **Room Off in four boxes** on the room page, with a summary at the top: 🔴 *Turns off* · 🟠 *Your choice*
  (lights / aircon / any device: always off, ask with off by default, ask with left on by default, never) ·
  🔵 *Stays on for a bit* · 🟢 *Never touched* (even when an activity switched it on).
- **Room Off sheet on the remote.** Tapping Room Off on the screen shows what turns off, a toggle for each
  *Your choice* item and what stays on (switch off with *Ask first on the remote*). The power key never asks.
- **C4-style home.** The room's icons in lit round bubbles, or **icons only** (*Home screen icons*). Every home
  icon (Watch, Listen, Lights, Comfort, Shades, Favourites, Room Off) can be replaced with your own image. The
  Watch / Listen picker shows the logos round too, with *Playing* under the one that runs.

## 2.7.0

- **Activity sequences**, like a script, on one page each: **step 3 "When it starts"** and **step 4 "When it's
  switched off"**. Up to 8 steps per page; each step is *devices → do (on / off / dim to % / toggle / press or run)
  → then wait*. Start steps run from the first second alongside the devices; off steps run at Room Off / the power
  key or when switching activity, and look after their own devices. Room Off or a new activity stops a sequence
  that's still running. The old "turn off when it starts" / "on for a few seconds" lists and the timers page are
  folded into the steps (existing settings are copied in automatically). The HA script editor is still there,
  under *Advanced* on step 4.

## 2.6.0

- Every Also-turn-on device can have a **turn off with** command (activity step 2): an IR "projector off"
  button, a script or a plug. Room Off and timers use it instead of the on-button.
- **Reset for a new site** (remote → Installer settings, tap twice): forgets the Home Assistant link, rooms,
  logos and settings-panel choices and restarts on the setup screen. Wi-Fi and permissions stay.
- **Keep the clock on for** (Remote settings): 15 s, 30 s, 1 min, 5 min or always — after that the screen goes
  dark normally, even on the charger.
- **Show what's playing from** (activity step 1): take the title and picture from another entity, e.g. the TV's
  Google Cast entity, when the source (Android TV Remote) doesn't report them.
- A colour / custom button press shows what happened on the remote's screen ("Yellow ✓" or the reason it didn't run).
- Home on a Watch / Listen screen: short press = the device's home screen (Android TV, Apple TV, Roku …),
  long press = back to the room page.
- Settings panel: **Touch sounds** now switches Android's own tap / key sounds (it only added an extra
  click before). **Vibrate** only shows on remotes that have a vibration motor. **Night dim** shows its
  hours (22:00–06:00).
- Colour / custom buttons can toggle a light or switch directly; the room's activity entity shows
  **last_button** (what was pressed and what happened). Composer pages are numbered and explain themselves.
- **Also turn on** takes buttons, scripts and scenes too (an IR "projector on" button is pressed).
  A button on a Room Off list is pressed (a "projector off" button, now or after its minutes).
- Inputs page: shows the input the device is on now and inputs typed before; type any input that
  isn't listed (e.g. `Game`); empty = leave the device as it is; new **set the volume to %** (empty = don't change).
- ⏪ ⏵ ⏹ ⏩ keys: open Lights / Shades / Music / Comfort by default (the icons on the Astrion), or play
  controls, or run any action — per key under **Remote settings**.
- Inputs switch after a 7 s wake-up wait (adjustable; skipped when everything was already on), and a
  device already on the right input is left alone.
- Room Off powers a receiver off through whichever of its entities can (e.g. the Denon AVR entity when
  the activity uses the HEOS one). The room's activity entity shows **last_room_off**: what was switched
  off, pressed, kept running, and anything Home Assistant can't power off.
- Per-device timers in activities: *turn off when the activity starts* (now or after N s) and
  *turn on for a few seconds, then off*.
- Room Off turns the whole room off (lights included, climate optional, extra off list), with an
  optional *keep running for N minutes* timer per device. Timers survive restarts.
- Stability: one change at a time per room (a fast double-press can't interleave), a failed setup no
  longer blocks the webhook until a restart, odd state values and damaged settings can't break
  setup or state pushes, and the app no longer crashes when a request to it is cut off or a
  damaged project arrives.
