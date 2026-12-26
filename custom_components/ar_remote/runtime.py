"""The controller side: owns room activities, routes keys, keeps the remote in sync."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from ipaddress import ip_address
import logging
import time
from typing import Any

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from yarl import URL

from .api import RemoteClient, RemoteError
from .cinema import called_scene, cinema_of
from .const import (
    COLOR_KEYS,
    COMMAND_SETS,
    CONF_HOST,
    CONF_PORT,
    CONF_PROJECT,
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_BUTTON,
    MEDIA_KEYS,
    PRESS_DOMAINS,
    SIGNAL_UPDATE,
    TRANSPORT_SERVICES,
    end_runs,
)
from .project import compact_state, compile_project, room_off_plan, tracked_entities

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL = timedelta(seconds=60)
DEFAULT_INPUT_DELAY = 7.0  # s between powering on and switching inputs
DEFAULT_SOUND_MODE_DELAY = 5.0  # s between the input change and the sound mode
MP_TURN_ON = 128  # MediaPlayerEntityFeature.TURN_ON
MP_TURN_OFF = 256  # MediaPlayerEntityFeature.TURN_OFF
MP_PAUSE = 1  # MediaPlayerEntityFeature.PAUSE
ASLEEP = {"off", "standby", "unavailable", "unknown"}
PUSH_DELAY = 0.25

# Domains an activity's start sequence may have switched on, and that Room Off
# switches off again. Scenes, scripts and helpers are left alone.
OFF_DOMAINS = {
    "light", "switch", "media_player", "fan", "input_boolean", "climate",
    "remote", "siren", "humidifier",
}


def timed_list(items: Any) -> list[dict]:
    """A stored per-device timer list: [{"entity": "light.x", ...}], junk dropped."""
    if not isinstance(items, list):
        return []
    return [
        d for d in items
        if isinstance(d, dict) and isinstance(d.get("entity"), str) and "." in d["entity"]
    ]


def seconds(value: Any, default: float = 0.0) -> float:
    """A stored number of seconds, never negative, never a crash."""
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def entity_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [e for e in value if isinstance(e, str) and "." in e]


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


# Remote's climate action → (service, field, the attribute listing what the unit accepts).
_CLIMATE_SETTINGS = {
    "fan": ("set_fan_mode", "fan_mode", "fan_modes"),
    "swing": ("set_swing_mode", "swing_mode", "swing_modes"),
    "swing_h": ("set_swing_horizontal_mode", "swing_horizontal_mode", "swing_horizontal_modes"),
    "preset": ("set_preset_mode", "preset_mode", "preset_modes"),
}


class ArRemoteRuntime:
    """One AR Remote device."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.client = RemoteClient(
            async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT]
        )
        self.config: dict = entry.options.get(CONF_PROJECT) or {"rooms": []}
        self.project: dict = {}
        self.current: dict[str, str | None] = {}
        # Per room: the cinema lighting scene that was started last (until Room Off).
        self.scene_now: dict[str, str | None] = {}
        self.info: dict[str, Any] = {}
        self.online = False
        self.battery: int | None = None
        self.charging: bool | None = None
        self.screen: str | None = None
        self.button_listeners: list = []
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._pending: dict[str, Any] = {}
        self._push_handle = None
        self._unsubs: list = []
        self._scripts: dict[tuple[str, str, str], Script | None] = {}
        self.base_url: str | None = None
        # Pending "switch this off later" timers, keyed "<room>|<entity>".
        # Persisted with their wall-clock deadline so a restart doesn't leave
        # something running forever.
        self._timers: dict[str, dict] = {}
        self._timer_unsubs: dict[str, Any] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        # Per room: the "wait, then switch inputs" step of a starting activity.
        self._input_tasks: dict[str, asyncio.Task] = {}
        # Per room: running start / off step sequences.
        self._seq_tasks: dict[str, set[asyncio.Task]] = {}
        # Per room: what the last Room Off did (shown on the room's activity entity).
        self.last_room_off: dict[str, dict] = {}
        # Per room: the last custom / colour button press and what came of it.
        self.last_button: dict[str, dict] = {}
        # When we last checked whether the remote moved to another address.
        self._moved_check = 0.0
        # Climate → the mode it was in before the remote switched it off.
        self._climate_mode: dict[str, str] = {}

    # ------------------------------------------------------------------ setup

    @property
    def webhook_id(self) -> str:
        return self.entry.data[CONF_WEBHOOK_ID]

    @property
    def signal(self) -> str:
        return SIGNAL_UPDATE.format(self.entry.entry_id)

    def webhook_url(self) -> str | None:
        try:
            base = get_url(self.hass, allow_external=False, allow_cloud=False, prefer_external=False)
        except NoURLAvailableError:
            return None
        # Home Assistant that started before the network was up (after a power
        # cut it often boots faster than the router) reports an address nothing
        # can reach. Never hand that to the remote: it would replace a link
        # that works with one that can't.
        try:
            ip = ip_address(URL(base).host or "")
        except ValueError:
            ip = None  # a host name
        if ip is not None and (ip.is_unspecified or ip.is_loopback or ip.is_link_local):
            _LOGGER.debug("AR Remote: not linking to unusable address %s", base)
            return None
        self.base_url = base
        return f"{base}{webhook.async_generate_path(self.webhook_id)}"

    async def async_setup(self) -> None:
        try:
            stored = await self._store.async_load() or {}
        except Exception as err:  # noqa: BLE001 - a damaged file must not stop the remote
            _LOGGER.warning("AR Remote: stored state unreadable, starting fresh: %s", err)
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        current = stored.get("current")
        self.current = current if isinstance(current, dict) else {}
        scenes = stored.get("scenes")
        self.scene_now = scenes if isinstance(scenes, dict) else {}
        timers = stored.get("timers")
        if isinstance(timers, dict):
            self._timers = {
                key: t for key, t in timers.items()
                if isinstance(t, dict) and isinstance(t.get("entity"), str)
                and isinstance(t.get("at"), (int, float))
            }
        self.project = compile_project(self.hass, self.config)
        self.webhook_url()  # resolves base_url for artwork links

        # A setup that failed half-way may have left our handler behind.
        webhook.async_unregister(self.hass, self.webhook_id)
        webhook.async_register(
            self.hass, DOMAIN, f"AR Remote {self.client.host}", self.webhook_id,
            self._handle_webhook, local_only=True,
        )
        self._unsubs.append(lambda: webhook.async_unregister(self.hass, self.webhook_id))

        tracked = tracked_entities(self.config)
        if tracked:
            self._unsubs.append(
                async_track_state_change_event(self.hass, list(tracked), self._on_state_change)
            )
        if any(cinema_of(room) for room in self.config.get("rooms") or []):
            self._unsubs.append(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._on_service_call))
        self._unsubs.append(
            async_track_time_interval(self.hass, self._poll, POLL_INTERVAL)
        )
        self.hass.async_create_task(self._poll())
        # Timers that were running before a restart / reload: re-arm them once
        # every integration is up, so the entities exist when they fire.
        self._unsubs.append(async_at_started(self.hass, self._rearm_timers))

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._push_handle:
            self._push_handle()
            self._push_handle = None
        # Stop the in-memory timers; they stay in storage and the next setup re-arms them.
        for unsub in self._timer_unsubs.values():
            unsub()
        self._timer_unsubs.clear()
        for task in self._input_tasks.values():
            task.cancel()
        self._input_tasks.clear()
        for tasks in self._seq_tasks.values():
            for task in tasks:
                task.cancel()
        self._seq_tasks.clear()

    # ------------------------------------------------------------- sync logic

    async def _poll(self, _now=None) -> None:
        """Reachability, battery, and re-linking when the app lost its link."""
        try:
            info = await self.client.info()
        except RemoteError:
            if self.online:
                self.online = False
                async_dispatcher_send(self.hass, self.signal)
            return
        self.info = info
        self.online = True
        self._check_launchers(info)
        if info.get("battery") is not None:
            self.battery = info["battery"]
            self.charging = info.get("charging")
        url = self.webhook_url()
        try:
            if url and info.get("webhook_url") != url:
                await self.client.link(url)
            if info.get("project_version") != self.project.get("version"):
                await self.async_program()
        except RemoteError as err:
            _LOGGER.debug("Sync with %s failed: %s", self.client.host, err)
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def _check_launchers(self, info: dict) -> None:
        """Warn in HA when the stock launcher (RosCard) is switched on again."""
        from homeassistant.components import persistent_notification

        others = info.get("other_launchers") or []
        note_id = f"{DOMAIN}_launcher_{self.entry.entry_id}"
        if others:
            persistent_notification.async_create(
                self.hass,
                f"The remote at {self.client.host} has another home-screen app switched on "
                f"again: **{', '.join(others)}**. That brings back the clock lock screen and "
                "shows it first after updates. Plug the remote in over USB and run "
                "**tools/fix-remote.bat** (Windows) or **tools/fix-remote.sh** (Mac/Linux).",
                title="AR Remote: stock launcher is back",
                notification_id=note_id,
            )
        else:
            persistent_notification.async_dismiss(self.hass, note_id)

    async def async_program(self) -> None:
        """Push the compiled project and full state (Composer's 'Refresh Navigators')."""
        self.project = compile_project(self.hass, self.config)
        url = self.webhook_url()
        if url:
            await self.client.link(url)
        await self.client.push_project(self.project)
        await self.client.push_state(self.full_state())

    def full_state(self) -> dict:
        return {
            "full": True,
            "rooms": {
                rid: self._room_state(rid)
                for rid in dict.fromkeys(
                    [*self.current, *(r["id"] for r in self.config.get("rooms") or [] if cinema_of(r))]
                )
            },
            "entities": {eid: self._compact(eid) for eid in tracked_entities(self.config)},
        }

    def _room_state(self, room_id: str) -> dict:
        """What is running in a room: its activity and, with cinema lighting, its scene."""
        out: dict[str, Any] = {"activity": self.current.get(room_id)}
        cinema = cinema_of(self.room(room_id))
        if cinema is not None:
            now = self.scene_now.get(room_id)
            out["scene"] = now if any(s["value"] == now for s in cinema["scenes"]) else None
        return out

    def _now_playing_map(self) -> dict[str, list[str]]:
        """source -> the entities that say what is playing on it ('Show what's playing from')."""
        out: dict[str, list[str]] = {}
        for room in self.config.get("rooms") or []:
            for act in room.get("activities") or []:
                src, np = act.get("source"), act.get("now_playing")
                if isinstance(src, str) and isinstance(np, str) and src and np and np != src:
                    out.setdefault(src, [])
                    if np not in out[src]:
                        out[src].append(np)
        return out

    def _compact(self, entity_id: str) -> dict:
        """The entity's state for the remote; a source also gets the title / artist /
        picture of its 'Show what's playing from' entity (e.g. the TV's Google Cast
        entity, which knows the YouTube title and thumbnail)."""
        out = compact_state(self.hass.states.get(entity_id), self.base_url)
        for np in self._now_playing_map().get(entity_id, []):
            info = compact_state(self.hass.states.get(np), self.base_url)
            if info.get("s") in ("off", "unavailable", "unknown", "standby"):
                continue
            if info.get("t") or info.get("pic"):
                for key in ("t", "a", "pic"):
                    if info.get(key):
                        out[key] = info[key]
                    else:
                        out.pop(key, None)
                break
        return out

    @callback
    def _on_state_change(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        pending = self._pending.setdefault("entities", {})
        pending[entity_id] = self._compact(entity_id)
        # A 'now playing' entity changed: refresh the source it describes.
        for src, nps in self._now_playing_map().items():
            if entity_id in nps:
                pending[src] = self._compact(src)
        self._schedule_push()

    @callback
    def _schedule_push(self) -> None:
        if self._push_handle is None:
            self._push_handle = async_call_later(self.hass, PUSH_DELAY, self._flush)

    async def _flush(self, _now=None) -> None:
        self._push_handle = None
        payload, self._pending = self._pending, {}
        if not payload:
            return
        payload["full"] = False
        try:
            await self.client.push_state(payload)
        except RemoteError as err:
            _LOGGER.debug("State push skipped (remote asleep?): %s", err)

    # ----------------------------------------------------------------- lookup

    def room(self, room_id: str | None) -> dict | None:
        return next((r for r in self.config.get("rooms") or [] if r.get("id") == room_id), None)

    def activity(self, room_id: str | None, act_id: str | None) -> dict | None:
        room = self.room(room_id)
        if not room or not act_id:
            return None
        return next((a for a in room.get("activities") or [] if a.get("id") == act_id), None)

    # ---------------------------------------------------------------- webhook

    async def _handle_webhook(self, hass, webhook_id, request):
        from aiohttp import web

        try:
            msg = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "bad json"}, status=400)
        if not isinstance(msg, dict):
            return web.json_response({"ok": False, "error": "expected a JSON object"}, status=400)
        self._note_sender(request.remote)
        try:
            reply = await self.handle_message(msg)
        except Exception as err:  # noqa: BLE001 - never 500 back to the remote
            _LOGGER.exception("AR Remote message failed: %s", msg)
            return web.json_response({"ok": False, "error": str(err)})
        return web.json_response({"ok": True, **(reply or {})})

    @callback
    def _note_sender(self, addr: str | None) -> None:
        """The remote talks to us from another address than the one we have.

        After a router restart the remote can come back on a new IP: its
        presses still arrive, but nothing we send (state, projects) reaches it.
        Check that address, at most once a minute, and move over to it.
        """
        if not addr or addr == self.client.host:
            return
        try:
            if ip_address(addr).is_loopback:
                return
            ip_address(self.client.host)  # set up by name: leave it to DNS
        except ValueError:
            return
        now = time.monotonic()
        if now - self._moved_check < 60:
            return
        self._moved_check = now
        self.hass.async_create_task(self._follow(addr), "ar_remote address check")

    async def _follow(self, addr: str) -> None:
        try:
            await self.client.info()
            return  # the address we have still answers
        except RemoteError:
            pass
        probe = RemoteClient(async_get_clientsession(self.hass), addr, self.client.port)
        try:
            info = await probe.info()
        except RemoteError:
            return  # not the remote itself (a proxy, another machine)
        if info.get("app") != "ar_remote" or self.webhook_id not in str(info.get("webhook_url") or ""):
            return
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.entry_id != self.entry.entry_id and other.data.get(CONF_HOST) == addr:
                return
        old = self.client.host
        _LOGGER.warning("AR Remote moved from %s to %s; following it", old, addr)
        # Saving reloads the entry (new client) and programs the remote.
        self.hass.config_entries.async_update_entry(
            self.entry,
            data={**self.entry.data, CONF_HOST: addr},
            title=self.entry.title.replace(old, addr),
            unique_id=addr,
        )

    async def handle_message(self, msg: dict) -> dict | None:
        kind = msg.get("type")
        if not self.online:
            self.online = True
            async_dispatcher_send(self.hass, self.signal)

        if kind == "hello":
            stale = msg.get("project_version") != self.project.get("version")
            return {"project": self.project if stale else None, "state": self.full_state()}
        if kind == "key":
            await self._on_key(msg)
        elif kind == "activity":
            await self.start_activity(msg.get("room"), msg.get("activity"))
        elif kind == "room_off":
            await self.room_off(msg.get("room"), msg.get("choices"))
        elif kind == "slot":
            room_id = msg.get("room")
            act = self.activity(room_id, msg.get("activity"))
            # In the background: a long script must not hold up the remote's next press.
            self.hass.async_create_task(
                self._slot(room_id, act, str(msg.get("slot") or ""), "screen"), "ar_remote button"
            )
        elif kind == "run":
            await self.run_action(msg.get("entity"))
        elif kind == "cinema":
            await self.start_scene(msg.get("room"), msg.get("scene"))
        elif kind == "light":
            await self._light(msg)
        elif kind == "cover":
            await self._call("cover", f"{msg.get('action', 'stop')}_cover", msg.get("entity"))
        elif kind == "climate":
            await self._climate(msg)
        elif kind == "media":
            await self._media(msg.get("entity"), msg.get("action"))
        elif kind == "battery":
            self.battery = msg.get("level")
            self.charging = msg.get("charging")
            async_dispatcher_send(self.hass, self.signal)
        elif kind == "screen":
            self.screen = msg.get("screen")
        return None

    # ------------------------------------------------------------------- keys

    async def _on_key(self, msg: dict) -> None:
        key = str(msg.get("key") or "UNKNOWN")
        press = str(msg.get("press") or "short")
        data = {
            "device_id": self.entry.entry_id,
            "host": self.client.host,
            "key": key,
            "press": press,
            "room": msg.get("room"),
            "activity": msg.get("activity"),
            "screen": msg.get("screen"),
        }
        if press != "repeat":
            self.hass.bus.async_fire(EVENT_BUTTON, data)
            for listener in list(self.button_listeners):
                try:
                    listener(key, data)
                except Exception:  # noqa: BLE001 - an entity error must not stop the key
                    _LOGGER.exception("AR Remote: button listener failed")
        # Colour keys: run the activity's action whatever the remote decided about
        # routing (an older app, or a remote that lost track of the activity,
        # sends them as "ui" and they did nothing).
        if key in COLOR_KEYS and press == "short":
            room_id = msg.get("room")
            act = self._activity_for_key(room_id, msg.get("activity"), COLOR_KEYS[key])
            if act is None:
                self._note_press(room_id, {
                    "button": COLOR_KEYS[key], "via": "key",
                    "result": "no activity running in this room — start one first",
                })
                _LOGGER.warning("AR Remote: %s pressed in room %s, but no activity is running there", key, room_id)
                return
            self.hass.async_create_task(self._slot(room_id, act, COLOR_KEYS[key], "key"), "ar_remote button")
            return

        if msg.get("route") != "device" or press == "long":
            return
        if msg.get("ir") == "local":
            return  # the remote's own IR blaster already sent this key

        # ⏪ ⏵ ⏹ ⏩ set to "Run an action" under Remote settings: works on every screen.
        if key in MEDIA_KEYS:
            keys = (self.config.get("device") or {}).get("keys")
            cfg = keys.get(key) if isinstance(keys, dict) else None
            if isinstance(cfg, dict) and cfg.get("mode") == "action":
                await self.run_action(cfg.get("action"))
                return
            if isinstance(cfg, dict) and cfg.get("mode") not in (None, "transport"):
                return  # opens a screen on the remote; nothing to do here

        room_id = msg.get("room")
        # HA's record first; else the activity the remote says it is showing.
        act = self.activity(room_id, self.current.get(room_id)) or self.activity(room_id, msg.get("activity"))
        if act is None:
            _LOGGER.warning("AR Remote: %s pressed in room %s, but no activity is running there", key, room_id)
            if key in COLOR_KEYS:
                self._note_press(room_id, {"button": COLOR_KEYS[key], "result": "no activity running in this room"})
            return

        if key in ("VOLUME_UP", "VOLUME_DOWN", "MUTE"):
            vol = act.get("volume") or act.get("source")
            await self._media(vol, key.lower())
            return
        if key in COLOR_KEYS:
            self.hass.async_create_task(self._slot(room_id, act, COLOR_KEYS[key], "key"), "ar_remote button")
            return

        commands = COMMAND_SETS.get(act.get("command_set") or "", {})
        if act.get("dpad") and key in commands:
            await self._call(
                "remote", "send_command", act["dpad"], {"command": commands[key]}
            )
            return
        if key in TRANSPORT_SERVICES and act.get("source"):
            await self._call("media_player", TRANSPORT_SERVICES[key], act["source"])

    # ------------------------------------------------------------- activities

    async def _script(self, room_id: str, act: dict, key: str) -> Script | None:
        """The activity's start/stop sequence as an HA script (delays and all)."""
        cache = (room_id, act["id"], key)
        if cache in self._scripts:
            return self._scripts[cache]
        script = None
        actions = act.get(key) or []
        if actions:
            try:
                sequence = await async_validate_actions_config(self.hass, cv.SCRIPT_SCHEMA(actions))
                script = Script(
                    self.hass, sequence, f"AR Remote {act['name']} {key}", DOMAIN,
                    script_mode="restart", logger=_LOGGER,
                )
            except Exception as err:  # noqa: BLE001 - a bad sequence must not break the room
                _LOGGER.warning("AR Remote: %s %s is invalid: %s", act["name"], key, err)
        self._scripts[cache] = script
        return script

    @staticmethod
    def _devices(act: dict) -> list[dict]:
        """The activity's 'Also turn on' list: [{"entity": ..., "source": ... | None}]."""
        return [
            d for d in act.get("devices") or []
            if isinstance(d, dict) and isinstance(d.get("entity"), str) and d["entity"]
        ]

    def _core_entities(self, act: dict) -> set[str]:
        """Source, amp and the extra devices the activity powers on."""
        ents = {e for e in (act.get("source"), act.get("volume")) if e}
        ents |= {d["entity"] for d in self._devices(act)}
        return ents

    @staticmethod
    def _pulse_entities(act: dict) -> set[str]:
        """Devices the activity switches on for a few seconds only."""
        return {d["entity"] for d in timed_list(act.get("pulse"))}

    async def _activity_entities(self, room_id: str, act: dict) -> set[str]:
        """Everything the activity switches on: source, amp, extra devices, pulses, start-step targets."""
        ents = self._core_entities(act) | self._pulse_entities(act) | self._step_on_entities(act)
        script = await self._script(room_id, act, "start_actions")
        if script is not None:
            ents |= set(script.referenced_entities)
        return ents

    # ------------------------------------------------------- step sequences

    @staticmethod
    def _steps(act: dict | None, key: str) -> list[dict]:
        steps = (act or {}).get(key)
        return [st for st in steps if isinstance(st, dict)] if isinstance(steps, list) else []

    def _step_on_entities(self, act: dict) -> set[str]:
        """What the start steps switch on (they go off at Room Off unless the off steps handle them)."""
        return {
            e for st in self._steps(act, "start_steps") if st.get("do") in ("on", "dim", "toggle")
            for e in entity_list(st.get("entities"))
        }

    def _end_step_entities(self, act: dict | None) -> set[str]:
        """What the off steps take care of themselves (Room Off leaves these to them)."""
        return {e for st in self._steps(act, "end_steps") for e in entity_list(st.get("entities"))}

    @callback
    def _cancel_sequences(self, room_id: str) -> None:
        for task in self._seq_tasks.pop(room_id, set()):
            if not task.done():
                task.cancel()

    @callback
    def _start_sequence(
        self, room_id: str, act: dict, key: str, skip: set[str] | None = None, when: str | None = None,
    ) -> None:
        steps = self._steps(act, key)
        if when:
            # Off steps: only those switched on for Room Off / for switching activity.
            steps = [st for st in steps if end_runs(st, when)]
        if skip:
            # Switching to another activity: leave alone what the new one uses.
            steps = [
                {**st, "entities": [e for e in entity_list(st.get("entities")) if e not in skip]}
                for st in steps
            ]
        if not steps:
            return
        task = self.hass.async_create_task(
            self._run_steps(act.get("name") or "", key, steps), f"ar_remote {key}"
        )
        tasks = self._seq_tasks.setdefault(room_id, set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _run_steps(self, name: str, key: str, steps: list[dict]) -> None:
        """Run the steps top to bottom: do the step to its devices, then wait."""
        try:
            for i, st in enumerate(steps, 1):
                for eid in entity_list(st.get("entities")):
                    try:
                        await self._do_step(eid, st.get("do") or "on", st.get("level"))
                    except Exception:  # noqa: BLE001 - one device must not stop the rest
                        _LOGGER.exception("AR Remote: %s %s step %s failed on %s", name, key, i, eid)
                wait = seconds(st.get("wait"))
                if wait > 0:
                    await asyncio.sleep(wait)
        except asyncio.CancelledError:
            _LOGGER.debug("AR Remote: %s %s stopped (room off / another activity)", name, key)
            raise

    async def _do_step(self, entity_id: str, do: str, level: Any) -> None:
        domain = entity_id.split(".", 1)[0]
        if do == "off":
            await self._explicit_off(entity_id)
        elif do == "press":
            await self.run_action(entity_id)
        elif do == "toggle":
            if domain in PRESS_DOMAINS:
                await self.run_action(entity_id)
            else:
                await self._call("homeassistant", "toggle", entity_id)
        elif do == "dim":
            pct = max(1, min(100, int(seconds(level, 50) or 50)))
            if domain == "light":
                await self._call("light", "turn_on", entity_id, {"brightness_pct": pct})
            elif domain == "cover":
                await self._call("cover", "set_cover_position", entity_id, {"position": pct})
            elif domain == "media_player":
                await self._call("media_player", "volume_set", entity_id, {"volume_level": round(pct / 100, 2)})
            elif domain == "fan":
                await self._call("fan", "set_percentage", entity_id, {"percentage": pct})
            else:
                await self._turn_on(entity_id)
        else:  # on
            if domain == "cover":
                await self._call("cover", "open_cover", entity_id)
            else:
                await self._turn_on(entity_id)

    def _run(self, script: Script | None) -> None:
        if script is not None:
            self.hass.async_create_task(script.async_run(context=Context()), "ar_remote sequence")

    def _features(self, entity_id: str) -> int | None:
        state = self.hass.states.get(entity_id)
        if state is None or "supported_features" not in state.attributes:
            return None  # unknown: just try the call
        try:
            return int(state.attributes.get("supported_features") or 0)
        except (TypeError, ValueError):
            return None

    def _siblings(self, entity_id: str) -> list[str]:
        """Other media players on the same HA device (Denon AVR + HEOS, main zone + zone 2)."""
        try:
            from homeassistant.helpers import entity_registry as er

            reg = er.async_get(self.hass)
            entry = reg.async_get(entity_id)
            if entry is None or not entry.device_id:
                return []
            return [
                e.entity_id for e in er.async_entries_for_device(reg, entry.device_id)
                if e.entity_id != entity_id and e.entity_id.startswith("media_player.")
            ]
        except Exception:  # noqa: BLE001 - registry lookups are only a fallback
            return []

    def _power_entity(self, entity_id: str, feature: int) -> str | None:
        """The entity that can actually power this player on/off.

        A HEOS entity can't switch a Denon off; its Denon AVR sibling can.
        None when nothing on the device can.
        """
        feats = self._features(entity_id)
        if feats is None or feats & feature:
            return entity_id  # unknown (not loaded yet): just try it
        for sib in self._siblings(entity_id):
            sf = self._features(sib)
            if sf is not None and sf & feature:
                return sib
        return None

    async def _switch_off(self, entity_ids: set[str], report: dict | None = None) -> None:
        for eid in sorted(entity_ids):
            domain = eid.split(".", 1)[0]
            if domain == "media_player":
                feats = self._features(eid)
                if feats is None or feats & MP_PAUSE:
                    await self._call("media_player", "media_pause", eid)
                target = self._power_entity(eid, MP_TURN_OFF)
                if target is None:
                    if report is not None:
                        report.setdefault("cannot_power_off", []).append(eid)
                    _LOGGER.warning(
                        "AR Remote: %s can't be switched off (no power-off support on it or its device)", eid
                    )
                    continue
                await self._call("media_player", "turn_off", target)
                if report is not None:
                    report.setdefault("switched_off", []).append(target)
            elif domain in OFF_DOMAINS:
                await self._call("homeassistant", "turn_off", eid)
                if report is not None:
                    report.setdefault("switched_off", []).append(eid)

    def _off_commands(self, room_id: str) -> dict[str, str]:
        """device -> its 'turn off with' command, from every activity in the room."""
        out: dict[str, str] = {}
        for act in (self.room(room_id) or {}).get("activities") or []:
            for dev in self._devices(act):
                off = dev.get("off")
                if isinstance(off, str) and "." in off:
                    out[dev["entity"]] = off
        return out

    async def _power_off(
        self, room_id: str, entity_ids: set[str], report: dict | None = None, listed: bool = False
    ) -> None:
        """Switch devices off the right way.

        - a device with a "turn off with" command: that command (e.g. the IR
          "projector off" button) — never its "on" button again;
        - a button / script / scene: pressed only when the installer put it on
          an off list (`listed`); an "on" button without an off command can't be
          switched off and is reported;
        - everything else: switched off.
        """
        cmds = self._off_commands(room_id)
        devices = {d["entity"] for a in (self.room(room_id) or {}).get("activities") or [] for d in self._devices(a)}
        plain: set[str] = set()
        for eid in sorted(entity_ids):
            cmd = cmds.get(eid)
            if cmd:
                await self._explicit_off(cmd, report)
            elif listed:
                # Picked by the installer for an off list: whatever it is, do its "off".
                await self._explicit_off(eid, report)
            elif eid.split(".", 1)[0] in PRESS_DOMAINS:
                if eid in devices and report is not None:
                    report.setdefault("cannot_power_off", []).append(f"{eid} (no 'turn off with' set)")
            else:
                plain.add(eid)
        await self._switch_off(plain, report)

    async def _explicit_off(self, entity_id: str, report: dict | None = None) -> None:
        """An entity the installer picked as an "off": run / press it, or switch it off."""
        domain = entity_id.split(".", 1)[0]
        if domain in PRESS_DOMAINS:
            await self.run_action(entity_id)  # automation → trigger, script → run, button → press
            if report is not None:
                report.setdefault("pressed", []).append(entity_id)
        elif domain == "cover":
            await self._call("cover", "close_cover", entity_id)
            if report is not None:
                report.setdefault("switched_off", []).append(entity_id)
        elif domain in OFF_DOMAINS:
            await self._switch_off({entity_id}, report)
        else:
            await self._call("homeassistant", "turn_off", entity_id)
            if report is not None:
                report.setdefault("switched_off", []).append(entity_id)

    async def _off_or_press(self, entity_ids: set[str]) -> None:
        """For lists the installer picked: switch things off, press buttons / run scripts.

        Never used on start-step targets, so a scene used to start an activity
        is never re-run at Room Off.
        """
        press = {e for e in entity_ids if e.split(".", 1)[0] in PRESS_DOMAINS}
        await self._switch_off(entity_ids - press)
        for eid in sorted(press):
            await self.run_action(eid)

    async def _end_activity(
        self, room_id: str, act: dict, keep: set[str], report: dict | None = None,
        seq_skip: set[str] | None = None, when: str = "room_off",
    ) -> set[str]:
        """Stop the start sequence, run the stop sequence, switch off what it used."""
        start = await self._script(room_id, act, "start_actions")
        if start is not None and start.is_running:
            await start.async_stop()
        self._run(await self._script(room_id, act, "stop_actions"))
        # The "when it's switched off" steps run in the background and look after
        # their own devices, so those aren't switched off here.
        self._start_sequence(room_id, act, "end_steps", skip=seq_skip or set(), when=when)
        keep = keep | self._end_step_entities(act)
        if act.get("turn_off_on_end", True):
            off = await self._activity_entities(room_id, act) - keep
        else:
            off = (self._core_entities(act) | self._pulse_entities(act)) - keep
        await self._power_off(room_id, off, report)
        n = len([st for st in self._steps(act, "end_steps") if end_runs(st, when)])
        if report is not None and n:
            report["off_steps"] = f"{n} step(s) running"
        return off

    def _lock(self, room_id: str) -> asyncio.Lock:
        """One change at a time per room: a fast double-press can't interleave."""
        return self._locks.setdefault(room_id, asyncio.Lock())

    async def start_activity(self, room_id: str | None, act_id: str | None) -> None:
        room = self.room(room_id)
        new = self.activity(room_id, act_id)
        if room is None or new is None:
            return
        async with self._lock(room["id"]):
            await self._start_activity(room["id"], new)

    def _still_running(self, act: dict) -> bool:
        """True when the activity's own players are actually on.

        HA's record says the activity runs; this guards against someone having
        switched the TV off with another remote, so pressing it again on the
        AR Remote starts it properly instead of doing nothing.
        """
        players = [
            e for e in self._core_entities(act)
            if e.startswith("media_player.") and self.hass.states.get(e) is not None
        ]
        return not players or any(self._is_on(e) for e in players)

    def _switch_only(self, old: dict, new: dict) -> bool:
        """Going from one activity to another of the same kind (Netflix → Apple TV):
        the room is already in its scene, so only the sources change — unless the
        new activity is set to run its start steps again on a switch."""
        if new.get("switch_mode") == "full":
            return False
        return (old.get("kind") or "watch") == (new.get("kind") or "watch") and self._still_running(old)

    async def _start_activity(self, room_id: str, new: dict) -> None:
        old = self.activity(room_id, self.current.get(room_id))
        if old is not None and old["id"] == new["id"] and self._still_running(old):
            # Already playing: pressing it again (back from Lights → Watch → Netflix)
            # must not re-run the scene. Just make sure the remote shows it.
            _LOGGER.debug("AR Remote: %s already running in %s, nothing to do", new.get("name"), room_id)
            await self._set_current(room_id, new["id"])
            return
        if old is not None and old["id"] != new["id"] and self._switch_only(old, new):
            await self._switch_activity(room_id, old, new)
            return
        uses = await self._activity_entities(room_id, new)
        # A Room Off "stay on for X min" or an earlier pulse must not switch off
        # something this activity is about to use.
        self._cancel_timers(room_id, uses)
        self._cancel_inputs(room_id)
        self._cancel_sequences(room_id)  # an earlier start / off script stops here
        if old and old["id"] != new["id"]:
            await self._end_activity(room_id, old, uses, seq_skip=uses, when="change")
        # The "when it starts" steps: from the first second, alongside the devices.
        self._start_sequence(room_id, new, "start_steps")

        # 1. Things that must go off when this activity starts (now, or after N s).
        for item in timed_list(new.get("off_on_start")):
            after = seconds(item.get("after"))
            if after > 0:
                self._schedule_off(room_id, item["entity"], after)
            else:
                self._cancel_timers(room_id, {item["entity"]})
                await self._power_off(room_id, {item["entity"]}, listed=True)

        # 2. Pulses: on now, off again by themselves after their own time.
        for item in timed_list(new.get("pulse")):
            await self._turn_on(item["entity"])
            self._schedule_off(room_id, item["entity"], seconds(item.get("seconds"), 5.0) or 5.0)

        # 3. Source, amp and every "Also turn on" device.
        targets = self._input_targets(new)
        was_on = {eid: self._is_on(eid) for eid in targets}
        not_powered = self._not_powered(new)
        for eid in (new.get("volume"), new.get("source")):
            if eid and eid not in not_powered:
                await self._call("media_player", "turn_on", self._power_entity(eid, MP_TURN_ON) or eid)
        for dev in self._devices(new):
            if self._skip_press(new, dev):
                continue
            await self._turn_on(dev["entity"])
        await self.run_action(new.get("power_on"))
        self._run(await self._script(room_id, new, "start_actions"))
        await self._set_current(room_id, new["id"])

        # 4. Inputs and volume once everything has had time to wake up. Runs in
        #    the background so the remote isn't kept waiting and Room Off (or
        #    another activity) can cancel it.
        self._cancel_inputs(room_id)
        if targets or new.get("start_volume") is not None or (new.get("volume") and new.get("sound_mode")):
            delay = 0.0 if targets and all(was_on.values()) else seconds(
                new.get("input_delay"), DEFAULT_INPUT_DELAY
            )
            self._input_tasks[room_id] = self.hass.async_create_task(
                self._switch_inputs(room_id, new, delay), "ar_remote inputs"
            )

    async def _switch_activity(self, room_id: str, old: dict, new: dict) -> None:
        """Watch → Watch (or Listen → Listen): change sources only.

        Lights, scenes and start / off steps stay as they are — the room is
        already in its scene. Devices the old activity used and the new one
        doesn't are switched off; the new one's devices that are off come on;
        then the inputs switch (no wait when everything was already on).
        """
        old_core, new_core = self._core_entities(old), self._core_entities(new)
        self._cancel_timers(room_id, new_core)
        self._cancel_inputs(room_id)
        # Devices only the old one needed (a different player, say). Never its
        # lights or step targets: those belong to the scene, which stays.
        await self._power_off(room_id, old_core - new_core)

        targets = self._input_targets(new)
        was_on = {eid: self._is_on(eid) for eid in targets}
        skip = {d["entity"] for d in self._devices(new) if self._skip_press(new, d)}
        skip |= self._not_powered(new)
        for eid in (new.get("volume"), new.get("source"), *(d["entity"] for d in self._devices(new))):
            if not eid or eid in skip:
                continue
            if eid in old_core:
                # Shared with the old activity, so already on. An IR "on" button
                # pressed again could toggle the device off: leave it.
                if eid.split(".", 1)[0] in PRESS_DOMAINS or self._is_on(eid):
                    continue
            await self._turn_on(eid)
        await self._set_current(room_id, new["id"])

        if targets or new.get("start_volume") is not None or (new.get("volume") and new.get("sound_mode")):
            delay = 0.0 if targets and all(was_on.values()) else seconds(
                new.get("input_delay"), DEFAULT_INPUT_DELAY
            )
            self._input_tasks[room_id] = self.hass.async_create_task(
                self._switch_inputs(room_id, new, delay), "ar_remote inputs"
            )

    def _input_targets(self, act: dict) -> dict[str, str]:
        """media player -> input it must be on for this activity."""
        out: dict[str, str] = {}
        if act.get("volume") and act.get("input"):
            out[act["volume"]] = act["input"]
        if act.get("source") and act.get("source_input"):
            out[act["source"]] = act["source_input"]
        for dev in self._devices(act):
            if dev.get("source") and dev["entity"].startswith("media_player."):
                out[dev["entity"]] = dev["source"]
        return out

    def _skip_press(self, act: dict, dev: dict) -> bool:
        """An Also-turn-on button with "check sensor first": don't press it while
        the sensor is on (or off, if the toggle says so). A sensor that's
        missing, unavailable or unknown never stops the press."""
        if dev["entity"].split(".", 1)[0] not in ("button", "input_button"):
            return False
        if "skip_sensor" in dev:
            sensor, when = dev.get("skip_sensor"), dev.get("skip_when", "on")
        else:  # 3.0.0 / 3.0.1 settings
            sensor, when = dev.get("skip_if_on") or act.get("devices_skip_if_on"), "on"
        if not sensor:
            return False
        state = self.hass.states.get(sensor)
        if state is None or state.state in ("unavailable", "unknown"):
            return False
        is_on = state.state not in ASLEEP
        skip = is_on if when != "off" else not is_on
        if skip:
            _LOGGER.debug("AR Remote: %s not pressed, %s is %s", dev["entity"], sensor, state.state)
        return skip

    @staticmethod
    def _not_powered(act: dict) -> set[str]:
        """Source / volume device the installer set not to switch on at start."""
        out: set[str] = set()
        if act.get("source") and act.get("source_power", True) is False:
            out.add(act["source"])
        if act.get("volume") and act.get("volume_power", True) is False:
            out.add(act["volume"])
        # The same player as source and volume: switched on if either says so.
        if act.get("source") == act.get("volume") and (
            act.get("source_power", True) is not False or act.get("volume_power", True) is not False
        ):
            out.discard(act.get("source"))
        return out

    def _is_on(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state not in ASLEEP

    @callback
    def _cancel_inputs(self, room_id: str) -> None:
        task = self._input_tasks.pop(room_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def _switch_inputs(self, room_id: str, act: dict, delay: float) -> None:
        """Wait `delay` s after power-on, then set inputs (only where not already right) and volume."""
        try:
            if delay > 0:
                await asyncio.sleep(delay)
            idle = {e for e in self._not_powered(act) if not self._is_on(e)}
            for eid, wanted in self._input_targets(act).items():
                if eid in idle:
                    continue  # not switched on by this activity and still off
                state = self.hass.states.get(eid)
                current = state.attributes.get("source") if state is not None else None
                if current is not None and str(current) == wanted:
                    continue  # already on it: leave it alone
                await self._select_source(eid, wanted)
            start_volume = act.get("start_volume")
            if act.get("volume") and act["volume"] not in idle and start_volume is not None:
                level = seconds(start_volume, -1)
                if 0 <= level <= 100:
                    await self._call(
                        "media_player", "volume_set", act["volume"], {"volume_level": round(level / 100, 2)}
                    )
            # Sound mode (Stereo, Dolby Surround …) a few seconds after the input
            # change: most amps ignore it while they are still switching input.
            mode = act.get("sound_mode")
            if act.get("volume") and act["volume"] not in idle and mode:
                await asyncio.sleep(seconds(act.get("sound_mode_delay"), DEFAULT_SOUND_MODE_DELAY))
                await self._select_sound_mode(act["volume"], str(mode))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a failed input switch must not break the room
            _LOGGER.exception("AR Remote: switching inputs for %s failed", act.get("name"))
        finally:
            if self._input_tasks.get(room_id) is asyncio.current_task():
                self._input_tasks.pop(room_id, None)

    def room_off_entities(self, room: dict) -> set[str]:
        """What Room Off switches off besides the running activity (with the default choices)."""
        plan = room_off_plan(room)
        ents = plan["plain"] | plan["listed"]
        for choice in plan["choices"]:
            if choice["default_off"]:
                ents |= set(choice["entities"])
        return ents

    @staticmethod
    def room_off_delayed(room: dict) -> dict[str, float]:
        """entity -> seconds it keeps running after Room Off."""
        return {e: m * 60 for e, m in room_off_plan(room)["delayed"].items()}

    async def room_off(self, room_id: str | None, choices: Any = None) -> None:
        """Everything in the room goes off; music pauses first.

        Four groups (see project.room_off_plan): turns off · your choice (the
        remote's Room Off sheet sends `choices`: id -> True = turn it off) ·
        stays on for its own minutes · never touched.
        """
        room = self.room(room_id)
        if room is None:
            return
        room_id = room["id"]
        choices = choices if isinstance(choices, dict) else {}
        async with self._lock(room_id):
            plan = room_off_plan(room)
            delayed = {e: m * 60 for e, m in plan["delayed"].items()}
            chosen_off: set[str] = set()
            chosen_listed: set[str] = set()
            left_on: set[str] = set()
            for choice in plan["choices"]:
                want = choices.get(choice["id"], choice["default_off"])
                ents = set(choice["entities"])
                if bool(want):
                    (chosen_listed if choice["listed"] else chosen_off).update(ents)
                else:
                    left_on |= ents
            never = plan["never"]
            current = self.activity(room_id, self.current.get(room_id))
            # Devices the activity's "when it's switched off" steps handle are
            # left to them; kept and never-touched devices are left alone.
            keep = left_on | never
            hold = set(delayed) | self._end_step_entities(current) | keep
            plain = (plan["plain"] | chosen_off) - delayed.keys()
            listed = (plan["listed"] | chosen_listed) - delayed.keys()
            handled = plain | listed | hold
            if current:
                handled |= await self._activity_entities(room_id, current)
            # Whatever happens to these now is decided here, not by an older timer
            # or an input switch still waiting to run.
            self._cancel_timers(room_id, handled - keep)
            self._cancel_inputs(room_id)
            self._cancel_sequences(room_id)

            report: dict[str, Any] = {"at": dt_util.now().isoformat(timespec="seconds")}
            await self._stop_scene(room, never)
            done: set[str] = set()
            if current:
                done |= await self._end_activity(room_id, current, hold, report, seq_skip=never)
            # Devices the room's activities use, the lights, the climate: their own
            # "turn off with" command, else switched off. A device switched on by
            # a button with no off command can't be switched off and is reported.
            await self._power_off(room_id, plain - listed - done - hold, report)
            # The room's own off lists: buttons / scripts on them are pressed.
            await self._power_off(room_id, listed - done - hold, report, listed=True)
            for eid, secs in delayed.items():
                self._schedule_off(room_id, eid, secs)
            report["kept_running_minutes"] = {e: round(v / 60, 1) for e, v in delayed.items()}
            if left_on:
                report["left_on"] = sorted(left_on)
            cant = report.get("cannot_power_off") or []
            report["note"] = (
                "Nothing listed to switch off — add the room's devices to its activities or lists"
                if not report.get("switched_off") and not report.get("pressed")
                else f"{len(cant)} device(s) can't be powered off by Home Assistant" if cant else "ok"
            )
            self.last_room_off[room_id] = report
            _LOGGER.info("AR Remote: Room Off %s: %s", room_id, report)
            if room.get("off_action"):
                await self.run_action(room["off_action"])
            await self._set_current(room_id, None)

    def _sources_of(self, entity_id: str) -> list[str]:
        state = self.hass.states.get(entity_id)
        listed = state.attributes.get("source_list") if state is not None else None
        return [str(x) for x in listed] if isinstance(listed, (list, tuple)) else []

    async def _select_source(self, entity_id: str, source: str) -> None:
        """Select an input; if this entity doesn't list it but another entity of the
        same receiver does (Denon AVR vs HEOS, main zone vs zone 2), ask that one."""
        target = entity_id
        if source not in self._sources_of(entity_id):
            target = next(
                (sib for sib in self._siblings(entity_id) if source in self._sources_of(sib)), entity_id
            )
        await self._call("media_player", "select_source", target, {"source": source})

    def _sound_modes_of(self, entity_id: str) -> list[str]:
        state = self.hass.states.get(entity_id)
        listed = state.attributes.get("sound_mode_list") if state is not None else None
        return [str(x) for x in listed] if isinstance(listed, (list, tuple)) else []

    async def _select_sound_mode(self, entity_id: str, mode: str) -> None:
        """Set the amp's sound mode, unless it is already on it. Asks a sibling
        entity of the same receiver if only that one lists the mode."""
        target = entity_id
        if mode not in self._sound_modes_of(entity_id):
            target = next(
                (sib for sib in self._siblings(entity_id) if mode in self._sound_modes_of(sib)), entity_id
            )
        state = self.hass.states.get(target)
        if state is not None and str(state.attributes.get("sound_mode") or "") == mode:
            return
        await self._call("media_player", "select_sound_mode", target, {"sound_mode": mode})

    async def _turn_on(self, entity_id: str) -> None:
        domain = entity_id.split(".", 1)[0]
        if domain in PRESS_DOMAINS:
            await self.run_action(entity_id)  # e.g. an IR "projector on" button
            return
        if domain == "media_player":
            await self._call(domain, "turn_on", self._power_entity(entity_id, MP_TURN_ON) or entity_id)
        elif domain in ("remote", "switch", "light", "fan", "siren"):
            await self._call(domain, "turn_on", entity_id)
        else:
            await self._call("homeassistant", "turn_on", entity_id)

    async def _set_current(self, room_id: str, act_id: str | None) -> None:
        self.current[room_id] = act_id
        await self._save()
        self._pending.setdefault("rooms", {})[room_id] = self._room_state(room_id)
        self._schedule_push()
        async_dispatcher_send(self.hass, self.signal)

    async def _save(self) -> None:
        try:
            await self._store.async_save({"current": self.current, "timers": self._timers, "scenes": self.scene_now})
        except Exception as err:  # noqa: BLE001 - a full disk must not break the room
            _LOGGER.warning("AR Remote: could not save state: %s", err)

    # ----------------------------------------------------------------- timers

    @property
    def timers(self) -> dict[str, dict]:
        """Pending switch-offs (read-only view for diagnostics)."""
        return dict(self._timers)

    @callback
    def _schedule_off(self, room_id: str, entity_id: str, delay: float) -> None:
        """Switch entity_id off in `delay` seconds (replaces any timer it had)."""
        key = f"{room_id}|{entity_id}"
        self._timers[key] = {"room": room_id, "entity": entity_id, "at": time.time() + delay}
        self._arm(key)

    @callback
    def _cancel_timers(self, room_id: str, entity_ids: set[str] | None = None) -> None:
        for key, timer in list(self._timers.items()):
            if timer.get("room") != room_id:
                continue
            if entity_ids is not None and timer.get("entity") not in entity_ids:
                continue
            self._timers.pop(key, None)
            unsub = self._timer_unsubs.pop(key, None)
            if unsub:
                unsub()

    @callback
    def _arm(self, key: str) -> None:
        timer = self._timers.get(key)
        old = self._timer_unsubs.pop(key, None)
        if old:
            old()
        if timer is None:
            return
        delay = max(0.0, float(timer["at"]) - time.time())

        @callback
        def _fire(_now: Any) -> None:
            self._timer_unsubs.pop(key, None)
            if self._timers.get(key) is not timer:
                return  # replaced or cancelled meanwhile
            self._timers.pop(key, None)
            self.hass.async_create_task(
                self._timer_fired(str(timer.get("room") or ""), timer["entity"]), "ar_remote timer"
            )

        self._timer_unsubs[key] = async_call_later(self.hass, delay, _fire)

    async def _timer_fired(self, room_id: str, entity_id: str) -> None:
        await self._power_off(room_id, {entity_id}, listed=True)
        await self._save()

    @callback
    def _rearm_timers(self, _hass: HomeAssistant | None = None) -> None:
        for key in list(self._timers):
            self._arm(key)

    # ---------------------------------------------------------------- actions

    def _activity_for_key(self, room_id: str | None, reported: str | None, slot: str) -> dict | None:
        """The activity a colour key belongs to: HA's record, else what the remote
        reports, else the room's only activity with something on that key."""
        act = self.activity(room_id, self.current.get(room_id or "")) or self.activity(room_id, reported)
        if act is not None:
            return act
        room = self.room(room_id)
        with_slot = [
            a for a in (room or {}).get("activities") or []
            if ((a.get("slots") or {}).get(slot) or {}).get("action")
        ]
        return with_slot[0] if len(with_slot) == 1 else None

    @callback
    def _note_press(self, room_id: str | None, info: dict) -> None:
        if not room_id:
            return
        info["at"] = dt_util.now().isoformat(timespec="seconds")
        self.last_button[room_id] = info
        async_dispatcher_send(self.hass, self.signal)
        # Show the outcome on the remote itself, so a key that "does nothing" says why.
        name = str(info.get("button") or "").capitalize()
        result = str(info.get("result") or "")
        text = f"{name} ✓" if result.startswith("ok") else f"{name}: {result}"
        self._pending["toast"] = text[:120]
        self._schedule_push()

    async def _slot(self, room_id: str | None, act: dict | None, slot: str, via: str) -> None:
        """A custom / colour button: run its action and record what happened."""
        info: dict[str, Any] = {"button": slot, "via": via}
        if act is None:
            info["result"] = "activity not found (save and program the remote again)"
            self._note_press(room_id, info)
            return
        info["activity"] = act.get("name")
        action = ((act.get("slots") or {}).get(slot) or {}).get("action")
        info["action"] = action
        if not action:
            info["result"] = "no action set for this button"
            _LOGGER.warning("AR Remote: %s button in %s has no action set", slot, act.get("name"))
            self._note_press(room_id, info)
            return
        domain, service = self._action_service(action)
        try:
            await self.hass.services.async_call(domain, service, {"entity_id": action}, blocking=True)
            info["result"] = f"ok ({domain}.{service})"
        except Exception as err:  # noqa: BLE001 - show it, never break the remote
            info["result"] = f"failed: {err}"
            _LOGGER.warning("AR Remote: %s button (%s) failed: %s", slot, action, err)
        self._note_press(room_id, info)

    @staticmethod
    def _action_service(entity_id: str) -> tuple[str, str]:
        """script/scene → turn_on, button → press, automation → trigger, anything else → toggle."""
        domain = entity_id.split(".", 1)[0]
        service = {
            "script": "turn_on",
            "scene": "turn_on",
            "button": "press",
            "input_button": "press",
            "automation": "trigger",
        }.get(domain)
        return (domain, service) if service else ("homeassistant", "toggle")

    # --------------------------------------------------------- cinema lighting

    async def start_scene(self, room_id: str | None, scene_id: Any) -> None:
        """Run the room's cinema script with the scene's value, like the dashboard button does."""
        cinema = cinema_of(self.room(room_id))
        if cinema is None:
            return
        scene = next((s for s in cinema["scenes"] if s["value"] == str(scene_id)), None)
        if scene is None:
            return
        if self.hass.states.get(cinema["script"]) is None:
            _LOGGER.warning("AR Remote: cinema lighting script %s doesn't exist", cinema["script"])
            # The remote already shows the scene as on: put it back, and say why.
            self._pending.setdefault("rooms", {})[room_id] = self._room_state(room_id)
            self._pending["toast"] = f"{cinema['script']} not found"
            self._schedule_push()
            return
        # _on_service_call sees this call too, and marks the scene as on.
        await self._call(
            "script", "turn_on", cinema["script"], {"variables": {cinema["field"]: scene["value"]}}
        )

    @callback
    def _on_service_call(self, event: Event) -> None:
        """A cinema scene was started, from the remote, a dashboard or an automation."""
        data = event.data
        if data.get("domain") != "script":
            return
        for room in self.config.get("rooms") or []:
            cinema = cinema_of(room)
            if cinema is None:
                continue
            scene = called_scene(cinema, data.get("domain"), data.get("service"), data.get("service_data"))
            if scene is None:
                continue
            self.scene_now[room["id"]] = scene
            self._pending.setdefault("rooms", {})[room["id"]] = self._room_state(room["id"])
            self._schedule_push()
            self.hass.async_create_task(self._save(), "ar_remote save scene")

    async def _stop_scene(self, room: dict, never: set[str]) -> None:
        """Room Off: no scene is on any more. A moving scene (police, fades) is still
        running its script and would switch the lights on again, so that stops first."""
        cinema = cinema_of(room)
        if cinema is None:
            return
        self.scene_now[room["id"]] = None
        script = cinema["script"]
        state = self.hass.states.get(script)
        if state is None or state.state != "on" or script in never:
            return
        try:
            await self.hass.services.async_call("script", "turn_off", {"entity_id": script}, blocking=True)
        except Exception as err:  # noqa: BLE001 - Room Off carries on
            _LOGGER.warning("AR Remote: could not stop %s: %s", script, err)

    async def run_action(self, entity_id: str | None) -> None:
        if not entity_id or "." not in entity_id:
            return
        domain = entity_id.split(".", 1)[0]
        service = {
            "script": "turn_on",
            "scene": "turn_on",
            "button": "press",
            "input_button": "press",
            "automation": "trigger",
        }.get(domain)
        if service is None:
            await self._call("homeassistant", "toggle", entity_id)
        else:
            await self._call(domain, service, entity_id)

    async def _light(self, msg: dict) -> None:
        entity = msg.get("entity")
        if entity and not entity.startswith("light."):
            # A relay / switch in the room's lights: on or off only.
            if msg.get("action") == "set":
                on = _int(msg.get("brightness")) > 0
                await self._call("homeassistant", "turn_on" if on else "turn_off", entity)
            else:
                await self._call("homeassistant", "toggle", entity)
            return
        if msg.get("action") == "set":
            level = max(0, min(100, _int(msg.get("brightness"))))
            if level == 0:
                await self._call("light", "turn_off", entity)
            else:
                await self._call("light", "turn_on", entity, {"brightness_pct": level})
        else:
            await self._call("light", "toggle", entity)

    async def _climate(self, msg: dict) -> None:
        entity = msg.get("entity")
        state = self.hass.states.get(entity) if entity else None
        if state is None:
            return
        action = msg.get("action")
        if action in ("temp_up", "temp_down"):
            try:
                target = float(state.attributes.get("temperature"))
                step = float(state.attributes.get("target_temp_step") or 1.0)
            except (TypeError, ValueError):
                return  # no target temperature (e.g. the unit is off)
            target = target + (step if action == "temp_up" else -step)
            await self._call("climate", "set_temperature", entity, {"temperature": target})
        elif action == "mode" and msg.get("value"):
            await self._call("climate", "set_hvac_mode", entity, {"hvac_mode": msg["value"]})
        elif action in _CLIMATE_SETTINGS and msg.get("value"):
            service, field, choices = _CLIMATE_SETTINGS[action]
            value = str(msg["value"])
            if value in [str(o) for o in (state.attributes.get(choices) or [])]:
                await self._call("climate", service, entity, {field: value})
        elif action == "power":
            features = int(state.attributes.get("supported_features") or 0)
            modes = [str(m) for m in (state.attributes.get("hvac_modes") or [])]
            if state.state != "off":
                self._climate_mode[entity] = state.state  # what to come back to
                if features & 128:  # ClimateEntityFeature.TURN_OFF
                    await self._call("climate", "turn_off", entity)
                elif "off" in modes:
                    await self._call("climate", "set_hvac_mode", entity, {"hvac_mode": "off"})
            elif features & 256:  # ClimateEntityFeature.TURN_ON
                await self._call("climate", "turn_on", entity)
            else:
                # No "on" of its own: back to the mode it was in, else the first one it has.
                last = self._climate_mode.get(entity)
                mode = last if last in modes else next((m for m in modes if m != "off"), None)
                if mode:
                    await self._call("climate", "set_hvac_mode", entity, {"hvac_mode": mode})

    async def _media(self, entity: str | None, action: str | None) -> None:
        if not entity:
            return
        if action == "mute":
            state = self.hass.states.get(entity)
            muted = bool(state and state.attributes.get("is_volume_muted"))
            await self._call("media_player", "volume_mute", entity, {"is_volume_muted": not muted})
            return
        service = {
            "volume_up": "volume_up",
            "volume_down": "volume_down",
            "play_pause": "media_play_pause",
            "next": "media_next_track",
            "previous": "media_previous_track",
        }.get(action or "")
        if service:
            await self._call("media_player", service, entity)

    async def _call(self, domain: str, service: str, entity_id: str | None, data: dict | None = None) -> None:
        if not entity_id:
            return
        payload = {"entity_id": entity_id, **(data or {})}
        try:
            await self.hass.services.async_call(domain, service, payload, blocking=False)
        except Exception as err:  # noqa: BLE001 - one bad entity must not break the remote
            _LOGGER.warning("AR Remote: %s.%s on %s failed: %s", domain, service, entity_id, err)
