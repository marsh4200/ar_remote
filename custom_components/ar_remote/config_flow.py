"""Config flow (find the remote) and options flow (the 'Composer')."""

from __future__ import annotations

import copy
import hashlib
import os
import shutil
import time
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    ActionSelector,
    ActionSelectorConfig,
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    FileSelector,
    FileSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import slugify

from .api import RemoteClient, RemoteError
from .cinema import DEFAULT_FIELD, DEFAULT_NAME, looks_like_card, parse_card, parse_lines, scenes_to_text
from .icon_library import ICON_LIBRARY
from .project import OFF_MODES, off_mode, parse_ir_lines, room_off_plan
from .const import (
    ACTION_DOMAINS,
    end_runs,
    COMMAND_SETS,
    CONF_ADB_PORT,
    CONF_HOST,
    CONF_PORT,
    CONF_PROJECT,
    CONF_WEBHOOK_ID,
    DEFAULT_ADB_PORT,
    DEFAULT_PORT,
    DEVICE_DOMAINS,
    DOMAIN,
    KEY_MODES,
    KINDS,
    MEDIA_KEYS,
    MEDIA_DIR,
    MEDIA_URL,
    HOME_ICONS,
    HOME_STYLES,
    ICON_SETS,
    LOOKS,
    BACKGROUNDS,
    PRESS_DOMAINS,
    SWITCH_MODES,
    SLOTS_COLOR,
    SLOTS_CUSTOM,
)


def _any(multiple: bool = False) -> EntitySelector:
    """Any entity at all: an automation, an IR button, a plug, a script …"""
    return EntitySelector(EntitySelectorConfig(multiple=multiple))


def _ent(domain: str | list[str], multiple: bool = False) -> EntitySelector:
    return EntitySelector(EntitySelectorConfig(domain=domain, multiple=multiple))


def _select(
    options: list[SelectOptionDict] | list[str], dropdown: bool = True, key: str | None = None
) -> SelectSelector:
    config = SelectSelectorConfig(
        options=options,
        mode=SelectSelectorMode.DROPDOWN if dropdown else SelectSelectorMode.LIST,
    )
    if key:
        config["translation_key"] = key
    return SelectSelector(config)


NO_ICON = "none"


def _icon_select(empty_label: str) -> SelectSelector:
    """The built-in icon library as a dropdown, grouped by name ("Watch · TV")."""
    options = [SelectOptionDict(value=NO_ICON, label=empty_label)] + [
        SelectOptionDict(value=name, label=f"{meta['group']} · {meta['label']}")
        for name, meta in ICON_LIBRARY.items()
    ]
    return _select(options)


def _icon_of(value: Any) -> str:
    """The library name in a stored "icon:<name>" value, else none."""
    if isinstance(value, str) and value.startswith("icon:") and value[5:] in ICON_LIBRARY:
        return value[5:]
    return NO_ICON


def _url_of(value: Any) -> str | None:
    """A stored value that is an image address (not a built-in icon)."""
    return value if isinstance(value, str) and value and not value.startswith("icon:") else None


def _opt(key: str, current: dict, default: Any = None):
    """vol.Optional that pre-fills from the item being edited."""
    value = current.get(key, default)
    if value in (None, "", []):
        return vol.Optional(key)
    return vol.Optional(key, description={"suggested_value": value})


def _pre(key: str, value: Any):
    """A box inside a section, filled in but never "required": Home Assistant
    can leave a section's own defaults out, and then won't let you submit."""
    return vol.Optional(key, description={"suggested_value": value})


def _pickup(value: str | None) -> str:
    """'always' from 2.1 is now plain 'auto'."""
    return value if value in ("auto", "saver", "off") else "auto"


def _devices(act: dict) -> list[dict]:
    """The activity's 'Also turn on' list: [{"entity": ..., "source": ... | None}]."""
    return [d for d in act.get("devices") or [] if isinstance(d, dict) and d.get("entity")]


# What Room Off / "turn off when the activity starts" can switch off.
OFF_PICK_DOMAINS = [
    "light", "switch", "media_player", "fan", "input_boolean", "climate",
    "remote", "siren", "humidifier",
    # pressed, e.g. an IR "projector off" button
    "button", "input_button", "script", "scene",
]


# Real buttons (not scripts / switches): these get "check sensor first".
BUTTON_DOMAINS = ["button", "input_button"]

# What can switch a device off: an IR/RF "off" button, a script, or a plug / relay.
OFF_COMMAND_DOMAINS = [
    "button", "input_button", "script", "scene", "switch", "light", "remote",
    "input_boolean", "media_player",
]

# A colour / custom key can run something or toggle a device directly.
SLOT_DOMAINS = [
    "script", "scene", "button", "input_button", "automation",
    "light", "switch", "fan", "input_boolean", "cover", "media_player",
]


# Activity step sequences (start / switched off).
STEP_COUNT = 8
DO_OPTIONS = ["on", "off", "dim", "toggle", "press"]
STEP_LABELS = {"entities": "devices", "do": "do", "level": "level (%)", "wait": "then wait (s)"}
# Off steps only: when each one runs (Room Off, switching to another activity).
END_LABELS = {"on_room_off": "run at Room Off", "on_change": "run when switching activity"}


try:  # form sections (Home Assistant 2024.8+): one box per step
    from homeassistant.data_entry_flow import section
except ImportError:  # pragma: no cover - older Home Assistant: flat fields
    section = None


def _timed(items: Any) -> list[dict]:
    """A stored per-device timer list, junk dropped."""
    if not isinstance(items, list):
        return []
    return [d for d in items if isinstance(d, dict) and isinstance(d.get("entity"), str)]


