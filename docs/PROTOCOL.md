# AR Remote — device protocol

The contract between the `ar_remote` Home Assistant integration (the "Composer"
and the brains) and the AR Remote app on the Astrion (the "Halo"). The app is a
thin renderer: it draws what the integration compiled, routes buttons, and
reports presses. All device logic — which entity gets the D-pad, what a colour
key does, what "Room Off" turns off — lives in the integration.

```
 HA (ar_remote)                                  Remote (AR Remote app)
 ─────────────                                  ─────────────────────
 POST http://<remote>:8080/link     ─────────▶   stores webhook URL
 POST http://<remote>:8080/project  ─────────▶   renders rooms/activities
 POST http://<remote>:8080/state    ─────────▶   live status on screen
 GET  http://<remote>:8080/info     ─────────▶   version, battery, linked?

 /api/webhook/<id>                  ◀─────────   hello, key, activity, light …
   (response carries project/state when the app is out of date)
```

## 1. Remote HTTP server (port 8080)

| Method | Path        | Body / reply |
| ------ | ----------- | ------------ |
| GET    | `/info`     | `{"app":"ar_remote","version":"1.0.0","versionCode":1,"project_version":"…","webhook_url":"…","battery":87,"charging":false,"screen":"home","room":"living","self_update":true,"can_install":true}` |
| POST   | `/link`     | `{"webhook_url":"http://ha:8123/api/webhook/<id>"}` |
| POST   | `/project`  | a project (section 3); replaces the stored one and re-renders |
| POST   | `/state`    | a state message (section 4) |
| POST   | `/update`   | `{"url":"https://…/ar-remote.apk"}` — the app downloads it and opens Android's install dialog |
| POST   | `/ir`       | `{"code":"<Pronto hex \| Broadlink base64 \| nec:a:c \| samsung:a:c \| raw:hz:µs,…>","repeat":1}` — sent from the remote's own IR blaster; `{"ok":false,"error":"this remote has no IR blaster"}` if it has none. `/info` reports `"ir":true` and `"ir_frequencies"`. |
| POST   | `/navigate` | `{"screen":"home"\|"activity"\|"lights"\|"cinema"\|"comfort"\|"shades"\|"favourites"\|"rooms","room":"living"}` |

Every reply is `{"ok":true}` or `{"ok":false,"error":"…"}`.

## 2. Webhook messages (remote → HA)

