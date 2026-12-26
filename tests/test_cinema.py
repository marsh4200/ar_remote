"""Cinema lighting: the pasted card, the Composer page, and scenes started from anywhere."""

from __future__ import annotations

import asyncio
import copy
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.ar_remote.cinema import called_scene, parse_card, parse_lines, scenes_to_text
from custom_components.ar_remote.const import DOMAIN
from custom_components.ar_remote.project import compile_project

from .test_ar_remote import HOST, PROJECT, auto_enable_custom_integrations, client  # noqa: F401

SCRIPT = "script.cinema_lighting_scenes"
# A dashboard card as Home Assistant's code editor shows it (copied with a stray leading space).
CARD = """ type: vertical-stack
cards:
  - type: markdown
    content: |
      # 🎬 CINEMA LIGHTING
      Select your cinema atmosphere.
  - type: grid
    columns: 3
    square: false
    cards:
      - type: button
        name: Spider-Man
        icon: mdi:spider
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: spiderman
      - type: button
        name: Batman
        icon: mdi:bat
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: batman
      - type: button
        name: Iron Man
        icon: mdi:robot
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: ironman
      - type: button
        name: Hulk
        icon: mdi:arm-flex
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: hulk
      - type: button
        name: Superman
        icon: mdi:superman
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: superman
      - type: button
        name: Matrix
        icon: mdi:matrix
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: matrix
      - type: button
        name: Ocean
        icon: mdi:waves
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: ocean
      - type: button
        name: Sunset
        icon: mdi:weather-sunset
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: sunset
      - type: button
        name: Police
        icon: mdi:alarm-light
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: police
      - type: button
        name: Christmas
        icon: mdi:pine-tree
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: christmas
      - type: button
        name: Cyberpunk
        icon: mdi:city-variant
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: cyberpunk
      - type: button
        name: Royal
        icon: mdi:crown
        tap_action:
          action: perform-action
          perform_action: script.cinema_lighting_scenes
          data:
            scene: royal
"""

CINEMA = {
    "name": "Cinema", "script": SCRIPT, "field": "scene",
    "scenes": [
        {"name": "Ocean", "value": "ocean", "icon": "waves", "colors": ["#12B8C8", "#1E5BFF"]},
        {"name": "Police", "value": "police", "icon": "siren", "colors": ["#E61923", "#143CFF"]},
    ],
}


