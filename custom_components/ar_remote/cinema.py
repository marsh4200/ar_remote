"""A room's cinema lighting: one script, many scenes.

The Composer keeps the scenes as text, one per line:

    Ocean | ocean | waves | #12B8C8 #1E5BFF
    name  | value | icon  | one or two colours

A dashboard card whose buttons call the script can be pasted instead; it is
turned into those lines. Stored on the room as

    "cinema": {"name": "Cinema", "script": "script.x", "field": "scene",
               "scenes": [{"name", "value", "icon", "colors": [..]}]}
"""

from __future__ import annotations

from collections import Counter
import re
from typing import Any

import yaml

from .icon_library import ICON_LIBRARY

DEFAULT_NAME = "Cinema"
DEFAULT_FIELD = "scene"
DEFAULT_ICON = "scene"
DEFAULT_COLORS = ["#F2A541", "#5B3A1A"]

# Dashboard icons (mdi:…) that go by another name in the built-in library.
MDI_ICONS = {
    "arm-flex": "arm",
    "arm-flex-outline": "arm",
    "superman": "lightning",
    "lightning-bolt": "lightning",
    "flash": "lightning",
    "weather-sunset": "sunset",
    "weather-sunset-down": "sunset",
    "alarm-light": "siren",
    "alarm-light-outline": "siren",
    "pine-tree": "pine_tree",
    "city-variant": "city",
    "city-variant-outline": "city",
    "city": "city",
    "weather-night": "moon",
    "moon-waning-crescent": "moon",
    "white-balance-sunny": "sun",
    "weather-sunny": "sun",
    "fire": "flame",
    "movie-open": "movie",
    "filmstrip": "film",
    "lightbulb": "bulb",
    "wave": "waves",
    "crown-outline": "crown",
}

# A starting colour pair for each scene icon; the installer can change it.
ICON_COLORS = {
    "spider": ["#E2202C", "#1E50E6"],
    "bat": ["#C88C14", "#282E3E"],
    "robot": ["#CD1E1E", "#E19614"],
    "arm": ["#32A53C", "#6E32AA"],
    "lightning": ["#1955E1", "#D71E28"],
    "matrix": ["#00963C", "#004623"],
    "waves": ["#12B8C8", "#1E5BFF"],
    "sunset": ["#F5821E", "#D72D64"],
    "siren": ["#E61923", "#143CFF"],
    "pine_tree": ["#CD1E28", "#198C41"],
    "city": ["#EB1EA0", "#00AAD7"],
    "crown": ["#6E2DC8", "#CD9623"],
    "moon": ["#2A3C8C", "#10162E"],
    "sun": ["#FFC83C", "#F5821E"],
    "flame": ["#F5641E", "#A01414"],
    "snowflake": ["#BEE6FF", "#3C82DC"],
    "heart": ["#E6285A", "#7D1440"],
    "music": ["#A03CDC", "#1E78F0"],
}

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _color(text: str) -> str | None:
    if not _HEX.match(text):
        return None
    body = text[1:]
    if len(body) == 3:
        body = "".join(c * 2 for c in body)
    return f"#{body.upper()}"


def icon_name(value: Any) -> str | None:
    """'waves', 'icon:waves' or 'mdi:weather-sunset' → the library icon's name."""
    name = str(value or "").strip().lower()
    name = name.removeprefix("icon:")
    if name.startswith("mdi:"):
        name = name[4:]
        name = MDI_ICONS.get(name, name.replace("-", "_"))
    if name in ICON_LIBRARY:
        return name
    alias = MDI_ICONS.get(name.replace("_", "-"))
    return alias if alias in ICON_LIBRARY else None


def colors_for(icon: str) -> list[str]:
    return list(ICON_COLORS.get(icon, DEFAULT_COLORS))


# ------------------------------------------------------------------ text lines


def scenes_to_text(scenes: Any) -> str:
    return "\n".join(
        f"{s['name']} | {s['value']} | {s['icon']} | {' '.join(s['colors'])}" for s in clean_scenes(scenes)
    )


def parse_lines(text: str) -> tuple[list[dict], list[str]]:
    """Scenes from 'name | value | icon | #colour #colour' lines, and the lines that don't fit.

    Only the name and value are needed: the icon and colours have defaults.
    """
    scenes: list[dict] = []
    bad: list[str] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("|")]
        name, value = parts[0], parts[1] if len(parts) > 1 else ""
        icon = icon_name(parts[2]) if len(parts) > 2 and parts[2] else DEFAULT_ICON
        words = parts[3].replace(",", " ").split() if len(parts) > 3 else []
        colors = [_color(w) for w in words]
        if (
            not name or not value or value in seen or icon is None
            or len(parts) > 4 or len(colors) > 2 or None in colors
        ):
            bad.append(line)
            continue
        seen.add(value)
        scenes.append({"name": name, "value": value, "icon": icon, "colors": colors or colors_for(icon)})
    return scenes, bad


