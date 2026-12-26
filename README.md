![AR Remote: one remote for the whole room, programmed in Home Assistant](docs/images/hero.webp)

<div align="center">

[![Release](https://img.shields.io/github/v/release/marsh4200/ar_remote?style=flat-square&label=release&color=F2A541)](https://github.com/marsh4200/ar_remote/releases/latest)
[![Build](https://img.shields.io/github/actions/workflow/status/marsh4200/ar_remote/build.yml?branch=main&style=flat-square&label=build)](https://github.com/marsh4200/ar_remote/actions/workflows/build.yml)
[![HACS custom repository](https://img.shields.io/badge/HACS-custom-18B4F0?style=flat-square)](https://hacs.xyz)
[![Home Assistant 2024.11 or newer](https://img.shields.io/badge/Home%20Assistant-2024.11%2B-18B4F0?style=flat-square)](https://www.home-assistant.io)
[![MIT licence](https://img.shields.io/badge/licence-MIT-9AA3AF?style=flat-square)](https://github.com/marsh4200/ar_remote/blob/main/LICENSE)

</div>

AR Remote turns the Astrion HA100 touch remote into a room controller in the style of a Control4 Halo Touch.
Pick a room, pick what you want to watch, and the hard buttons follow: the D-pad drives the streamer, the
volume keys drive the amp, and the coloured keys run whatever you gave them.

It has two parts. An **Android app** replaces the remote's home screen, and a **Home Assistant integration**
is where you build the rooms and activities. You never edit YAML or program the remote by hand.

[Install](#install) · [First room](#set-up-your-first-room) · [Activities](#activities) · [Cinema lighting](#cinema-lighting) · [Room Off](#room-off) · [Keys](#what-the-keys-do) · [Looks](#looks-and-icons) · [Infrared](#infrared) · [Automations](#entities-services-and-automations) · [Troubleshooting](#troubleshooting)

![Four screens of the app: the room page, the Watch picker, the lights and the Room Off sheet](docs/images/screens.webp)

<sub>The pictures on this page are illustrations, drawn from the app's own layout, colours and icons.</sub>

## What you get

- **Activities that start the whole room.** One press switches on the devices, waits for them to wake up, then sets inputs, volume and sound mode.
- **Hard keys that change with the activity.** Ready-made command sets cover Apple TV, Android TV, Roku, Samsung, LG webOS and learned IR remotes.
- **Room Off, your way.** Each device turns off, asks first, stays on for a few minutes, or is never touched.
- **Lights, aircon, blinds and favourites** on the same remote, with sliders you can drag.
- **Its own infrared.** Keys can send IR codes straight from the remote, with no hub in between.
- **Updates over Wi-Fi.** After the first USB install, one button in Home Assistant updates the app.
- **Every key press in Home Assistant**, so any button can also trigger an automation.

## How it works

![The remote sends key presses to Home Assistant, which controls the devices and sends rooms and live state back. Infrared goes straight from the remote to the device.](docs/images/how-it-works.webp)

The app draws the screens and reports key presses. The integration holds all the logic, so changing what a
button does never means touching the remote. The messages between them are described in the protocol document:

[Read the device protocol](docs/PROTOCOL.md)

## Install

**You need:** an Astrion HA100, Home Assistant 2024.11 or newer with [HACS](https://hacs.xyz), and a computer with a USB cable for the first install.

### 1. Add the integration

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=marsh4200&repository=ar_remote&category=integration)

Download **AR Remote** and restart Home Assistant. If the button doesn't work, open HACS → ⋮ → **Custom
repositories** and add `marsh4200/ar_remote` as an *Integration*.

### 2. Put the app on the remote, once, over USB

> [!IMPORTANT]
> The script makes AR Remote the home screen and switches off RosCard, other launchers and any apps you
> installed yourself. It also turns off the lock screen. `tools/restore-apps` switches the apps back on.

1. Download this repository as a ZIP and unpack it. The script needs the whole `tools` folder.
2. On the remote, turn on **USB debugging** and plug it into the computer.
3. Run the script for your system, and accept **Allow USB debugging** on the remote.

| System | Run |
| --- | --- |
| Windows | `tools\install-usb.bat` |
| macOS, Linux | `bash tools/install-usb.sh` |

The script downloads `adb` if you don't have it, installs the latest app and prints the remote's IP address.

### 3. Connect the two

[![Add the AR Remote integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ar_remote)

Enter the IP address from step 2. The remote links within a few seconds. Give it a fixed address in your
router if you can.

## Set up your first room

Open **Settings → Devices & services → AR Remote → Configure**. This is the Composer.

1. **Add a room.** Choose its lights, scenes, aircon, blinds and favourites, and what Room Off does.
2. **Add an activity.** Choose Watch or Listen, then the source, the volume device and anything else that must come on.
3. **Save and program the remote.** The room appears on the remote.

Set up one activity properly, then use **Copy an activity** for the rest. Usually only the name, logo and app change.

<details>
<summary><b>Everything in the Composer</b></summary>

<br>

| Page | What you set |
| --- | --- |
| **Room** | Lights and switches, scenes, climate, blinds, favourites, a temperature sensor, and the four Room Off boxes |
| **Light names** | The name each light has on the remote |
| **Cinema lighting** | One script with many colour scenes, such as Ocean or Sunset |
| **Activity 1: devices** | Watch or Listen, logo or icon, source, volume device, navigation remote and command set, IR device, extra devices to turn on |
| **Activity 2: sources** | The input for each device, start volume, sound mode, waiting times, and how to turn each device off |
| **Activity 3: when it starts** | Up to 8 steps: devices → on, off, dim, toggle or press → wait |
| **Activity 4: when it's switched off** | The same kind of steps, for Room Off, for changing activity, or for both |
| **Activity 5: buttons** | Three on-screen buttons and the red, green, blue and yellow keys |
| **IR devices** | Codes the remote sends itself |
| **Home screen icons** | Look, background photo, round or icons only, your own images |
| **Remote settings** | Logo, logo clock, charging screen, wake on pick-up, the ⏪ ⏵ ⏹ ⏩ keys, installer PIN |

Good to know:

- Inputs come from the list each device reports. You can also type one that isn't listed.
- An extra device can be an IR "on" button. Give it a **turn off with** command, because Home Assistant can't switch off something a button switched on.
- **Check sensor first** skips such a button while a sensor says the device is already on, or already off.
- If the source doesn't report titles, use **Show what's playing from** to take the title and picture from another player, such as the TV's Google Cast entity.
- You can stop an activity from powering on its source or its amp.

</details>

## Activities

![At 0 seconds devices switch on, at 7 seconds inputs and volume are set, at 12 seconds the sound mode is set](docs/images/activity-start.webp)

These are the default times, and you can change them for each activity. If every device was already on, the first wait is
skipped. The sound mode step only runs if you pick one.

- **Pressing a running activity never restarts it.** It just opens the activity's screen.
- **Changing source only changes the source.** From one Watch activity to another, the lights and scene stay as they are. Set the activity to **Run everything again** if you want the full start.
- **From Watch to Listen** runs the full start.
- **If someone turned the TV off another way,** pressing the activity starts it properly.
- **Room Off or a new activity** cancels anything still waiting to run.

## Cinema lighting

One script that sets the mood, and a page of round colour buttons to run it with.

1. On your dashboard, copy the YAML of the card whose buttons run the script.
2. Open **Configure → Cinema lighting** and paste it into **Scenes**. The next page shows the scenes it found.
3. Change the colours to match your lights, then choose **Save and program the remote**.

You can also type the scenes, one per line. Only the name and value are needed:

```text
Ocean | ocean | waves | #12B8C8 #1E5BFF
Movie night | movie | film | #F2A541
```

The room gets a **Cinema** tile, and Watch screens get a shortcut to it. The scene that was started last has the ring, whether it
was started on the remote, on a dashboard or by an automation. Room Off clears it, and stops the script if it is still running.

## Room Off

Every device in a room goes into one of four groups:

| Group | What happens |
| --- | --- |
| 🔴 **Turns off** | Goes off straight away. Everything your activities switch on is here unless you move it. |
| 🟠 **Your choice** | The remote shows a toggle first. You choose which way it starts. |
| 🔵 **Stays on for a bit** | Goes off after its own number of minutes, such as a passage light. |
| 🟢 **Never touched** | Left alone, even if an activity switched it on. |

The remote's **power key** never asks. It uses the saved choices straight away.

Timers survive a Home Assistant restart. Starting an activity that uses a device cancels that device's timer.

If something stayed on, look at the room's activity entity. Its `last_room_off` attribute lists what was
switched off, what was kept on, and what Home Assistant can't power off.

## What the keys do

| Key | On an activity screen | On other screens |
| --- | --- | --- |
| D-pad, OK | Drives the source | Moves around the screen |
| Back | Back or menu on the source | Previous screen |
| Home, short press | The source's own home screen, if it has a navigation remote | The main page |
| Home, long press | The main page | Settings panel |
| Volume, mute | The room's amp | The room's amp, while an activity runs |
| Red, green, blue, yellow | The activity's colour actions | The same, while an activity runs |
| ⏪ ⏵ ⏹ ⏩ | Lights, blinds, music, comfort | The same |
| Power | Room Off | Room Off |

The main page is the list of rooms, or the room itself if there is only one.

The ⏪ ⏵ ⏹ ⏩ keys open screens because the Astrion prints those icons on them. Under **Remote settings**, each one can
be a play control or run an action instead. On the Lights screen, left and right dim the selected light in 10% steps.

<details>
<summary><b>Command sets</b></summary>

<br>

The command set decides which names are sent to your navigation remote with `remote.send_command`.

| Command set | For |
| --- | --- |
| `apple_tv` | Apple TV |
| `android_tv` | Android TV Remote |
| `roku` | Roku |
| `samsung_tv` | Samsung TV |
| `lg_webos` | LG webOS TV |
| `ir_generic` | Broadlink and other learned remotes, with codes named `up`, `down`, `ok`, `back` and so on |

If a set has no command for a play key, the key controls the source media player instead.

</details>

## Looks and icons

![The Classic look next to three versions of the Residence look](docs/images/looks.webp)

**Classic** is flat and dark with amber accents. **Residence** puts a photo behind glass cards, and comes with
32 backgrounds. Both work with round icons or with icons only.

![The 56 realistic icons built into the app](docs/images/icons.webp)

There are 56 realistic icons, 84 line icons and 18 solid scene icons built in. You can also upload your own home icons and activity logos.
The app cuts away a plain background and trims the image for you.

## Infrared

The remote has its own IR blaster. Under **Configure → IR devices**, add a device and paste its codes, one per line:

```text
power: samsung:0x07:0x02
volume_up: samsung:0x07:0x07
volume_down: samsung:0x07:0x0B
```

Then pick that device on an activity. Its D-pad, volume and play keys go out as infrared straight away, without
waiting for Wi-Fi. Keys that have no code still go through Home Assistant.

| Format | Looks like |
| --- | --- |
| Pronto hex | `0000 006D 0022 0002 …` |
| Broadlink learned code | `JgBQAAABJ5MU…` |
| NEC | `nec:<address>:<command>` |
| Samsung | `samsung:<address>:<command>` |
| Raw timings | `raw:<hz>:<µs,µs,…>` |

Home Assistant can use the blaster too. The remote has to point at the device:

```yaml
action: remote.send_command
target:
  entity_id: remote.ar_remote_ir_blaster
data:
  device: Samsung TV
  command: power
```

## Entities, services and automations

| Entity | What it is |
| --- | --- |
| `select.<remote>_<room>_activity` | The room's activity, or `Off`. Change it to start or stop the room. |
| `event.<remote>_buttons` | Every key press, as `<key>_short` or `<key>_long` |
| `remote.<remote>_ir_blaster` | Sends IR codes from the remote |
| `sensor.<remote>_battery` | Battery level, with a `charging` attribute |
| `binary_sensor.<remote>_online` | Whether the remote answers |
| `button.<remote>_program_remote` | Sends the rooms and activities again |
| `button.<remote>_install_update_app` | Updates the app |
| `sensor.<remote>_app_version`, `sensor.<remote>_pick_up_sensor` | Diagnostics |

| Service | What it does |
| --- | --- |
| `ar_remote.start_activity` | Starts an activity, from its `room` and `activity` ids |
| `ar_remote.room_off` | Turns a `room` off |
| `ar_remote.program` | Sends the rooms and activities to the remote |
| `ar_remote.install_app` | Installs the latest app, or the build at `apk_url` |

Every key also fires an `ar_remote_button` event, even if nothing is assigned to it. This gives the voice key a job:

```yaml
triggers:
  - trigger: event
    event_type: ar_remote_button
    event_data:
      key: VOICE
      press: short
actions:
  - action: script.good_night
```

## On the remote

**Settings panel.** Swipe down from the top, or hold Home on any screen that isn't an activity. It has brightness, screen-off time, Wi-Fi,
night dim, touch sounds, and switches for the logo clock and the charging screen.

**Installer settings.** Android settings, restart, update check and reset for a new site. Set a PIN under **Remote
settings** to lock them. Only a hash of the PIN is stored.

**Logo clock.** On the charger, your logo becomes a clock face with moving hands. It drifts slightly to protect the screen.

**Wake on pick-up.** Lifting the remote turns the screen on. *Auto* works on any remote but uses some battery.
*Battery saver* needs a low-power motion sensor, which many remotes don't have.

**A new house.** The first-start screen has a **Connect to Wi-Fi** button, so you can join the client's network from the
remote. **Reset for a new site** clears the rooms, logos and link, and keeps the Wi-Fi.

## Updating

Update the integration in HACS, then press **Install / update app** on the remote's device page. The app downloads the
release and installs it without a tap.

If the remote still shows Android's **Install** prompt, run `tools/install-usb` once more. It makes AR Remote the
*device owner*, the only kind of app this Android version lets install silently. Android refuses that while an account
is signed in on the remote, so remove the account first.

The version history is in the changelog:

[See what changed](CHANGELOG.md)

## Troubleshooting

| Problem | What to do |
| --- | --- |
| RosCard, a lock screen or a clock comes back | Run `tools/fix-remote` over USB. It also writes `tools/fix-report.txt`. |
| The Wi-Fi list is empty, or the screen-off time won't change | Run `tools/fix-remote` once. It grants the permissions. |
| A coloured or custom button does nothing | Check `last_button` on the room's activity entity. It says what was pressed and what happened. |
| Something stays on after Room Off | Check `last_room_off` on the same entity. |
| An amp or projector misses its input | Raise the waiting time on the activity's sources page. |
| Picking the remote up doesn't wake it | Check the pick-up sensor entity. It shows which sensor is in use. |
| You want to uninstall the app | Run `tools/restore-apps` first. It gives up device ownership and switches the old apps back on. |

Still stuck? [Open an issue](https://github.com/marsh4200/ar_remote/issues) with the app version and, if you ran it, the fix report.

## Security

- **Keep the remote on a network you trust.** Its web server on port 8080 has no login, so anyone on the same network can send it commands.
- **Use your own signing key for client sites.** The key in this repository is public, so that every build can update the last one. Anyone can sign an app with it.

## Development

```text
android/                      The app (Kotlin, Android 8 and newer)
custom_components/ar_remote/  The integration
docs/PROTOCOL.md              HTTP API, webhook messages and keycodes
tests/                        Integration tests
tools/                        USB scripts and icon tools
```

Run the tests on Python 3.13:

```bash
pip install -r requirements_test.txt
python -m pytest
```

Build the app with JDK 17, the Android SDK and Gradle 8.7:

```bash
cd android
gradle assembleRelease
```

GitHub Actions builds the APK on every push to `main` and `dev`. Pushing a `v*` tag attaches `ar-remote.apk` to the release, which is
the file **Install / update app** downloads.

<details>
<summary><b>Sign with your own key</b></summary>

<br>

Add these repository secrets: `AR_KEYSTORE_B64`, `AR_KEYSTORE_PASSWORD`, `AR_KEY_ALIAS` and `AR_KEY_PASSWORD`.

Android won't update an app across keys. On a remote that has the old build, run `tools/restore-apps`, uninstall
the app, then install the new one over USB.

Your remotes also have to download your build. Change `APK_URL` in `custom_components/ar_remote/const.py`, or pass
`apk_url` to `ar_remote.install_app`.

</details>

<details>
<summary><b>Add an icon</b></summary>

<br>

1. Realistic icons are SVG in `tools/realistic/icons.svg.html`. Render them with `node tools/realistic/render.js`.
2. Line icons and solid scene icons are in `tools/make_icon_library.py`.
3. Run `python3 tools/make_icon_library.py` after changing either one.

</details>

## Licence

MIT, by [A&R Smart Home Automation](https://github.com/marsh4200). AR Remote is an independent project. Product
names belong to their owners. The solid scene icons are from [Material Design Icons](https://pictogrammers.com), Apache License 2.0.