async def _setup(hass: HomeAssistant, with_script: bool = True) -> MockConfigEntry:
    hass.config.internal_url = "http://192.168.88.2:8123"
    assert await async_setup_component(hass, "http", {})
    if with_script:
        # A real script: it reports the scene it was given.
        assert await async_setup_component(hass, "script", {"script": {"cinema_lighting_scenes": {
            "mode": "restart",
            "fields": {"scene": {"description": "Scene"}},
            "sequence": [
                {"event": "cinema_test", "event_data": {"scene": "{{ scene }}"}},
                {"if": "{{ scene == 'police' }}", "then": [{"delay": 600}]},
            ],
        }}})
    project = copy.deepcopy(PROJECT)
    project["rooms"][0]["cinema"] = CINEMA
    entry = MockConfigEntry(
        domain=DOMAIN, title="AR Remote", unique_id=HOST, options={"project": project},
        data={"host": HOST, "port": 8080, "adb_port": 5555, "webhook_id": "abc123"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_card_becomes_scenes() -> None:
    card = parse_card(CARD)
    assert card["script"] == SCRIPT
    assert card["field"] == "scene"
    assert [s["value"] for s in card["scenes"]] == [
        "spiderman", "batman", "ironman", "hulk", "superman", "matrix",
        "ocean", "sunset", "police", "christmas", "cyberpunk", "royal",
    ]
    assert [s["icon"] for s in card["scenes"]] == [
        "spider", "bat", "robot", "arm", "lightning", "matrix",
        "waves", "sunset", "siren", "pine_tree", "city", "crown",
    ]
    # What the Composer shows reads back to the same scenes.
    assert parse_lines(scenes_to_text(card["scenes"])) == (card["scenes"], [])


def test_card_without_script_buttons_or_broken_yaml() -> None:
    assert parse_card("type: button\ntap_action:\n  action: toggle\n") is None
    assert parse_card("cards: [tap_action: {") is None
    # The older spelling still works.
    old = "type: button\ntap_action:\n  action: call-service\n  service: script.mood\n  service_data:\n    mood: calm\n"
    assert parse_card(old)["field"] == "mood"
    assert parse_card(old)["scenes"][0]["name"] == "Calm"


def test_lines_defaults_and_mistakes() -> None:
    scenes, bad = parse_lines("Ocean | ocean\nFire | fire | mdi:fire | #f00\n\n")
    assert not bad
    assert scenes[0]["icon"] == "scene" and len(scenes[0]["colors"]) == 2
    assert scenes[1]["icon"] == "flame" and scenes[1]["colors"] == ["#FF0000"]
    _, bad = parse_lines("Ocean\nA | a | nosuchicon\nB | b | waves | blue\nC | c\nC again | c")
    assert bad == ["Ocean", "A | a | nosuchicon", "B | b | waves | blue", "C again | c"]


def test_called_scene_only_matches_this_script() -> None:
    assert called_scene(CINEMA, "script", "cinema_lighting_scenes", {"scene": "ocean"}) == "ocean"
    assert called_scene(CINEMA, "script", "turn_on", {"entity_id": [SCRIPT], "variables": {"scene": "ocean"}}) == "ocean"
    assert called_scene(CINEMA, "script", "turn_on", {"entity_id": SCRIPT}) is None
    assert called_scene(CINEMA, "script", "other", {"scene": "ocean"}) is None
    assert called_scene(CINEMA, "script", "cinema_lighting_scenes", {"scene": "nope"}) is None


async def test_composer_paste_card_then_save(hass: HomeAssistant, client) -> None:  # noqa: F811
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": HOST, "port": 8080, "adb_port": 5555, "webhook_id": "w"},
        options={"project": copy.deepcopy(PROJECT)},
    )
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    with patch("custom_components.ar_remote.async_setup_entry", return_value=True):
        flow = await options.async_init(entry.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "cinema"})
        assert flow["step_id"] == "cinema_scenes"  # one room: no need to pick it
        flow = await options.async_configure(flow["flow_id"], {"scenes": "Ocean | ocean"})
        assert flow["errors"] == {"script": "cinema_script_needed"}
        flow = await options.async_configure(flow["flow_id"], {"scenes": "Ocean", "script": SCRIPT})
        assert flow["errors"] == {"scenes": "cinema_bad_lines"}

        flow = await options.async_configure(flow["flow_id"], {"scenes": CARD})
        assert flow["step_id"] == "cinema_check" and not flow["errors"]
        filled = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        assert filled["script"] == SCRIPT and filled["field"] == "scene"
        assert "Ocean | ocean | waves | #12B8C8 #1E5BFF" in filled["scenes"]
        flow = await options.async_configure(flow["flow_id"], filled)
        assert flow["type"] is FlowResultType.MENU

        # Editing the room afterwards keeps its cinema lighting.
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "pick_room"})
        flow = await options.async_configure(flow["flow_id"], {"room": "living_room"})
        flow = await options.async_configure(flow["flow_id"], {"name": "Lounge"})
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "save"})
    room = compile_project(hass, entry.options["project"])["rooms"][0]
    assert room["name"] == "Lounge"
    assert room["cinema"]["name"] == "Cinema"
    assert len(room["cinema"]["scenes"]) == 12
    assert room["cinema"]["scenes"][6] == {
        "id": "ocean", "name": "Ocean", "icon": "icon:waves", "colors": ["#12B8C8", "#1E5BFF"],
    }
    assert SCRIPT not in str(room["cinema"])  # the action stays in Home Assistant

    with patch("custom_components.ar_remote.async_setup_entry", return_value=True):
        flow = await options.async_init(entry.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "cinema"})
        flow = await options.async_configure(flow["flow_id"], {})  # the box cleared
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "save"})
    assert compile_project(hass, entry.options["project"])["rooms"][0]["cinema"] is None


async def test_press_runs_the_script_with_the_scene(hass: HomeAssistant, client, hass_client_no_auth) -> None:  # noqa: F811
    entry = await _setup(hass)
    runtime = entry.runtime_data
    got: list[str] = []
    hass.bus.async_listen("cinema_test", lambda e: got.append(e.data["scene"]))
    http = await hass_client_no_auth()
    await http.post("/api/webhook/abc123", json={"type": "cinema", "room": "living_room", "scene": "ocean"})
    await hass.async_block_till_done()
    assert got == ["ocean"]
    assert runtime.full_state()["rooms"]["living_room"]["scene"] == "ocean"

    # Not one of this room's scenes: nothing runs.
    await http.post("/api/webhook/abc123", json={"type": "cinema", "room": "living_room", "scene": "x"})
    await hass.async_block_till_done()
    assert got == ["ocean"]

    # Pressed on the dashboard: the remote follows.
    await hass.services.async_call("script", "cinema_lighting_scenes", {"scene": "police"}, blocking=False)
    for _ in range(10):  # not async_block_till_done: the script is in a long delay
        await asyncio.sleep(0)
    assert runtime.scene_now["living_room"] == "police"
    await runtime._flush()
    assert client.push_state.call_args[0][0]["rooms"]["living_room"]["scene"] == "police"
    assert hass.states.get(SCRIPT).state == "on"  # still flashing

    # Room Off stops it and clears the ring.
    await runtime.room_off("living_room")
    await hass.async_block_till_done()
    assert hass.states.get(SCRIPT).state == "off"
    assert runtime.full_state()["rooms"]["living_room"] == {"activity": None, "scene": None}


async def test_missing_script_is_reported_on_the_remote(hass: HomeAssistant, client) -> None:  # noqa: F811
    entry = await _setup(hass, with_script=False)
    calls = async_mock_service(hass, "script", "turn_on")
    runtime = entry.runtime_data
    await runtime.start_scene("living_room", "ocean")
    await runtime._flush()
    sent = client.push_state.call_args[0][0]
    assert not calls
    assert sent["rooms"]["living_room"]["scene"] is None
    assert SCRIPT in sent["toast"]