# --------------------------------------------------------------- dashboard card


def looks_like_card(text: str) -> bool:
    return "tap_action" in text


def _buttons(node: Any):
    """Every dict in the card that has a tap_action, in order."""
    if isinstance(node, dict):
        if isinstance(node.get("tap_action"), dict):
            yield node
        for value in node.values():
            yield from _buttons(value)
    elif isinstance(node, list):
        for value in node:
            yield from _buttons(value)


def parse_card(text: str) -> dict | None:
    """The script, its field and the scenes from a pasted card; None when it has none."""
    try:
        card = yaml.safe_load(text.strip())
    except (yaml.YAMLError, ValueError, RecursionError):
        return None
    found: list[tuple[str, dict, dict]] = []
    for button in _buttons(card):
        tap = button["tap_action"]
        script = tap.get("perform_action") or tap.get("service")
        data = tap.get("data") or tap.get("service_data")
        if isinstance(script, str) and script.startswith("script.") and isinstance(data, dict):
            data = {str(k): v for k, v in data.items() if isinstance(v, (str, int, float)) and not isinstance(v, bool)}
            if data:
                found.append((script, data, button))
    if not found:
        return None
    # The script and field most buttons use; a stray button for something else is left out.
    script = Counter(s for s, _d, _b in found).most_common(1)[0][0]
    field = Counter(k for s, d, _b in found if s == script for k in d).most_common(1)[0][0]
    scenes: list[dict] = []
    seen: set[str] = set()
    for s, data, button in found:
        value = str(data.get(field, "")).strip()
        if s != script or not value or value in seen:
            continue
        seen.add(value)
        name = str(button.get("name") or value.replace("_", " ").title()).replace("|", "/").strip()
        icon = icon_name(button.get("icon")) or DEFAULT_ICON
        scenes.append({"name": name, "value": value, "icon": icon, "colors": colors_for(icon)})
    return {"script": script, "field": field, "scenes": scenes} if scenes else None


# ----------------------------------------------------------------- stored value


def clean_scenes(scenes: Any) -> list[dict]:
    """Stored scenes, junk dropped, every key filled in."""
    out: list[dict] = []
    seen: set[str] = set()
    for s in scenes if isinstance(scenes, list) else []:
        if not isinstance(s, dict):
            continue
        name, value = str(s.get("name") or "").strip(), str(s.get("value") or "").strip()
        if not name or not value or value in seen:
            continue
        seen.add(value)
        icon = icon_name(s.get("icon")) or DEFAULT_ICON
        listed = s.get("colors") if isinstance(s.get("colors"), list) else []
        colors = [c for c in (_color(str(x)) for x in listed) if c][:2]
        out.append({"name": name, "value": value, "icon": icon, "colors": colors or colors_for(icon)})
    return out


def cinema_of(room: dict | None) -> dict | None:
    """The room's cinema lighting, ready to use; None when it has none."""
    raw = (room or {}).get("cinema")
    if not isinstance(raw, dict):
        return None
    script = raw.get("script")
    scenes = clean_scenes(raw.get("scenes"))
    if not isinstance(script, str) or not script.startswith("script.") or not scenes:
        return None
    return {
        "name": str(raw.get("name") or "").strip() or DEFAULT_NAME,
        "script": script,
        "field": str(raw.get("field") or "").strip() or DEFAULT_FIELD,
        "scenes": scenes,
    }


def called_scene(cinema: dict, domain: Any, service: Any, data: Any) -> str | None:
    """Which of the scenes a service call starts, whoever makes it (dashboard, automation, us)."""
    if domain != "script" or not isinstance(data, dict):
        return None
    if service == "turn_on":
        targets = data.get("entity_id")
        targets = [targets] if isinstance(targets, str) else targets
        if not isinstance(targets, (list, tuple, set)) or cinema["script"] not in targets:
            return None
        data = data.get("variables")
        if not isinstance(data, dict):
            return None
    elif f"script.{service}" != cinema["script"]:
        return None
    value = str(data.get(cinema["field"], "")).strip()
    return value if any(s["value"] == value for s in cinema["scenes"]) else None