`POST` JSON to the linked webhook. Every message carries `"remote"` (the
device's Android ID). The reply is JSON.

| `type`        | Fields | HA does |
| ------------- | ------ | ------- |
| `hello`       | `version`, `project_version` | replies `{"project":{…}\|null,"state":{full state}}` — project only when the app's version differs |
| `key`         | `key`, `code`, `press` (`short`\|`long`\|`repeat`), `route` (`device`\|`ui`), `room`, `activity`, `screen`, `ir` (`local` when the remote already sent the key's IR code itself) | fires `ar_remote_button` + event entity; if `route` is `device`, runs the mapped command |
| `activity`    | `room`, `activity` | starts the activity (powers on source, amp and extra devices, inputs, power-on script, turns off what the previous activity used) |
| `room_off`    | `room` | everything in the room off (sources, amps, activity devices, lights, off list); keep-running devices switch off after their own timer; then the room off action |
| `slot`        | `room`, `activity`, `slot` (`custom1..3`, `red`, `green`, `blue`, `yellow`) | runs that slot's action |
| `run`         | `entity` | scene/script/button/automation |
| `cinema`      | `room`, `scene` | runs the room's cinema lighting script with that scene |
| `light`       | `entity`, `action` (`toggle`\|`set`), `brightness` 0–100 | light service |
| `cover`       | `entity`, `action` (`open`\|`close`\|`stop`) | cover service |
| `climate`     | `entity`, `action` (`temp_up`\|`temp_down`\|`mode`\|`fan`\|`swing`\|`swing_h`\|`preset`\|`power`), `value` | climate service; `power` toggles the unit |
| `media`       | `entity`, `action` (`play_pause`\|`next`\|`previous`\|`volume_up`\|`volume_down`\|`mute`) | media service |
| `battery`     | `level`, `charging` | battery sensor |
| `screen`      | `screen`, `room` | attribute only |
| `update`      | `status` | logged (self-update progress) |

## 3. Project (HA → remote)

```json
{
  "version": "3f2a9c…",
  "default_room": "living",
  "rooms": [{
    "id": "living",
    "name": "Living Room",
    "temperature": "sensor.lounge_temp",
    "activities": [{
      "id": "apple_tv", "name": "Apple TV", "kind": "watch",
      "source": "media_player.lounge_apple_tv", "volume": "media_player.denon",
      "custom": ["Menu", "Home", "Movie Mode"],
      "colors": {"red": "Lights 50%", "green": "", "blue": "Subtitles", "yellow": ""},
      "has_dpad": true
    }],
    "lights":     [{"entity": "light.downlights", "name": "Downlights", "dimmable": true}],
    "scenes":     [{"entity": "scene.evening", "name": "Evening"}],
    "cinema":     {"name": "Cinema", "scenes": [{"id": "ocean", "name": "Ocean", "icon": "icon:waves", "colors": ["#12B8C8", "#1E5BFF"]}]},
    "climate":    {"entity": "climate.lounge_ac", "name": "Lounge AC"},
    "covers":     [{"entity": "cover.lounge", "name": "Lounge blinds"}],
    "favourites": [{"entity": "script.movie_night", "name": "Movie Night"}]
  }]
}
```

`cinema` is `null` in a room without cinema lighting. `colors` holds one or two.

Labels only — the actions behind custom and colour slots stay in HA.

The project also carries the remote's own settings:

```json
"device": {
  "logo": "/local/logo.png?v=1730000000",
  "splash_seconds": 2,
  "charging_screen": true,
  "pickup": "auto",
  "pickup_sensitivity": "normal",
  "keys": {"REWIND": "lights", "PLAY": "shades", "STOP": "music", "FASTFORWARD": "comfort"}
}
```

`keys` sets the ⏪ ⏵ ⏹ ⏩ keys: `lights` / `shades` / `comfort` open that screen, `music` opens the
running Listen activity (or starts / picks one), `transport` is play controls on the source, `action`
sends the key with `route: device` and HA runs the action set for it (actions stay in HA).

`device` also carries the look: `"look": "classic" | "residence"`, `"background": "lounge"` (a photo
bundled in the app as `bg_<name>`, or `"none"`; Residence only), `"home_style": "round" | "icons"` and
`"icon_set": "realistic" | "line"`. An app that doesn't know `look` stays Classic.

`logo` is resolved against the webhook URL's host and cached on the remote.
`pickup` is `off`, `auto` (low-power sensors only) or `always` (keeps the CPU awake while
the screen is off). `/info` reports `wake_sensor`, `pickup` and `logo`.

## 4. State (HA → remote)

```json
{
  "full": true,
  "rooms": {"living": {"activity": "apple_tv", "scene": "ocean"}},
  "entities": {
    "light.downlights": {"s": "on", "b": 60},
    "media_player.denon": {"s": "on", "v": 38, "m": false},
    "media_player.lounge_apple_tv": {"s": "playing", "t": "Title", "a": "Artist"},
    "climate.lounge_ac": {"s": "cool", "c": 24.0, "t": 22.0, "modes": ["off", "cool", "heat"],
                          "fan": "auto", "fans": ["auto", "low", "high"], "swing": "off", "swings": ["off", "vertical"]},
    "cover.lounge": {"s": "open", "p": 100},
    "sensor.lounge_temp": {"s": "23.4"}
  }
}
```

`scene` is the cinema lighting scene started last, or `null`. It is only sent for rooms that have cinema lighting.

`full: false` merges into what the app already holds.

## 5. Hardware keys (Astrion HA100)

| Key | Code | In an activity (`route: device`) |
| --- | --- | --- |
| `UP` `DOWN` `LEFT` `RIGHT` `CENTER` | 19 20 21 22 23 | D-pad command set on the activity's remote entity |
| `BACK` | 4 | back / menu command |
| `MAIN` | 82 | menu command |
| `HOME` | 131 | on an activity screen with a navigation remote: short = `HOME` command (device home), long = app room page; elsewhere app home screen |
| `POWER` | 132 | app: Room Off |
| `VOICE` | 133 | event only |
| `REWIND` `PLAY` `STOP` `FASTFORWARD` | 134 135 136 137 | per `device.keys`: screen shortcut (default), transport on the source, or an HA action |
| `RED_BUTTON` `GREEN_BUTTON` `BLUE_BUTTON` `YELLOW_BUTTON` | 138–141 | colour slot actions |
| `VOLUME_UP` `VOLUME_DOWN` | 24 25 | the room's amp — on every screen while an activity runs |
| `MUTE` | 164 (91 on some units) | the room's amp |
| `PAGE_UP` `PAGE_DOWN` | 92 93 | channel up/down where the command set has one |

Every press is reported, bound or not, so any key can be automated from HA.


## IR (the remote's own blaster)

Each activity in the project may carry `"ir": {"UP": "<code>", "VOLUME_UP": "<code>", …}`,
compiled from the IR device picked on the activity (Composer → IR devices). When a
key with a code is pressed while that activity runs, the app transmits it with
Android's ConsumerIrManager at once and reports the key with `"ir": "local"`, so
the integration fires the button event but sends nothing itself.