def _number(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def pin_hash(pin: str) -> str:
    """What the remote checks: sha256("ar_remote:" + PIN). The PIN itself isn't stored."""
    return hashlib.sha256(f"ar_remote:{pin}".encode()).hexdigest()


def _upload() -> FileSelector:
    return FileSelector(FileSelectorConfig(accept="image/png,image/jpeg,image/webp,image/gif"))


def _save_upload(hass, file_id: str, stem: str) -> str:
    """Move an uploaded image into <config>/ar_remote_media and return its URL."""
    from homeassistant.components.file_upload import process_uploaded_file

    folder = hass.config.path(MEDIA_DIR)
    os.makedirs(folder, exist_ok=True)
    with process_uploaded_file(hass, file_id) as src:
        ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif") else ".png"
        name = f"{slugify(stem) or 'logo'}{ext}"
        shutil.copyfile(src, os.path.join(folder, name))
    return f"{MEDIA_URL}/{name}"


def _unique_id(name: str, taken: set[str]) -> str:
    base = slugify(name) or "item"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


class ArRemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a remote by IP. The app doesn't have to be installed yet."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            client = RemoteClient(async_get_clientsession(self.hass), host, user_input[CONF_PORT])
            try:
                await client.info()
            except RemoteError:
                pass  # App not installed yet: the Install button flashes it over ADB.
            return self.async_create_entry(
                title=f"AR Remote ({host})",
                data={
                    CONF_HOST: host,
                    CONF_PORT: user_input[CONF_PORT],
                    CONF_ADB_PORT: user_input[CONF_ADB_PORT],
                    CONF_WEBHOOK_ID: webhook.async_generate_id(),
                },
                options={CONF_PROJECT: {"rooms": []}},
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
                vol.Required(CONF_ADB_PORT, default=DEFAULT_ADB_PORT): int,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ArRemoteComposer()


class ArRemoteComposer(OptionsFlow):
    """Rooms → activities → buttons, then Save & Program."""

    def __init__(self) -> None:
        self._project: dict | None = None
        self._room_id: str | None = None
        self._act_id: str | None = None
        self._device_keys: dict[str, str] = {}
        self._timer_keys: dict[str, tuple[str, str]] = {}
        self._off_keys: dict[str, str] = {}
        # Also-turn-on buttons: form field -> (button, "sensor" | "when")
        self._skip_keys: dict[str, tuple[str, str]] = {}
        self._ir_device: str | None = None
        self._name_keys: dict[str, str] = {}
        # Editing from the activity's overview page: each page goes back to it.
        self._overview = False

    # ----------------------------------------------------------------- helpers

    @property
    def project(self) -> dict:
        if self._project is None:
            self._project = copy.deepcopy(
                self.config_entry.options.get(CONF_PROJECT) or {"rooms": []}
            )
        return self._project

    @property
    def rooms(self) -> list[dict]:
        return self.project.setdefault("rooms", [])

    def _room(self, room_id: str | None) -> dict | None:
        return next((r for r in self.rooms if r["id"] == room_id), None)

    def _activity(self, room_id: str | None, act_id: str | None) -> dict | None:
        room = self._room(room_id)
        if room is None:
            return None
        return next((a for a in room.get("activities", []) if a["id"] == act_id), None)

    def _room_options(self) -> list[SelectOptionDict]:
        return [SelectOptionDict(value=r["id"], label=r["name"]) for r in self.rooms]

    def _activity_options(self) -> list[SelectOptionDict]:
        return [
            SelectOptionDict(value=f"{r['id']}/{a['id']}", label=f"{r['name']} — {a['name']}")
            for r in self.rooms
            for a in r.get("activities", [])
        ]

    def _summary(self) -> str:
        if not self.rooms:
            return "No rooms yet — start with **Add a room**."
        lines = []
        for room in self.rooms:
            acts = ", ".join(a["name"] for a in room.get("activities", [])) or "no activities"
            lines.append(f"**{room['name']}** — {acts} · {len(room.get('lights', []))} lights")
        return "\n".join(lines)

    # -------------------------------------------------------------------- menu

    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._overview = False
        menu = ["add_room"]
        if self.rooms:
            menu += ["pick_room", "cinema", "add_activity"]
        if self._activity_options():
            menu += ["pick_activity", "copy_activity"]
        if self.rooms:
            menu += ["pick_delete"]
        menu += ["ir_devices", "home_icons", "remote_settings", "save"]
        return self.async_show_menu(
            step_id="init",
            menu_options=menu,
            description_placeholders={"summary": self._summary()},
        )

    async def async_step_save(self, user_input: dict | None = None) -> ConfigFlowResult:
        return self.async_create_entry(data={CONF_PROJECT: self.project})

    # ------------------------------------------------------------- IR devices

    @property
    def ir_library(self) -> dict[str, dict[str, str]]:
        return self.project.setdefault("ir", {})

    async def async_step_ir_devices(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Pick an IR device to edit, or name a new one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            picked = user_input.get("device") or "__new__"
            if picked == "__new__":
                name = (user_input.get("new_name") or "").strip()
                if not name:
                    errors["new_name"] = "ir_name_needed"
                else:
                    self._ir_device = name
                    return await self.async_step_ir_edit()
            else:
                self._ir_device = picked
                return await self.async_step_ir_edit()
        options = [SelectOptionDict(value=n, label=f"{n} ({len(c)} codes)") for n, c in self.ir_library.items()]
        options.append(SelectOptionDict(value="__new__", label="➕ New IR device"))
        schema = vol.Schema(
            {
                vol.Required("device", default=options[0]["value"]): _select(options),
                vol.Optional("new_name"): TextSelector(),
            }
        )
        return self.async_show_form(step_id="ir_devices", data_schema=schema, errors=errors)

    async def async_step_ir_edit(self, user_input: dict | None = None) -> ConfigFlowResult:
        """One code per line: name: code. Empty = delete the device."""
        name = self._ir_device or ""
        errors: dict[str, str] = {}
        placeholders = {"device": name, "bad": ""}
        if user_input is not None:
            text = user_input.get("codes") or ""
            codes, bad = parse_ir_lines(text)
            new_name = (user_input.get("name") or name).strip() or name
            if bad:
                errors["codes"] = "ir_bad_lines"
                placeholders["bad"] = ", ".join(bad[:3])
            else:
                self.ir_library.pop(name, None)
                if codes:
                    self.ir_library[new_name] = codes
                if new_name != name:
                    for room in self.rooms:
                        for act in room.get("activities", []):
                            if act.get("ir_device") == name:
                                act["ir_device"] = new_name if codes else None
                return await self.async_step_init()
        current = self.ir_library.get(name) or {}
        text = "\n".join(f"{k}: {v}" for k, v in current.items())
        schema = vol.Schema(
            {
                vol.Required("name", default=name): TextSelector(),
                vol.Optional("codes", description={"suggested_value": text} if text else None): TextSelector(
                    TextSelectorConfig(multiline=True)
                ),
            }
        )
        return self.async_show_form(
            step_id="ir_edit", data_schema=schema, errors=errors, description_placeholders=placeholders
        )

    # ---------------------------------------------------------- remote itself

    async def async_step_remote_settings(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Logo, charging screen and wake on pick-up."""
        dev = self.project.setdefault("device", {})
        if user_input is not None:
            pin = "".join(ch for ch in str(user_input.get("installer_pin") or "") if ch.isdigit())
            if pin and not user_input.get("clear_pin") and not 4 <= len(pin) <= 8:
                return self.async_show_form(
                    step_id="remote_settings",
                    data_schema=self._remote_settings_schema(dev),
                    errors={"installer_pin": "pin_length"},
                )
            if user_input.get("logo_upload"):
                user_input["logo"] = await self.hass.async_add_executor_job(
                    _save_upload, self.hass, user_input["logo_upload"], "remote_logo"
                )
            logo = (user_input.get("logo") or "").strip()
            dev["logo"] = logo or None
            dev["logo_rev"] = int(time.time()) if logo else None  # re-download on every Submit
            dev["splash_seconds"] = int(user_input.get("splash_seconds", 2))
            dev["charging_screen"] = bool(user_input.get("charging_screen", True))
            dev["pickup"] = user_input.get("pickup", "auto")
            dev["pickup_sensitivity"] = user_input.get("pickup_sensitivity", "normal")
            if user_input.get("clear_pin"):
                dev["pin_hash"] = None
            elif pin:
                dev["pin_hash"] = pin_hash(pin)
            keys = dev.setdefault("keys", {})
            for key, default in MEDIA_KEYS.items():
                mode = user_input.get(f"key_{key}", default)
                keys[key] = {
                    "mode": mode if mode in KEY_MODES else default,
                    "action": user_input.get(f"key_{key}_action") or None,
                }
            dev["clock"] = user_input.get("clock", "charging")
            dev["clock_after"] = int(user_input.get("clock_after", 30))
            dev["clock_for"] = int(_number(user_input.get("clock_for"), 0))
            # Clock hands centre: both empty = automatic.
            cx, cy = user_input.get("clock_x"), user_input.get("clock_y")
            dev["clock_x"], dev["clock_y"] = (float(cx), float(cy)) if cx is not None and cy is not None else (None, None)
            return await self.async_step_init()
        return self.async_show_form(step_id="remote_settings", data_schema=self._remote_settings_schema(dev))

    def _remote_settings_schema(self, dev: dict) -> vol.Schema:
        return vol.Schema(
            {
                vol.Optional("installer_pin"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional("clear_pin", default=False): BooleanSelector(),
                vol.Optional("logo_upload"): _upload(),
                _opt("logo", dev): TextSelector(),
                vol.Required("splash_seconds", default=dev.get("splash_seconds", 2)): NumberSelector(
                    NumberSelectorConfig(min=0, max=10, step=1, mode=NumberSelectorMode.SLIDER, unit_of_measurement="s")
                ),
                vol.Required("charging_screen", default=dev.get("charging_screen", True)): BooleanSelector(),
                vol.Required("clock", default=dev.get("clock", "charging")): _select(
                    ["charging", "always", "off"], dropdown=False, key="clock"
                ),
                vol.Required("clock_after", default=dev.get("clock_after", 30)): NumberSelector(
                    NumberSelectorConfig(min=10, max=600, step=10, mode=NumberSelectorMode.BOX, unit_of_measurement="s")
                ),
                vol.Required("clock_for", default=str(int(_number(dev.get("clock_for"), 0)))): _select(
                    ["15", "30", "60", "300", "0"], key="clock_for"
                ),
                _opt("clock_x", dev): NumberSelector(
                    NumberSelectorConfig(min=0, max=100, step=0.5, mode=NumberSelectorMode.SLIDER, unit_of_measurement="%")
                ),
                _opt("clock_y", dev): NumberSelector(
                    NumberSelectorConfig(min=0, max=100, step=0.5, mode=NumberSelectorMode.SLIDER, unit_of_measurement="%")
                ),
                vol.Required("pickup", default=_pickup(dev.get("pickup"))): _select(
                    ["auto", "saver", "off"], dropdown=False, key="pickup"
                ),
                vol.Required("pickup_sensitivity", default=dev.get("pickup_sensitivity", "normal")): _select(
                    ["low", "normal", "high"], dropdown=False, key="pickup_sensitivity"
                ),
                **self._key_fields(dev),
            }
        )

    @staticmethod
    def _key_fields(dev: dict) -> dict:
        """What ⏪ ⏵ ⏹ ⏩ do (light / curtain / music / aircon icons on the Astrion)."""
        fields: dict = {}
        keys = dev.get("keys") if isinstance(dev.get("keys"), dict) else {}
        for key, default in MEDIA_KEYS.items():
            cfg = keys.get(key) if isinstance(keys.get(key), dict) else {}
            mode = cfg.get("mode") if cfg.get("mode") in KEY_MODES else default
            fields[vol.Required(f"key_{key}", default=mode)] = _select(KEY_MODES, key="key_mode")
            fields[_opt(f"key_{key}_action", {f"key_{key}_action": cfg.get("action")})] = _ent(ACTION_DOMAINS)
        return fields

    # ------------------------------------------------------------------- rooms

    # Room Off boxes on the room page: field -> box (a form section).
    ROOM_OFF_SECTIONS = {
        "off_ask": "room_off",
        "off_extra": "turns_off",
        "off_action": "turns_off",
        "off_lights_mode": "your_choice",
        "off_climate_mode": "your_choice",
        "off_choice_off": "your_choice",
        "off_choice_on": "your_choice",
        "off_delayed": "stays_on",
        "off_delay_minutes": "stays_on",
        "off_never": "never_touched",
    }

    def _room_schema(self, room: dict) -> vol.Schema:
        fields: dict = {
            vol.Required("name", default=room.get("name", "")): TextSelector(),
            _opt("lights", room, []): _ent(["light", "switch", "input_boolean", "fan"], multiple=True),
            _opt("scenes", room, []): _ent(["scene", "script"], multiple=True),
            _opt("climate", room): _ent("climate"),
            _opt("covers", room, []): _ent("cover", multiple=True),
            _opt("favourites", room, []): _ent(ACTION_DOMAINS, multiple=True),
            _opt("temperature", room): _ent("sensor"),
        }
        off: dict[str, dict] = {
            "room_off": {
                _pre("off_ask", bool(room.get("off_ask", True))): BooleanSelector(),
            },
            "turns_off": {
                _opt("off_extra", room, []): _any(multiple=True),
                _opt("off_action", room): _ent(ACTION_DOMAINS),
            },
            "your_choice": {
                _pre("off_lights_mode", off_mode(room, "lights")): _select(OFF_MODES, key="off_mode"),
                _pre("off_climate_mode", off_mode(room, "climate")): _select(OFF_MODES, key="off_mode"),
                _opt("off_choice_off", room, []): _any(multiple=True),
                _opt("off_choice_on", room, []): _any(multiple=True),
            },
            "stays_on": {
                _opt("off_delayed", {"off_delayed": [d["entity"] for d in _timed(room.get("off_delayed"))]}, []): _any(multiple=True),
                _pre("off_delay_minutes", _number(room.get("off_delay_minutes"), 10)): NumberSelector(
                    NumberSelectorConfig(min=0.5, max=720, step=0.5, mode=NumberSelectorMode.BOX, unit_of_measurement="min")
                ),
            },
            "never_touched": {
                _opt("off_never", room, []): _any(multiple=True),
            },
        }
        for name, inner in off.items():
            if section is not None:
                fields[vol.Optional(name)] = section(vol.Schema(inner), {"collapsed": False})
            else:
                fields.update(inner)
        return vol.Schema(fields)

    @classmethod
    def _flat(cls, data: dict) -> dict:
        """The room page's boxes (form sections) folded back into one dict."""
        out = {k: v for k, v in data.items() if not isinstance(v, dict)}
        for value in data.values():
            if isinstance(value, dict):
                out.update(value)
        return out

    def _apply_room(self, room: dict, data: dict) -> None:
        data = self._flat(data)
        room["name"] = (data.get("name") or "").strip() or room.get("name") or "Room"
        for key in ("lights", "scenes", "covers", "favourites", "off_extra", "off_choice_off", "off_choice_on", "off_never"):
            room[key] = list(data.get(key) or [])
        for key in ("climate", "temperature", "off_action"):
            room[key] = data.get(key) or None
        names = room.get("light_names") if isinstance(room.get("light_names"), dict) else {}
        room["light_names"] = {e: n for e, n in names.items() if e in room["lights"]}
        room["off_ask"] = bool(data.get("off_ask", True))
        for what in ("lights", "climate"):
            mode = data.get(f"off_{what}_mode")
            if mode not in OFF_MODES:  # an older form: the plain on/off box
                legacy = data.get(f"off_{what}")
                mode = off_mode({f"off_{what}": legacy if legacy is not None else what == "lights"}, what)
            room[f"off_{what}_mode"] = mode
            room[f"off_{what}"] = mode != "never"  # older apps / readers
        # The minutes box on this page is the time for every keep-running device;
        # a device given its own time on the next page keeps it.
        old_default = _number(room.get("off_delay_minutes"), 10)
        default = max(0.5, _number(data.get("off_delay_minutes"), old_default))
        room["off_delay_minutes"] = default
        minutes = {d["entity"]: _number(d.get("minutes"), old_default) for d in _timed(room.get("off_delayed"))}
        room["off_delayed"] = [
            {"entity": eid, "minutes": minutes[eid] if eid in minutes and minutes[eid] != old_default else default}
            for eid in dict.fromkeys(data.get("off_delayed") or [])
            if eid
        ]

    def _room_plan(self, room: dict) -> str:
        """The room's Room Off in four lines, for the top of the room page."""
        if not room:
            return "Fill in the room, then Submit — this summary shows what Room Off will do."
        plan = room_off_plan(room)
        lights = set(room.get("lights") or [])

        def names(ents) -> str:
            ents = set(ents)
            out = []
            if lights and lights <= ents:
                out.append("all lights")
                ents -= lights
            out += sorted(self._name_of(e) for e in ents)
            return ", ".join(out) or "—"

        choice = []
        for c in plan["choices"]:
            label = "Lights" if c["id"] == "lights" else "Aircon" if c["id"] == "climate" else self._name_of(c["id"])
            choice.append(f"{label} ({'off' if c['default_off'] else 'left on'} by default)")
        stays = [f"{self._name_of(e)} {m:g} min" for e, m in plan["delayed"].items()]
        return (
            f"🔴 **Turns off:** {names((plan['plain'] | plan['listed']) - set(plan['delayed']))}\n"
            f"🟠 **Your choice:** {', '.join(choice) or '—'}\n"
            f"🔵 **Stays on for a bit:** {', '.join(stays) or '—'}\n"
            f"🟢 **Never touched:** {names(plan['never']) if plan['never'] else '—'}"
        )

    async def async_step_add_room(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            room = {"id": _unique_id(user_input["name"], {r["id"] for r in self.rooms}), "activities": []}
            self._apply_room(room, user_input)
            self.rooms.append(room)
            self._room_id = room["id"]
            return await self.async_step_light_names()
        return self.async_show_form(
            step_id="add_room", data_schema=self._room_schema({}),
            description_placeholders={"plan": self._room_plan({})},
        )

    async def async_step_pick_room(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._room_id = user_input["room"]
            return await self.async_step_edit_room()
        return self.async_show_form(
            step_id="pick_room",
            data_schema=vol.Schema({vol.Required("room"): _select(self._room_options())}),
        )

    async def async_step_edit_room(self, user_input: dict | None = None) -> ConfigFlowResult:
        room = self._room(self._room_id)
        if room is None:
            return await self.async_step_init()
        if user_input is not None:
            self._apply_room(room, user_input)
            return await self.async_step_light_names()
        return self.async_show_form(
            step_id="edit_room",
            data_schema=self._room_schema(room),
            description_placeholders={"room": room["name"], "plan": self._room_plan(room)},
        )

    async def async_step_light_names(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Optional name on the remote for each light; empty = Home Assistant's name."""
        room = self._room(self._room_id)
        if room is None:
            return await self.async_step_init()
        lights = list(room.get("lights") or [])
        if not lights:
            return await self.async_step_room_timers()
        if user_input is not None:
            names: dict[str, str] = {}
            for key, eid in self._name_keys.items():
                value = str(user_input.get(key) or "").strip()
                if value and value != self._name_of(eid):
                    names[eid] = value
            room["light_names"] = names
            return await self.async_step_room_timers()

        self._name_keys = {}
        for eid in lights:
            key = self._name_of(eid)
            if key in self._name_keys:
                key = f"{key} ({eid})"
            self._name_keys[key] = eid
        current = room.get("light_names") if isinstance(room.get("light_names"), dict) else {}
        fields = {
            (
                vol.Optional(key, description={"suggested_value": current[eid]})
                if current.get(eid) else vol.Optional(key)
            ): TextSelector()
            for key, eid in self._name_keys.items()
        }
        return self.async_show_form(
            step_id="light_names",
            data_schema=vol.Schema(fields),
            description_placeholders={"room": room["name"]},
        )

    def _timer_field_keys(self, groups: list[tuple[str, str, list[str]]]) -> dict[str, tuple[str, str]]:
        """Form field name -> (list, entity). The field name is its label: '<device> — <what>'."""
        keys: dict[str, tuple[str, str]] = {}
        for group, what, entities in groups:
            for eid in entities:
                key = f"{self._name_of(eid)} — {what}"
                if key in keys:
                    key = f"{self._name_of(eid)} ({eid}) — {what}"
                keys[key] = (group, eid)
        return keys

    async def async_step_room_timers(self, user_input: dict | None = None) -> ConfigFlowResult:
        """How long each 'keep running after Room Off' device stays on."""
        room = self._room(self._room_id)
        if room is None:
            return await self.async_step_init()
        delayed = _timed(room.get("off_delayed"))
        if not delayed:
            return await self.async_step_init()
        if user_input is not None:
            minutes = {eid: user_input.get(key) for key, (_g, eid) in self._timer_keys.items()}
            for item in delayed:
                item["minutes"] = max(0.5, _number(minutes.get(item["entity"]), item.get("minutes") or 10))
            room["off_delayed"] = delayed
            return await self.async_step_init()

        self._timer_keys = self._timer_field_keys(
            [("off_delayed", "minutes after Room Off", [d["entity"] for d in delayed])]
        )
        current = {d["entity"]: _number(d.get("minutes"), 10) for d in delayed}
        fields = {
            vol.Required(key, default=current.get(eid, 10)): NumberSelector(
                NumberSelectorConfig(min=0.5, max=720, step=0.5, mode=NumberSelectorMode.BOX, unit_of_measurement="min")
            )
            for key, (_g, eid) in self._timer_keys.items()
        }
        return self.async_show_form(
            step_id="room_timers",
            data_schema=vol.Schema(fields),
            description_placeholders={"room": room["name"]},
        )

    # --------------------------------------------------------- cinema lighting

    async def async_step_cinema(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Which room's cinema lighting (skipped when there is only one room)."""
        if user_input is not None and "room" in user_input:
            self._room_id = user_input["room"]
            return await self.async_step_cinema_scenes()
        if len(self.rooms) == 1:
            self._room_id = self.rooms[0]["id"]
            return await self.async_step_cinema_scenes()
        return self.async_show_form(
            step_id="cinema",
            data_schema=vol.Schema({vol.Required("room", default=self.rooms[0]["id"]): _select(self._room_options())}),
        )

    async def async_step_cinema_scenes(self, user_input: dict | None = None) -> ConfigFlowResult:
        """The script and its scenes: one per line, or a pasted dashboard card."""
        return await self._cinema_page("cinema_scenes", user_input)

    async def async_step_cinema_check(self, user_input: dict | None = None) -> ConfigFlowResult:
        """The same page again, filled in from the pasted card, to look over."""
        return await self._cinema_page("cinema_check", user_input)

    async def _cinema_page(self, step_id: str, user_input: dict | None) -> ConfigFlowResult:
        room = self._room(self._room_id)
        if room is None:
            return await self.async_step_init()
        stored = room.get("cinema") if isinstance(room.get("cinema"), dict) else {}
        values = {**stored, "scenes": scenes_to_text(stored.get("scenes"))}
        errors: dict[str, str] = {}
        bad: list[str] = []
        if user_input is not None:
            text = (user_input.get("scenes") or "").strip()
            values = {**user_input, "scenes": text}
            if not text:
                room.pop("cinema", None)
                return await self.async_step_init()
            if looks_like_card(text):
                card = parse_card(text)
                if card is not None:
                    values.update(card, scenes=scenes_to_text(card["scenes"]))
                    return self._cinema_form("cinema_check", room, values)
                errors["scenes"] = "cinema_bad_card"
            else:
                scenes, bad = parse_lines(text)
                if bad:
                    errors["scenes"] = "cinema_bad_lines"
                elif not user_input.get("script"):
                    errors["script"] = "cinema_script_needed"
                else:
                    room["cinema"] = {
                        "name": (user_input.get("name") or "").strip() or DEFAULT_NAME,
                        "script": user_input["script"],
                        "field": (user_input.get("field") or "").strip() or DEFAULT_FIELD,
                        "scenes": scenes,
                    }
                    return await self.async_step_init()
        return self._cinema_form(step_id, room, values, errors, bad)

    def _cinema_form(
        self, step_id: str, room: dict, values: dict, errors: dict | None = None, bad: list[str] | None = None
    ) -> ConfigFlowResult:
        schema = vol.Schema(
            {
                _opt("scenes", values): TextSelector(TextSelectorConfig(multiline=True)),
                _opt("script", values): _ent("script"),
                _opt("field", values, DEFAULT_FIELD): TextSelector(),
                _opt("name", values, DEFAULT_NAME): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id=step_id, data_schema=schema, errors=errors or {},
            description_placeholders={
                "room": room["name"],
                "bad": " · ".join((bad or [])[:3]),
                "icons": ", ".join(n for n, m in ICON_LIBRARY.items() if m["group"].endswith("Scenes")),
            },
        )

    # -------------------------------------------------------------- activities

    def _activity_schema(self, act: dict, with_room: bool) -> vol.Schema:
        fields: dict = {}
        if with_room:
            fields[vol.Required("room", default=self.rooms[0]["id"])] = _select(self._room_options())
        fields.update(
            {
                vol.Required("name", default=act.get("name", "")): TextSelector(),
                vol.Required("kind", default=act.get("kind", "watch")): _select(KINDS, dropdown=False, key="kind"),
                vol.Required("switch_mode", default=act.get("switch_mode") if act.get("switch_mode") in SWITCH_MODES else "sources"): _select(
                    SWITCH_MODES, dropdown=False, key="switch_mode"
                ),
                vol.Required("icon", default=_icon_of(act.get("logo"))): _icon_select("— none: use the logo below —"),
                vol.Optional("logo_upload"): _upload(),
                _opt("logo", {"logo": _url_of(act.get("logo"))}): TextSelector(),
                _opt("source", act): _ent("media_player"),
                vol.Required("source_power", default=act.get("source_power", True) is not False): BooleanSelector(),
                _opt("volume", act): _ent("media_player"),
                vol.Required("volume_power", default=act.get("volume_power", True) is not False): BooleanSelector(),
                _opt("dpad", act): _ent("remote"),
                vol.Required("command_set", default=act.get("command_set", "apple_tv")): _select(
                    list(COMMAND_SETS)
                ),
                **(
                    {_opt("ir_device", act): _select(list(self.ir_library))}
                    if self.ir_library else {}
                ),
                _opt("devices", {"devices": [d["entity"] for d in _devices(act)]}, []): _ent(
                    DEVICE_DOMAINS + PRESS_DOMAINS, multiple=True
                ),
                **self._button_skip_fields(act),
                _opt("now_playing", act): _ent("media_player"),
                _opt("power_on", act): _ent(ACTION_DOMAINS),
            }
        )
        return vol.Schema(fields)

    def _button_skip_fields(self, act: dict) -> dict:
        """Under Also turn on, for each button picked: a sensor to check first
        and a toggle for which state of it stops the press."""
        self._skip_keys = {}
        fields: dict = {}
        legacy = act.get("devices_skip_if_on")  # 3.0.1: one sensor for all
        for dev in _devices(act):
            eid = dev["entity"]
            if eid.split(".", 1)[0] not in BUTTON_DOMAINS:
                continue
            name = self._name_of(eid)
            if any(k.startswith(f"{name} — ") for k in self._skip_keys):
                name = f"{name} ({eid})"
            sensor_key = f"{name} — check sensor first (optional)"
            when_key = f"{name} — don't press if the sensor is on (switch off: if it's off)"
            sensor = dev["skip_sensor"] if "skip_sensor" in dev else (dev.get("skip_if_on") or legacy)
            fields[_opt(sensor_key, {sensor_key: sensor})] = _any()
            fields[vol.Required(when_key, default=dev.get("skip_when", "on") != "off")] = BooleanSelector()
            self._skip_keys[sensor_key] = (eid, "sensor")
            self._skip_keys[when_key] = (eid, "when")
        return fields

    def _new_buttons(self, act: dict) -> bool:
        """A button was just picked whose sensor boxes haven't been shown yet."""
        shown = {eid for eid, _ in self._skip_keys.values()}
        return any(
            d["entity"].split(".", 1)[0] in BUTTON_DOMAINS and d["entity"] not in shown
            for d in _devices(act)
        )

    def _apply_activity(self, act: dict, data: dict) -> None:
        act["name"] = data["name"].strip()
        act["kind"] = data.get("kind", "watch")
        act["switch_mode"] = data.get("switch_mode") if data.get("switch_mode") in SWITCH_MODES else "sources"
        act["command_set"] = data.get("command_set", "apple_tv")
        # Your own logo (uploaded or typed) wins over a built-in icon.
        logo = (data.get("logo") or "").strip() or None
        if logo is None and data.get("icon") in ICON_LIBRARY:
            logo = f"icon:{data['icon']}"
        if logo != act.get("logo") or data.get("logo_upload") or (logo and not act.get("logo_rev")):
            act["logo_rev"] = int(time.time()) if logo else None
        act["logo"] = logo
        if self.ir_library:
            device = data.get("ir_device")
            act["ir_device"] = device if device in self.ir_library else None
        act["source_power"] = data.get("source_power", True) is not False
        act["volume_power"] = data.get("volume_power", True) is not False
        for key in ("source", "volume", "dpad", "power_on", "now_playing"):
            value = data.get(key)
            act[key] = value.strip() if isinstance(value, str) and value.strip() else None
        # Extra devices: keep the input already chosen for any device still listed.
        # The source and volume device are handled by their own fields.
        chosen = {d["entity"]: d for d in _devices(act)}
        skip = {act.get("source"), act.get("volume")}
        devices: list[dict] = []
        for eid in data.get("devices") or []:
            if eid and eid not in skip and all(d["entity"] != eid for d in devices):
                prev = chosen.get(eid) or {}
                devices.append({"entity": eid, "source": prev.get("source"), "off": prev.get("off")})
                for key in ("skip_sensor", "skip_when", "skip_if_on"):
                    if key in prev:
                        devices[-1][key] = prev[key]
        act["devices"] = devices
        by_eid = {d["entity"]: d for d in devices}
        for key, (eid, what) in self._skip_keys.items():
            dev = by_eid.get(eid)
            if dev is None:
                continue
            if what == "sensor":
                value = data.get(key)
                if isinstance(value, list):
                    value = value[0] if value else None
                dev["skip_sensor"] = value.strip() if isinstance(value, str) and "." in value and value.strip() != eid else None
                dev.pop("skip_if_on", None)
            else:
                dev["skip_when"] = "on" if data.get(key, True) is not False else "off"
        act.setdefault("slots", {})

    async def _take_upload(self, user_input: dict, stem: str) -> None:
        """An uploaded logo wins over the typed address."""
        if user_input.get("logo_upload"):
            user_input["logo"] = await self.hass.async_add_executor_job(
                _save_upload, self.hass, user_input["logo_upload"], stem
            )

    async def async_step_add_activity(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            room = self._room(user_input["room"])
            if room is None:
                return await self.async_step_init()
            acts = room.setdefault("activities", [])
            act = {"id": _unique_id(user_input["name"], {a["id"] for a in acts})}
            await self._take_upload(user_input, f"{room['id']}_{act['id']}")
            self._apply_activity(act, user_input)
            acts.append(act)
            self._room_id, self._act_id = room["id"], act["id"]
            if self._new_buttons(act):
                return self._show_edit_activity(act)
            return await self.async_step_sources()
        self._skip_keys = {}
        return self.async_show_form(
            step_id="add_activity", data_schema=self._activity_schema({}, with_room=True)
        )

    async def async_step_pick_activity(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._room_id, self._act_id = user_input["activity"].split("/", 1)
            return await self.async_step_activity_menu()
        return self.async_show_form(
            step_id="pick_activity",
            data_schema=vol.Schema({vol.Required("activity"): _select(self._activity_options())}),
        )

    async def async_step_copy_activity(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Duplicate an activity (devices, inputs, steps, buttons) — e.g. Netflix → Prime."""
        if user_input is not None:
            room_id, act_id = user_input["activity"].split("/", 1)
            source = self._activity(room_id, act_id)
            target = self._room(user_input.get("room") or room_id)
            if source is None or target is None:
                return await self.async_step_init()
            acts = target.setdefault("activities", [])
            copy_ = copy.deepcopy(source)
            copy_["name"] = user_input["name"].strip()
            copy_["id"] = _unique_id(copy_["name"], {a["id"] for a in acts})
            copy_["logo"] = None
            copy_["logo_rev"] = None
            acts.append(copy_)
            self._room_id, self._act_id = target["id"], copy_["id"]
            return await self.async_step_activity_menu()
        return self.async_show_form(
            step_id="copy_activity",
            data_schema=vol.Schema(
                {
                    vol.Required("activity"): _select(self._activity_options()),
                    vol.Required("name"): TextSelector(),
                    vol.Optional("room"): _select(self._room_options()),
                }
            ),
        )

    async def async_step_edit_activity(self, user_input: dict | None = None) -> ConfigFlowResult:
        act = self._activity(self._room_id, self._act_id)
        if act is None:
            return await self.async_step_init()
        if user_input is not None:
            await self._take_upload(user_input, f"{self._room_id}_{act['id']}")
            self._apply_activity(act, user_input)
            if self._new_buttons(act):
                return self._show_edit_activity(act)
            return await self._after("sources")
        return self._show_edit_activity(act)

    def _show_edit_activity(self, act: dict) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="edit_activity",
            data_schema=self._activity_schema(act, with_room=False),
            description_placeholders={"activity": act["name"]},
        )

    async def _after(self, step: str) -> ConfigFlowResult:
        """Next page: the activity's overview when editing from it, else the next step."""
        if self._overview:
            return await self.async_step_activity_menu()
        return await getattr(self, f"async_step_{step}")()

    async def async_step_activity_menu(self, user_input: dict | None = None) -> ConfigFlowResult:
        """One activity at a glance: what turns on, which sources, the scene — then edit any part."""
        act = self._activity(self._room_id, self._act_id)
        room = self._room(self._room_id)
        if act is None or room is None:
            return await self.async_step_init()
        self._overview = True
        return self.async_show_menu(
            step_id="activity_menu",
            menu_options=["edit_activity", "sources", "start_steps", "end_steps", "buttons", "init"],
            description_placeholders={
                "activity": act["name"],
                "room": room["name"],
                "kind": "Listen" if act.get("kind") == "listen" else "Watch",
                "summary": self._activity_summary(act),
            },
        )

    def _steps_text(self, steps: list) -> list[str]:
        out = []
        for st in steps if isinstance(steps, list) else []:
            if not isinstance(st, dict):
                continue
            ents = ", ".join(self._name_of(e) for e in st.get("entities") or []) or "(pause)"
            do = st.get("do") or "on"
            what = {
                "on": "on", "off": "off", "toggle": "toggle", "press": "press / run",
                "dim": f"dim to {st.get('level') or 50} %",
            }.get(do, do)
            line = f"• {ents} → {what}" if st.get("entities") else "• pause"
            wait = _number(st.get("wait"), 0)
            if wait > 0:
                line += f", then wait {wait:g} s"
            out.append(line)
        return out

    def _activity_summary(self, act: dict) -> str:
        """The overview text: 1 turn on · 2 change sources · 3 set the scene · switched off."""
        kind = "Listen" if act.get("kind") == "listen" else "Watch"
        on: list[str] = []
        if act.get("source"):
            off = "" if act.get("source_power", True) is not False else " · not switched on"
            on.append(f"• **{self._name_of(act['source'])}** — the source (D-pad, OK, play){off}")
        if act.get("volume") and act.get("volume") != act.get("source"):
            off = "" if act.get("volume_power", True) is not False else " · not switched on"
            on.append(f"• **{self._name_of(act['volume'])}** — volume keys{off}")
        for dev in _devices(act):
            off = f" · off with {self._name_of(dev['off'])}" if dev.get("off") else ""
            sensor = dev.get("skip_sensor") if "skip_sensor" in dev else (
                dev.get("skip_if_on") or act.get("devices_skip_if_on")
            )
            if sensor and dev["entity"].split(".", 1)[0] in BUTTON_DOMAINS:
                when = "off" if dev.get("skip_when") == "off" else "on"
                off += f" · not pressed if {self._name_of(sensor)} is {when}"
            on.append(f"• **{self._name_of(dev['entity'])}**{off}")
        if act.get("power_on"):
            on.append(f"• runs {self._name_of(act['power_on'])}")

        src: list[str] = []
        if act.get("source") and act.get("source_input"):
            src.append(f"• {self._name_of(act['source'])} → **{act['source_input']}**")
        if act.get("volume"):
            bits = []
            if act.get("input"):
                bits.append(f"**{act['input']}**")
            if act.get("start_volume") is not None:
                bits.append(f"volume {act['start_volume']:g} %")
            if act.get("sound_mode"):
                bits.append(f"{act['sound_mode']} (+{_number(act.get('sound_mode_delay'), 5):g} s)")
            if bits:
                src.append(f"• {self._name_of(act['volume'])} → " + " · ".join(bits))
        for dev in _devices(act):
            if dev.get("source"):
                src.append(f"• {self._name_of(dev['entity'])} → **{dev['source']}**")

        scene = self._steps_text(act.get("start_steps"))
        end = self._steps_text(act.get("end_steps"))
        switch = (
            "everything runs again, step 3 included"
            if act.get("switch_mode") == "full"
            else "**only the sources change** — the lights and scene stay as they are"
        )
        wait = _number(act.get("input_delay"), 7)
        return "\n".join([
            f"**① Turn on** — the moment you press it",
            *(on or ["• nothing yet — set the source on **Devices**"]),
            "",
            f"**② Change sources** — after a {wait:g} s wake-up wait (none when everything was already on)",
            *(src or ["• nothing — every device stays on its current input"]),
            "",
            "**③ Set the scene** — alongside step ①",
            *(scene or ["• nothing — the lights are left as they are"]),
            "",
            "**When it's switched off** (Room Off, or another activity)",
            *(end or ["• its devices switch off as the room's Room Off says"]),
            "",
            f"**Coming from another {kind} activity:** {switch}. Pressing it while it's already playing never re-runs anything.",
        ])

    # ------------------------------------------------------------ home icons

    async def async_step_home_icons(self, user_input: dict | None = None) -> ConfigFlowResult:
        """The remote's room home: round bubbles or icons only, and your own icon images."""
        dev = self.project.setdefault("device", {})
        icons = dev.get("icons") if isinstance(dev.get("icons"), dict) else {}
        if user_input is not None:
            dev["home_style"] = user_input.get("home_style") if user_input.get("home_style") in HOME_STYLES else "round"
            dev["icon_set"] = user_input.get("icon_set") if user_input.get("icon_set") in ICON_SETS else "realistic"
            dev["look"] = user_input.get("look") if user_input.get("look") in LOOKS else "classic"
            dev["background"] = user_input.get("background") if user_input.get("background") in BACKGROUNDS else "lounge"
            new: dict[str, str] = {}
            for cat in HOME_ICONS:
                if user_input.get(f"{cat}_upload"):
                    url = await self.hass.async_add_executor_job(
                        _save_upload, self.hass, user_input[f"{cat}_upload"], f"icon_{cat}"
                    )
                else:
                    url = (user_input.get(cat) or "").strip()
                # Your own image wins over a built-in icon.
                if not url and user_input.get(f"{cat}_icon") in ICON_LIBRARY:
                    url = f"icon:{user_input[f'{cat}_icon']}"
                if url:
                    new[cat] = url
            dev["icons"] = new
            uploads = any(not v.startswith("icon:") for v in new.values())
            dev["icons_rev"] = int(time.time()) if uploads else None  # re-download on every Submit
            return await self.async_step_init()
        fields: dict = {
            vol.Required("look", default=dev.get("look") if dev.get("look") in LOOKS else "classic"): _select(
                LOOKS, dropdown=False, key="look"
            ),
            vol.Required("background", default=dev.get("background") if dev.get("background") in BACKGROUNDS else "lounge"): _select(
                BACKGROUNDS, key="background"
            ),
            vol.Required("home_style", default=dev.get("home_style") if dev.get("home_style") in HOME_STYLES else "round"): _select(
                HOME_STYLES, dropdown=False, key="home_style"
            ),
            vol.Required("icon_set", default=dev.get("icon_set") if dev.get("icon_set") in ICON_SETS else "realistic"): _select(
                ICON_SETS, dropdown=False, key="icon_set"
            ),
        }
        for cat in HOME_ICONS:
            fields[vol.Required(f"{cat}_icon", default=_icon_of(icons.get(cat)))] = _icon_select("— the standard icon —")
            fields[vol.Optional(f"{cat}_upload")] = _upload()
            fields[_opt(cat, {cat: _url_of(icons.get(cat))})] = TextSelector()
        return self.async_show_form(
            step_id="home_icons", data_schema=vol.Schema(fields),
            description_placeholders={"count": str(len(ICON_LIBRARY))},
        )

    def _source_list(self, entity_id: str | None) -> list[str]:
        """Inputs the device reports, the one it is on now, and any typed in before."""
        if not entity_id:
            return []
        options: list[str] = self._reported_sources(entity_id)
        state = self.hass.states.get(entity_id)
        if state is not None and state.attributes.get("source"):
            options.append(str(state.attributes["source"]))
        # The same receiver often has more than one entity (Denon AVR + HEOS,
        # main zone + zone 2). Inputs from its siblings on the same device are
        # offered too, so nothing it can do is missing from the list.
        for sibling in self._siblings(entity_id):
            options += self._reported_sources(sibling)
        # Inputs already chosen for this device in any activity (e.g. typed "Game").
        for room in self.rooms:
            for act in room.get("activities") or []:
                if act.get("source") == entity_id and act.get("source_input"):
                    options.append(str(act["source_input"]))
                if act.get("volume") == entity_id and act.get("input"):
                    options.append(str(act["input"]))
                for dev in _devices(act):
                    if dev["entity"] == entity_id and dev.get("source"):
                        options.append(str(dev["source"]))
        return list(dict.fromkeys(o for o in options if o))

    def _sound_mode_list(self, entity_id: str) -> list[str]:
        """Sound modes the amp (or another entity of the same receiver) offers."""
        out: list[str] = []
        for eid in [entity_id, *self._siblings(entity_id)]:
            state = self.hass.states.get(eid)
            listed = state.attributes.get("sound_mode_list") if state is not None else None
            if isinstance(listed, (list, tuple)):
                out += [str(x) for x in listed]
        return list(dict.fromkeys(o for o in out if o))

    def _reported_sources(self, entity_id: str) -> list[str]:
        state = self.hass.states.get(entity_id)
        listed = state.attributes.get("source_list") if state is not None else None
        return [str(x) for x in listed] if isinstance(listed, (list, tuple)) else []

    def _siblings(self, entity_id: str) -> list[str]:
        """Other media players on the same HA device as entity_id."""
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
        except Exception:  # noqa: BLE001 - only a nicer list; never break the form
            return []

    def _input_summary(self, entity_id: str | None) -> str:
        """'Denon AVR (media_player.denon_avr) — 13 inputs reported' for the form text."""
        if not entity_id:
            return "—"
        n = len(self._reported_sources(entity_id))
        extra = sum(len(self._reported_sources(s)) for s in self._siblings(entity_id))
        text = f"{self._name_of(entity_id)} (`{entity_id}`) — {n} inputs reported"
        if extra:
            text += " (+ inputs from its other entities on the same device)"
        return text

    def _name_of(self, entity_id: str | None) -> str:
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.name if state is not None else (entity_id or "")

    def _input_field(self, key: str, entity: str, current: str | None) -> tuple:
        """An input dropdown filled from the device's own source list (free text if none)."""
        options = self._source_list(entity)
        if current and current not in options:
            options.append(current)
        marker = _opt(key, {key: current})
        if not options:
            return marker, TextSelector()
        return marker, SelectSelector(
            SelectSelectorConfig(options=options, custom_value=True, mode=SelectSelectorMode.DROPDOWN)
        )

    def _device_input_keys(self, act: dict) -> dict[str, str]:
        """Form field name -> media player, one per extra media player.

        The field name doubles as its label, so it is the device's name.
        """
        keys: dict[str, str] = {}
        for dev in _devices(act):
            eid = dev["entity"]
            if not eid.startswith("media_player."):
                continue
            key = f"{self._name_of(eid)} input"
            if key in keys or key in ("source_input", "input"):
                key = f"{self._name_of(eid)} ({eid}) input"
            keys[key] = eid
        return keys

    def _device_off_keys(self, act: dict) -> dict[str, str]:
        """Form field name -> device, one 'turn off with' per Also-turn-on device."""
        keys: dict[str, str] = {}
        for dev in _devices(act):
            eid = dev["entity"]
            key = f"{self._name_of(eid)} — turn off with (optional)"
            if key in keys:
                key = f"{self._name_of(eid)} ({eid}) — turn off with (optional)"
            keys[key] = eid
        return keys

    async def async_step_sources(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Step 2: inputs, volume, the wake-up wait, and how each device is switched off."""
        act = self._activity(self._room_id, self._act_id)
        if act is None:
            return await self.async_step_init()
        devices = {d["entity"]: d for d in _devices(act)}
        if user_input is not None:
            for key in ("source_input", "input"):
                value = user_input.get(key)
                act[key] = value.strip() if isinstance(value, str) and value.strip() else None
            act["input_delay"] = max(0.0, min(60.0, _number(user_input.get("input_delay"), 7)))
            mode = user_input.get("sound_mode")
            act["sound_mode"] = mode.strip() if isinstance(mode, str) and mode.strip() else None
            act["sound_mode_delay"] = max(0.0, min(60.0, _number(user_input.get("sound_mode_delay"), 5)))
            vol_level = user_input.get("start_volume")
            act["start_volume"] = (
                max(0.0, min(100.0, _number(vol_level, 0))) if vol_level not in (None, "") else None
            )
            for key, eid in self._device_keys.items():
                value = user_input.get(key)
                devices[eid]["source"] = value.strip() if isinstance(value, str) and value.strip() else None
            for key, eid in self._off_keys.items():
                value = user_input.get(key)
                if isinstance(value, list):  # some HA versions hand back a list
                    value = value[0] if value else None
                devices[eid]["off"] = value.strip() if isinstance(value, str) and "." in value and value.strip() != eid else None
            return await self._after("start_steps")

        fields: dict = {}
        for key, entity in (("source_input", act.get("source")), ("input", act.get("volume"))):
            if not entity:
                act[key] = None
                continue
            marker, selector = self._input_field(key, entity, act.get(key))
            fields[marker] = selector
        self._device_keys = self._device_input_keys(act)
        for key, eid in self._device_keys.items():
            marker, selector = self._input_field(key, eid, devices[eid].get("source"))
            fields[marker] = selector
        if act.get("volume"):
            fields[_opt("start_volume", act)] = NumberSelector(
                NumberSelectorConfig(min=0, max=100, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="%")
            )
            modes = self._sound_mode_list(act["volume"])
            if act.get("sound_mode") and act["sound_mode"] not in modes:
                modes.append(act["sound_mode"])
            fields[_opt("sound_mode", act)] = (
                SelectSelector(SelectSelectorConfig(options=modes, custom_value=True, mode=SelectSelectorMode.DROPDOWN))
                if modes else TextSelector()
            )
            fields[vol.Required("sound_mode_delay", default=_number(act.get("sound_mode_delay"), 5))] = NumberSelector(
                NumberSelectorConfig(min=0, max=60, step=0.5, mode=NumberSelectorMode.BOX, unit_of_measurement="s")
            )
        else:
            act["start_volume"] = None
            act["sound_mode"] = None
        if fields:
            fields[vol.Required("input_delay", default=_number(act.get("input_delay"), 7))] = NumberSelector(
                NumberSelectorConfig(min=0, max=60, step=0.5, mode=NumberSelectorMode.BOX, unit_of_measurement="s")
            )
        self._off_keys = self._device_off_keys(act)
        for key, eid in self._off_keys.items():
            fields[_opt(key, {key: devices[eid].get("off")})] = _any()
        if not fields:
            return await self._after("start_steps")
        return self.async_show_form(
            step_id="sources",
            data_schema=vol.Schema(fields),
            description_placeholders={
                "activity": act["name"],
                "source": self._input_summary(act.get("source")),
                "volume": self._input_summary(act.get("volume")),
                "devices": ", ".join(
                    self._input_summary(e) if e.startswith("media_player.") else self._name_of(e)
                    for e in devices
                ) or "—",
            },
        )

    # ------------------------------------------------------- step sequences

    def _steps_fields(self, steps: list[dict], end: bool = False) -> dict:
        """STEP_COUNT steps: devices · do · level · then wait — one box (section) each.
        end: the off steps, which also get "run at Room Off" / "run when switching"."""
        fields: dict = {}
        for i in range(STEP_COUNT):
            st = steps[i] if i < len(steps) else {}
            inner = {
                "entities": (st.get("entities") or [], _any(multiple=True)),
                "do": (st.get("do") if st.get("do") in DO_OPTIONS else "on", _select(DO_OPTIONS, key="step_do")),
                "level": (st.get("level"), NumberSelector(NumberSelectorConfig(
                    min=1, max=100, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="%"))),
                "wait": (_number(st.get("wait"), 0), NumberSelector(NumberSelectorConfig(
                    min=0, max=3600, step=0.5, mode=NumberSelectorMode.BOX, unit_of_measurement="s"))),
            }
            if end:
                inner["on_room_off"] = (end_runs(st, "room_off"), BooleanSelector())
                inner["on_change"] = (end_runs(st, "change"), BooleanSelector())
            used = bool(st.get("entities")) or _number(st.get("wait"), 0) > 0
            if section is not None:
                sub = {}
                for key, (value, selector) in inner.items():
                    if key in ("on_room_off", "on_change"):
                        sub[_pre(key, value)] = selector
                    elif key in ("do", "wait"):
                        sub[vol.Required(key, default=value)] = selector
                    else:
                        sub[_opt(key, {key: value})] = selector
                fields[vol.Optional(f"step_{i + 1}")] = section(
                    vol.Schema(sub), {"collapsed": not used and i > 0}
                )
            else:  # Home Assistant without form sections: flat fields
                for key, (value, selector) in inner.items():
                    name = f"Step {i + 1} — {STEP_LABELS.get(key) or END_LABELS[key]}"
                    if key in ("do", "wait", "on_room_off", "on_change"):
                        fields[vol.Required(name, default=value)] = selector
                    else:
                        fields[_opt(name, {name: value})] = selector
        return fields

    @staticmethod
    def _parse_steps(user_input: dict, end: bool = False) -> list[dict]:
        steps: list[dict] = []
        for i in range(STEP_COUNT):
            data = user_input.get(f"step_{i + 1}")
            if not isinstance(data, dict):
                data = {key: user_input.get(f"Step {i + 1} — {label}") for key, label in {**STEP_LABELS, **END_LABELS}.items()}
            ents = data.get("entities") or []
            if isinstance(ents, str):
                ents = [ents]
            ents = [e for e in dict.fromkeys(ents) if isinstance(e, str) and "." in e]
            wait = max(0.0, min(3600.0, _number(data.get("wait"), 0)))
            if not ents and wait <= 0:
                continue  # empty step
            level = data.get("level")
            step = {
                "entities": ents,
                "do": data.get("do") if data.get("do") in DO_OPTIONS else "on",
                "level": max(1, min(100, int(_number(level, 50)))) if level not in (None, "") else None,
                "wait": wait,
            }
            if end:
                for key, when in (("on_room_off", "room_off"), ("on_change", "change")):
                    step[when] = data[key] if isinstance(data.get(key), bool) else end_runs(step, when)
            steps.append(step)
        return steps

    @staticmethod
    def _legacy_start_steps(act: dict) -> list[dict]:
        """Turn the old 'turn off when it starts' / 'on for a few seconds' lists into steps."""
        steps: list[dict] = []
        pulses = _timed(act.get("pulse"))
        offs_now = [d["entity"] for d in _timed(act.get("off_on_start")) if _number(d.get("after"), 0) <= 0]
        if pulses:
            longest = max(_number(d.get("seconds"), 5) for d in pulses)
            steps.append({"entities": [d["entity"] for d in pulses], "do": "on", "level": None, "wait": 0})
        if offs_now:
            steps.append({"entities": offs_now, "do": "off", "level": None, "wait": 0})
        if pulses:
            steps[-1]["wait"] = longest
            steps.append({"entities": [d["entity"] for d in pulses], "do": "off", "level": None, "wait": 0})
        elapsed = sum(st["wait"] for st in steps)
        for d in sorted(_timed(act.get("off_on_start")), key=lambda d: _number(d.get("after"), 0)):
            after = _number(d.get("after"), 0)
            if after <= 0:
                continue
            if after > elapsed:
                steps.append({"entities": [], "do": "on", "level": None, "wait": after - elapsed})
                elapsed = after
            steps.append({"entities": [d["entity"]], "do": "off", "level": None, "wait": 0})
        return steps[:STEP_COUNT]

    async def async_step_actions(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Old name of step 3 (kept so every route into it still works)."""
        return await self.async_step_start_steps(user_input)

    async def async_step_start_steps(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Step 3: what happens when the activity starts — a script of steps."""
        act = self._activity(self._room_id, self._act_id)
        if act is None:
            return await self.async_step_init()
        if user_input is not None:
            act["start_steps"] = self._parse_steps(user_input)
            # The old lists now live in the steps above.
            act["off_on_start"], act["pulse"] = [], []
            return await self._after("end_steps")
        steps = act.get("start_steps")
        if not isinstance(steps, list) or (not steps and (act.get("off_on_start") or act.get("pulse"))):
            steps = self._legacy_start_steps(act)
        return self.async_show_form(
            step_id="start_steps",
            data_schema=vol.Schema(self._steps_fields(steps)),
            description_placeholders={"activity": act["name"]},
        )

    async def async_step_end_steps(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Step 4: what happens when the activity is switched off — a script of steps."""
        act = self._activity(self._room_id, self._act_id)
        if act is None:
            return await self.async_step_init()
        if user_input is not None:
            act["end_steps"] = self._parse_steps(user_input, end=True)
            adv = user_input.get("advanced") if isinstance(user_input.get("advanced"), dict) else user_input
            act["start_actions"] = list(adv.get("start_actions") or [])
            act["stop_actions"] = list(adv.get("stop_actions") or [])
            act["turn_off_on_end"] = bool(adv.get("turn_off_on_end", True))
            return await self._after("buttons")
        steps = act.get("end_steps") if isinstance(act.get("end_steps"), list) else []
        fields = self._steps_fields(steps, end=True)
        adv = {
            _opt("start_actions", act, []): ActionSelector(ActionSelectorConfig()),
            _opt("stop_actions", act, []): ActionSelector(ActionSelectorConfig()),
            vol.Required("turn_off_on_end", default=act.get("turn_off_on_end", True)): BooleanSelector(),
        }
        if section is not None:
            has_script = bool(act.get("start_actions") or act.get("stop_actions"))
            fields[vol.Optional("advanced")] = section(vol.Schema(adv), {"collapsed": not has_script})
        else:
            fields.update(adv)
        return self.async_show_form(
            step_id="end_steps",
            data_schema=vol.Schema(fields),
            description_placeholders={"activity": act["name"]},
        )

    async def async_step_timers(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Old timers page: now part of the steps."""
        return await self.async_step_start_steps()

    async def async_step_buttons(self, user_input: dict | None = None) -> ConfigFlowResult:
        act = self._activity(self._room_id, self._act_id)
        if act is None:
            return await self.async_step_init()
        slots = act.setdefault("slots", {})
        if user_input is not None:
            for slot in SLOTS_CUSTOM + SLOTS_COLOR:
                label = (user_input.get(f"{slot}_label") or "").strip()
                action = user_input.get(f"{slot}_action") or None
                slots[slot] = {"label": label, "action": action} if (label or action) else {}
            return await self._after("init")

        fields: dict = {}
        for slot in SLOTS_CUSTOM + SLOTS_COLOR:
            current = slots.get(slot, {})
            fields[_opt(f"{slot}_label", {f"{slot}_label": current.get("label")})] = TextSelector()
            fields[_opt(f"{slot}_action", {f"{slot}_action": current.get("action")})] = _ent(
                SLOT_DOMAINS
            )
        return self.async_show_form(
            step_id="buttons",
            data_schema=vol.Schema(fields),
            description_placeholders={"activity": act["name"]},
        )

    # ------------------------------------------------------------------ delete

    async def async_step_pick_delete(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            target = user_input["item"]
            if "/" in target:
                room_id, act_id = target.split("/", 1)
                room = self._room(room_id)
                if room:
                    room["activities"] = [a for a in room.get("activities", []) if a["id"] != act_id]
            else:
                self.project["rooms"] = [r for r in self.rooms if r["id"] != target]
            return await self.async_step_init()
        options = [
            SelectOptionDict(value=r["id"], label=f"Room: {r['name']} (and its activities)")
            for r in self.rooms
        ] + [
            SelectOptionDict(value=o["value"], label=f"Activity: {o['label']}")
            for o in self._activity_options()
        ]
        return self.async_show_form(
            step_id="pick_delete",
            data_schema=vol.Schema({vol.Required("item"): _select(options)}),
        )
