#!/usr/bin/env python3
"""Built-in icon library for AR Remote.

One source for both sides:
  * android/app/src/main/res/drawable/lib_<name>.xml  — the remote's vector icons
  * custom_components/ar_remote/icon_library.py        — names + labels for the Composer
  * tools/icon_library.html                            — a contact sheet to look at them

Run it after adding or changing an icon:  python3 tools/make_icon_library.py
All icons: 24×24 grid, 1.8 stroke, round caps and joins, no fill — the same
style as the app's own icons, so they take the accent colour when active.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def circle(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r},{cy}a{r},{r} 0 1,0 {2 * r},0a{r},{r} 0 1,0 {-2 * r},0"


def rect(x: float, y: float, w: float, h: float, r: float = 0) -> str:
    if not r:
        return f"M{x},{y}h{w}v{h}h{-w}z"
    return (
        f"M{x + r},{y}h{w - 2 * r}a{r},{r} 0 0,1 {r},{r}v{h - 2 * r}a{r},{r} 0 0,1 {-r},{r}"
        f"h{-(w - 2 * r)}a{r},{r} 0 0,1 {-r},{-r}v{-(h - 2 * r)}a{r},{r} 0 0,1 {r},{-r}z"
    )


# name: (label, group, [paths])
ICONS: dict[str, tuple[str, str, list[str]]] = {
    # ------------------------------------------------------------ watch
    "tv": ("TV", "Watch", [rect(2, 5, 20, 13, 2), "M8,21h8"]),
    "tv_wall": ("TV on the wall", "Watch", [rect(3, 4, 18, 12, 1.5), "M12,16v3", "M7,20h10"]),
    "projector": ("Projector", "Watch", [rect(2, 8, 20, 9, 2), circle(16, 12.5, 2.5), "M5,11.5h4", "M5,14h4", "M5,17v2", "M19,17v2"]),
    "screen": ("Projector screen", "Watch", ["M2,4h20", rect(4, 4, 16, 11), "M12,15v3", "M9,21l3,-3l3,3"]),
    "movie": ("Movie", "Watch", [rect(3, 9, 18, 12, 1.5), "M3,9l17,-4.5l1,3.5", "M8,7.7l2.2,2.8", "M13,6.4l2.2,2.8"]),
    "film": ("Film", "Watch", [rect(3, 3, 18, 18, 2), "M7,3v18", "M17,3v18", "M3,8h4", "M3,16h4", "M17,8h4", "M17,16h4", "M3,12h18"]),
    "play": ("Play", "Watch", [circle(12, 12, 9.5), "M10,8.5v7l5.5,-3.5z"]),
    "video": ("Video app", "Watch", [rect(2, 5, 20, 14, 4), "M10,9v6l5,-3z"]),
    "streamer": ("Streaming box", "Watch", [rect(3, 9, 18, 7, 2), "M7,19h10", circle(17, 12.5, 0.6)]),
    "satellite": ("Satellite / DStv", "Watch", ["M5,19a9,9 0 0,1 0,-13l13,13a9,9 0 0,1 -13,0z", "M12,12l4,-4", circle(17, 7, 1.5), "M15,3a6,6 0 0,1 6,6", "M3,22l3,-3"]),
    "antenna": ("Antenna", "Watch", ["M12,10v12", "M8,22h8", "M6,3l6,7l6,-7", circle(12, 10, 1), "M4.5,8a8,8 0 0,0 2,3", "M19.5,8a8,8 0 0,1 -2,3"]),
    "disc": ("Blu-ray / DVD", "Watch", [circle(12, 12, 9.5), circle(12, 12, 2.5), "M12,5.5a6.5,6.5 0 0,1 6.5,6.5"]),
    "game": ("Games", "Watch", ["M7,7h10a5,5 0 0,1 4.8,6.4l-1,3.3a2.6,2.6 0 0,1 -4.4,1l-2,-2.2h-4.8l-2,2.2a2.6,2.6 0 0,1 -4.4,-1l-1,-3.3A5,5 0 0,1 7,7z", "M7,10v4", "M5,12h4", circle(16, 11, 0.6), circle(18, 13, 0.6)]),
    "news": ("News", "Watch", [rect(3, 4, 15, 16, 1.5), "M18,8h3v10a2,2 0 0,1 -2,2", "M6,8h9", "M6,12h4", "M6,16h4", rect(12, 11, 3, 5)]),
    "sport": ("Sport", "Watch", [circle(12, 12, 9.5), "M12,7.5l4.3,3.1l-1.6,5h-5.4l-1.6,-5z", "M12,2.5v5", "M16.3,10.6l4.7,-1.6", "M14.7,15.6l2.9,4", "M9.3,15.6l-2.9,4", "M7.7,10.6l-4.7,-1.6"]),
    "kids": ("Kids", "Watch", [circle(12, 13, 8), circle(9.2, 12, 0.6), circle(14.8, 12, 0.6), "M9.5,16a3.5,3.5 0 0,0 5,0", "M12,5c0,-2 1.5,-3 3,-2.5"]),
    "camera": ("Camera / CCTV", "Watch", ["M3,7l12,-3l2,6l-12,3z", "M17,8.5l3,-1v6l-3,-1", "M7,12.5l1,4.5h-4", "M4,14v6"]),
    "cast": ("Cast / screen share", "Watch", ["M2,8V6a2,2 0 0,1 2,-2h16a2,2 0 0,1 2,2v12a2,2 0 0,1 -2,2h-6", "M2,12a8,8 0 0,1 8,8", "M2,16a4,4 0 0,1 4,4", "M2,20h0.01"]),
    # ------------------------------------------------------------ listen
    "music": ("Music", "Listen", ["M9,18V5l12,-2v13", circle(6, 18, 3), circle(18, 16, 3)]),
    "speaker": ("Speaker", "Listen", [rect(5, 2, 14, 20, 2), circle(12, 14, 4), circle(12, 6.5, 1)]),
    "soundbar": ("Soundbar", "Listen", [rect(2, 9, 20, 6, 3), circle(7, 12, 0.6), circle(12, 12, 0.6), circle(17, 12, 0.6)]),
    "amp": ("Amplifier", "Listen", [rect(2, 7, 20, 10, 2), circle(7, 12, 2.5), circle(17, 12, 2.5), "M11,10h2", "M11,14h2"]),
    "headphones": ("Headphones", "Listen", ["M3,18v-6a9,9 0 0,1 18,0v6", rect(3, 14, 4, 7, 1.5), rect(17, 14, 4, 7, 1.5)]),
    "radio": ("Radio", "Listen", [rect(2, 8, 20, 13, 2), "M6,8l12,-5", circle(8, 14.5, 3), "M15,12h3", "M15,15h3", "M15,18h3"]),
    "vinyl": ("Records", "Listen", [circle(12, 12, 9.5), circle(12, 12, 3), "M12,5.5a6.5,6.5 0 0,0 -6.5,6.5", "M12,18.5a6.5,6.5 0 0,0 6.5,-6.5"]),
    "mic": ("Karaoke / mic", "Listen", [rect(9, 2, 6, 12, 3), "M5,10v1a7,7 0 0,0 14,0v-1", "M12,18v4", "M8,22h8"]),
    "podcast": ("Podcast", "Listen", [circle(12, 11, 2), "M7.8,15.5a6,6 0 1,1 8.4,0", "M4.9,18.5a10,10 0 1,1 14.2,0", "M12,13v8"]),
    "bluetooth": ("Bluetooth", "Listen", ["M7,7l10,10l-5,5V2l5,5L7,17"]),
    "equalizer": ("Sound / EQ", "Listen", ["M4,21v-7", "M4,10V3", "M12,21v-9", "M12,8V3", "M20,21v-5", "M20,12V3", "M1,14h6", "M9,8h6", "M17,16h6"]),
    # ------------------------------------------------------------ lights
    "bulb": ("Light bulb", "Lights", ["M9,18h6", "M10,22h4", "M12,2a7,7 0 0,0 -4,12.7V16h8v-1.3A7,7 0 0,0 12,2z"]),
    "lamp": ("Floor lamp", "Lights", ["M8,2h8l3,8H5z", "M12,10v11", "M8,22h8"]),
    "table_lamp": ("Table lamp", "Lights", ["M7,3h10l3,9H4z", "M12,12v6", "M7,21h10l-1,-3H8z"]),
    "downlight": ("Downlights", "Lights", ["M4,4h16", "M7,4a5,5 0 0,0 10,0", "M12,13v2", "M7.5,12l-1.5,1.5", "M16.5,12l1.5,1.5", "M9,19l3,3l3,-3"]),
    "pendant": ("Pendant", "Lights", ["M12,2v6", "M5,16a7,7 0 0,1 14,0z", "M10,19a2,2 0 0,0 4,0"]),
    "strip": ("LED strip", "Lights", [rect(2, 10, 20, 4, 2), circle(6, 12, 0.5), circle(10, 12, 0.5), circle(14, 12, 0.5), circle(18, 12, 0.5), "M6,6v1.5", "M12,6v1.5", "M18,6v1.5", "M6,16.5V18", "M12,16.5V18", "M18,16.5V18"]),
    "scene": ("Scene", "Lights", ["M12,3l1.8,4.7l4.7,1.8l-4.7,1.8L12,16l-1.8,-4.7L5.5,9.5l4.7,-1.8z", "M19,15l0.9,2.1l2.1,0.9l-2.1,0.9L19,21l-0.9,-2.1L16,18l2.1,-0.9z", "M5,16v4", "M3,18h4"]),
    "dimmer": ("Dimmer", "Lights", [circle(12, 12, 9.5), "M12,2.5v19", "M12,2.5a9.5,9.5 0 0,1 0,19"]),
    "switch": ("Switch", "Lights", [rect(6, 2, 12, 20, 2), rect(9, 6, 6, 6, 1), circle(12, 16, 0.6)]),
    # ------------------------------------------------------------ comfort
    "thermometer": ("Temperature", "Comfort", ["M14,14.8V4.5a2.5,2.5 0 0,0 -5,0v10.3a4.5,4.5 0 1,0 5,0z", "M11.5,9v8"]),
    "snowflake": ("Aircon / cool", "Comfort", ["M12,2v20", "M3.3,7l17.4,10", "M3.3,17l17.4,-10", "M9,3.5l3,2.5l3,-2.5", "M9,20.5l3,-2.5l3,2.5"]),
    "aircon": ("Wall aircon", "Comfort", [rect(2, 4, 20, 9, 2), "M5,10h14", "M7,16v3", "M12,16v5", "M17,16v3"]),
    "fan": ("Fan", "Comfort", [circle(12, 12, 2), "M12,10c0,-4 1,-7 4,-7c3,0 3,4 -2,7", "M14,12c4,0 7,1 7,4c0,3 -4,3 -7,-2", "M12,14c0,4 -1,7 -4,7c-3,0 -3,-4 2,-7", "M10,12c-4,0 -7,-1 -7,-4c0,-3 4,-3 7,2"]),
    "flame": ("Heating / fireplace", "Comfort", ["M12,22a7,7 0 0,0 7,-7c0,-4.5 -3.5,-7 -4,-12c-2.5,2 -4,4.5 -4,7c-1,-1 -1.5,-2 -1.5,-3.5C7.5,8.5 5,11.5 5,15a7,7 0 0,0 7,7z"]),
    "humidity": ("Humidity", "Comfort", ["M12,2.5l6,8.5a7,7 0 1,1 -12,0z"]),
    "sun": ("Sun", "Comfort", [circle(12, 12, 4), "M12,2v2", "M12,20v2", "M4.9,4.9l1.4,1.4", "M17.7,17.7l1.4,1.4", "M2,12h2", "M20,12h2", "M4.9,19.1l1.4,-1.4", "M17.7,6.3l1.4,-1.4"]),
    "moon": ("Night", "Comfort", ["M21,12.8A9,9 0 1,1 11.2,3a7,7 0 0,0 9.8,9.8z"]),
    # ------------------------------------------------------------ shades & access
    "blinds": ("Blinds", "Shades", ["M3,3h18", "M4,3v11h16V3", "M4,7h16", "M4,10.5h16", "M12,14v4", circle(12, 19.5, 1.5)]),
    "curtains": ("Curtains", "Shades", ["M2,3h20", "M4,3c0,6 1,12 4,18H4", "M20,3c0,6 -1,12 -4,18h4", "M4,3v18", "M20,3v18"]),
    "shutter": ("Roller shutter", "Shades", [rect(3, 3, 18, 18, 1.5), "M3,7h18", "M3,11h18", "M3,15h18"]),
    "window": ("Window", "Shades", [rect(4, 2, 16, 20, 1.5), "M12,2v20", "M4,12h16"]),
    "garage": ("Garage", "Shades", ["M3,21V9l9,-6l9,6v12", "M7,21v-9h10v9", "M7,15h10", "M7,18h10"]),
    "gate": ("Gate", "Shades", ["M3,21V5", "M21,21V5", "M3,9h18", "M3,17h18", "M7,9v8", "M11,9v8", "M15,9v8", "M19,9v8"]),
    "door": ("Door", "Shades", ["M5,21V4a1,1 0 0,1 1,-1h12a1,1 0 0,1 1,1v17", "M3,21h18", circle(15, 12, 0.6)]),
    "lock": ("Lock", "Shades", [rect(4, 11, 16, 10, 2), "M8,11V7a4,4 0 0,1 8,0v4", "M12,15v2"]),
    "shield": ("Security", "Shades", ["M12,22s8,-4 8,-10V5l-8,-3l-8,3v7c0,6 8,10 8,10z", "M9,12l2,2l4,-4"]),
    "doorbell": ("Doorbell", "Shades", [rect(7, 2, 10, 20, 3), circle(12, 8, 2), circle(12, 15.5, 2.5)]),
    # ------------------------------------------------------------ rooms & home
    "home": ("Home", "Home", ["M3,10.5l9,-7.5l9,7.5", "M5,9v12h14V9", "M10,21v-6h4v6"]),
    "sofa": ("Lounge", "Home", ["M4,10V7a2,2 0 0,1 2,-2h12a2,2 0 0,1 2,2v3", "M2,12a2,2 0 0,1 4,0v3h12v-3a2,2 0 0,1 4,0v5a2,2 0 0,1 -2,2H4a2,2 0 0,1 -2,-2z", "M5,19v2", "M19,19v2"]),
    "bed": ("Bedroom", "Home", ["M2,20V5", "M2,17h20v3", "M22,17v-5a3,3 0 0,0 -3,-3h-8v8", circle(6.5, 11.5, 2)]),
    "kitchen": ("Kitchen", "Home", ["M5,2v8a2,2 0 0,0 4,0V2", "M7,2v20", "M17,22V2c-2.5,1 -4,4 -4,8h4"]),
    "dining": ("Dining", "Home", [circle(12, 12, 6), "M3,3v6a1.5,1.5 0 0,0 3,0V3", "M4.5,9v12", "M20,3v18", "M20,3c-1.5,1 -2,3 -2,6h2"]),
    "bath": ("Bathroom", "Home", ["M4,12h17v3a5,5 0 0,1 -5,5H8a5,5 0 0,1 -5,-5v-3", "M6,12V5a2,2 0 0,1 4,0", "M7,20l-1,2", "M17,20l1,2"]),
    "office": ("Office", "Home", [rect(2, 4, 20, 13, 1.5), "M8,21h8", "M12,17v4"]),
    "pool": ("Pool", "Home", ["M2,17c2,1.3 4,1.3 6,0s4,-1.3 6,0s4,1.3 6,0", "M2,21c2,1.3 4,1.3 6,0s4,-1.3 6,0s4,1.3 6,0", "M8,14V5a2,2 0 0,1 4,0", "M16,14V5a2,2 0 0,1 4,0", "M8,9h8"]),
    "garden": ("Garden", "Home", ["M11,20A7,7 0 0,1 9.8,6.1C15.5,5 17,4.5 19,2c1,2 2,4.2 2,8c0,5.5 -4.8,10 -10,10z", "M2,21c0,-3 1.9,-5.4 5.1,-6.2C9.5,14.2 12,13 13,11"]),
    "sprinkler": ("Irrigation", "Home", ["M12,2.5l4.5,6.5a5.5,5.5 0 1,1 -9,0z", "M4,20h16", "M12,17v3"]),
    "car": ("Car", "Home", ["M5,17h14v-5l-2,-5H7l-2,5z", "M3,12h18", circle(7.5, 17, 2), circle(16.5, 17, 2)]),
    "wine": ("Bar", "Home", ["M8,2h8l-1,8a3,3 0 0,1 -6,0z", "M12,13v8", "M8,21h8"]),
    "coffee": ("Coffee", "Home", ["M4,8h13v7a5,5 0 0,1 -5,5H9a5,5 0 0,1 -5,-5z", "M17,10h1.5a2.5,2.5 0 0,1 0,5H17", "M8,2v3", "M12,2v3"]),
    "gym": ("Gym", "Home", ["M6.5,6.5v11", "M17.5,6.5v11", "M3,9v6", "M21,9v6", "M6.5,12h11"]),
    # ------------------------------------------------------------ everyday
    "power": ("Power", "General", ["M12,2v10", "M18.4,6.6a9,9 0 1,1 -12.8,0"]),
    "plug": ("Plug", "General", ["M9,2v5", "M15,2v5", "M6,7h12v4a6,6 0 0,1 -12,0z", "M12,17v5"]),
    "bolt": ("Energy", "General", ["M13,2L4,14h7l-1,8l9,-12h-7z"]),
    "battery": ("Battery", "General", [rect(2, 7, 18, 10, 2), "M22,11v2", "M6,10v4", "M10,10v4"]),
    "star": ("Favourite", "General", ["M12,3l2.7,5.6l6.1,0.9l-4.4,4.3l1,6.1l-5.4,-2.9l-5.4,2.9l1,-6.1l-4.4,-4.3l6.1,-0.9z"]),
    "heart": ("Heart", "General", ["M12,20s-8,-4.8 -8,-10.5A4.5,4.5 0 0,1 12,6.6A4.5,4.5 0 0,1 20,9.5C20,15.2 12,20 12,20z"]),
    "bell": ("Alerts", "General", ["M6,9a6,6 0 0,1 12,0c0,6 3,8 3,8H3s3,-2 3,-8", "M10.3,21a1.9,1.9 0 0,0 3.4,0"]),
    "clock": ("Timer", "General", [circle(12, 12, 9.5), "M12,7v5l3,2"]),
    "calendar": ("Schedule", "General", [rect(3, 4, 18, 18, 2), "M3,10h18", "M8,2v4", "M16,2v4"]),
    "wifi": ("Wi-Fi", "General", ["M5,12.5a10,10 0 0,1 14,0", "M8.5,16a5,5 0 0,1 7,0", "M2,9a15,15 0 0,1 20,0", "M12,20h0.01"]),
    "settings": ("Settings", "General", [rect(2, 4, 20, 7, 3.5), circle(17.5, 7.5, 1.8), rect(2, 13, 20, 7, 3.5), circle(6.5, 16.5, 1.8)]),
    "remote": ("Remote", "General", [rect(7, 2, 10, 20, 3), circle(12, 7.5, 2), "M10,13h0.01", "M14,13h0.01", "M10,16.5h0.01", "M14,16.5h0.01"]),
    "phone": ("Phone", "General", [rect(6, 2, 12, 20, 2.5), "M11,18h2"]),
    "grid": ("All / more", "General", [rect(3, 3, 7, 7, 1.5), rect(14, 3, 7, 7, 1.5), rect(3, 14, 7, 7, 1.5), rect(14, 14, 7, 7, 1.5)]),
}

# Solid icons for cinema lighting scenes: name: (label, group, path). From Material Design Icons
# (pictogrammers.com, Apache License 2.0).
SOLID: dict[str, tuple[str, str, str]] = {
    "spider": ("Spider", "Scenes", "M21.29 16.71L22.71 15.29L19.5 12.11L16.5 11.26L18.41 11L22.6 7.8L21.4 6.2L17.59 9.05L14.91 9.5L18.11 6.31L17 1.76L15 2.24L15.86 5.69L14.76 6.83A3 3 0 0 0 9.24 6.83L8.11 5.69L9 2.24L7 1.76L5.89 6.31L9.09 9.5L6.4 9.05L2.6 6.2L1.4 7.8L5.6 11L7.46 11.31L4.46 12.16L1.29 15.29L2.71 16.71L5.5 13.89L7.87 13.22L4 16.54V22H6V17.46L7.56 16.12A4.5 4.5 0 0 0 16.44 16.12L18 17.46V22H20V16.54L16.13 13.22L18.5 13.89Z"),
    "bat": ("Bat", "Scenes", "M0.75,8C0.75,8 5,7 8,9C8,9 8.5,12.75 10.5,12.75V11C10.5,11 11,12 12,12C13,12 13.5,11 13.5,11V12.75C15.5,12.75 16,9 16,9C19,7 23.25,8 23.25,8C21.25,9 21,12.5 21,12.5C17,12.5 17,15.75 17,15.75C12,14.75 12,18.5 12,18.5C12,18.5 12,14.75 7,15.75C7,15.75 7,12.5 3,12.5C3,12.5 2.75,9 0.75,8Z"),
    "robot": ("Robot", "Scenes", "M12,2A2,2 0 0,1 14,4C14,4.74 13.6,5.39 13,5.73V7H14A7,7 0 0,1 21,14H22A1,1 0 0,1 23,15V18A1,1 0 0,1 22,19H21V20A2,2 0 0,1 19,22H5A2,2 0 0,1 3,20V19H2A1,1 0 0,1 1,18V15A1,1 0 0,1 2,14H3A7,7 0 0,1 10,7H11V5.73C10.4,5.39 10,4.74 10,4A2,2 0 0,1 12,2M7.5,13A2.5,2.5 0 0,0 5,15.5A2.5,2.5 0 0,0 7.5,18A2.5,2.5 0 0,0 10,15.5A2.5,2.5 0 0,0 7.5,13M16.5,13A2.5,2.5 0 0,0 14,15.5A2.5,2.5 0 0,0 16.5,18A2.5,2.5 0 0,0 19,15.5A2.5,2.5 0 0,0 16.5,13Z"),
    "arm": ("Strong arm", "Scenes", "M3 18.34C3 18.34 4 7.09 7 3L12 4L11 7.09H9V14.25H10C12 11.18 16.14 10.06 18.64 11.18C21.94 12.71 21.64 17.32 18.64 19.36C16.24 21 9 22.43 3 18.34Z"),
    "lightning": ("Lightning", "Scenes", "M11 15H6L13 1V9H18L11 23V15Z"),
    "matrix": ("Code", "Scenes", "M2,2H6V4H4V20H6V22H2V2M20,4H18V2H22V22H18V20H20V4M9,5H10V10H11V11H8V10H9V6L8,6.5V5.5L9,5M15,13H16V18H17V19H14V18H15V14L14,14.5V13.5L15,13M9,13C10.1,13 11,14.34 11,16C11,17.66 10.1,19 9,19C7.9,19 7,17.66 7,16C7,14.34 7.9,13 9,13M9,14C8.45,14 8,14.9 8,16C8,17.1 8.45,18 9,18C9.55,18 10,17.1 10,16C10,14.9 9.55,14 9,14M15,5C16.1,5 17,6.34 17,8C17,9.66 16.1,11 15,11C13.9,11 13,9.66 13,8C13,6.34 13.9,5 15,5M15,6C14.45,6 14,6.9 14,8C14,9.1 14.45,10 15,10C15.55,10 16,9.1 16,8C16,6.9 15.55,6 15,6Z"),
    "waves": ("Waves", "Scenes", "M20,12H22V14H20C18.62,14 17.26,13.65 16,13C13.5,14.3 10.5,14.3 8,13C6.74,13.65 5.37,14 4,14H2V12H4C5.39,12 6.78,11.53 8,10.67C10.44,12.38 13.56,12.38 16,10.67C17.22,11.53 18.61,12 20,12M20,6H22V8H20C18.62,8 17.26,7.65 16,7C13.5,8.3 10.5,8.3 8,7C6.74,7.65 5.37,8 4,8H2V6H4C5.39,6 6.78,5.53 8,4.67C10.44,6.38 13.56,6.38 16,4.67C17.22,5.53 18.61,6 20,6M20,18H22V20H20C18.62,20 17.26,19.65 16,19C13.5,20.3 10.5,20.3 8,19C6.74,19.65 5.37,20 4,20H2V18H4C5.39,18 6.78,17.53 8,16.67C10.44,18.38 13.56,18.38 16,16.67C17.22,17.53 18.61,18 20,18Z"),
    "sunset": ("Sunset", "Scenes", "M3,12H7A5,5 0 0,1 12,7A5,5 0 0,1 17,12H21A1,1 0 0,1 22,13A1,1 0 0,1 21,14H3A1,1 0 0,1 2,13A1,1 0 0,1 3,12M5,16H19A1,1 0 0,1 20,17A1,1 0 0,1 19,18H5A1,1 0 0,1 4,17A1,1 0 0,1 5,16M17,20A1,1 0 0,1 18,21A1,1 0 0,1 17,22H7A1,1 0 0,1 6,21A1,1 0 0,1 7,20H17M15,12A3,3 0 0,0 12,9A3,3 0 0,0 9,12H15M12,2L14.39,5.42C13.65,5.15 12.84,5 12,5C11.16,5 10.35,5.15 9.61,5.42L12,2M3.34,7L7.5,6.65C6.9,7.16 6.36,7.78 5.94,8.5C5.5,9.24 5.25,10 5.11,10.79L3.34,7M20.65,7L18.88,10.79C18.74,10 18.47,9.23 18.05,8.5C17.63,7.78 17.1,7.15 16.5,6.64L20.65,7Z"),
    "siren": ("Siren", "Scenes", "M6,6.9L3.87,4.78L5.28,3.37L7.4,5.5L6,6.9M13,1V4H11V1H13M20.13,4.78L18,6.9L16.6,5.5L18.72,3.37L20.13,4.78M4.5,10.5V12.5H1.5V10.5H4.5M19.5,10.5H22.5V12.5H19.5V10.5M6,20H18A2,2 0 0,1 20,22H4A2,2 0 0,1 6,20M12,5A6,6 0 0,1 18,11V19H6V11A6,6 0 0,1 12,5Z"),
    "pine_tree": ("Christmas tree", "Scenes", "M10,21V18H3L8,13H5L10,8H7L12,3L17,8H14L19,13H16L21,18H14V21H10Z"),
    "city": ("City", "Scenes", "M19,9V7A2,2 0 0,0 17,5H16V2H14V5H13A2,2 0 0,0 11,7V9A2,2 0 0,0 9,11V12H5A2,2 0 0,0 3,14V22H6V20H8V22H12V20H14V22H16V20H18V22H21V11A2,2 0 0,0 19,9M8,18H6V16H8V18M14,18H12V16H14V18M14,14H12V12H14V14M13,9V7H17V9H13M18,18H16V16H18V18M18,14H16V12H18V14Z"),
    "crown": ("Crown", "Scenes", "M5 16L3 5L8.5 10L12 4L15.5 10L21 5L19 16H5M19 19C19 19.6 18.6 20 18 20H6C5.4 20 5 19.6 5 19V18H19V19Z"),
    "rocket": ("Rocket", "Scenes", "M13.13 22.19L11.5 18.36C13.07 17.78 14.54 17 15.9 16.09L13.13 22.19M5.64 12.5L1.81 10.87L7.91 8.1C7 9.46 6.22 10.93 5.64 12.5M21.61 2.39C21.61 2.39 16.66 .269 11 5.93C8.81 8.12 7.5 10.53 6.65 12.64C6.37 13.39 6.56 14.21 7.11 14.77L9.24 16.89C9.79 17.45 10.61 17.63 11.36 17.35C13.5 16.53 15.88 15.19 18.07 13C23.73 7.34 21.61 2.39 21.61 2.39M14.54 9.46C13.76 8.68 13.76 7.41 14.54 6.63S16.59 5.85 17.37 6.63C18.14 7.41 18.15 8.68 17.37 9.46C16.59 10.24 15.32 10.24 14.54 9.46M8.88 16.53L7.47 15.12L8.88 16.53M6.24 22L9.88 18.36C9.54 18.27 9.21 18.12 8.91 17.91L4.83 22H6.24M2 22H3.41L8.18 17.24L6.76 15.83L2 20.59V22M2 19.17L6.09 15.09C5.88 14.79 5.73 14.47 5.64 14.12L2 17.76V19.17Z"),
    "ghost": ("Ghost", "Scenes", "M12,2A9,9 0 0,0 3,11V22L6,19L9,22L12,19L15,22L18,19L21,22V11A9,9 0 0,0 12,2M9,8A2,2 0 0,1 11,10A2,2 0 0,1 9,12A2,2 0 0,1 7,10A2,2 0 0,1 9,8M15,8A2,2 0 0,1 17,10A2,2 0 0,1 15,12A2,2 0 0,1 13,10A2,2 0 0,1 15,8Z"),
    "pumpkin": ("Pumpkin", "Scenes", "M6.5,6C7.47,6 8.37,6.5 9.11,7.38C9.66,6.79 10.31,6.36 11,6.15V4A2,2 0 0,1 13,2H15V4H13V6.15C13.69,6.36 14.34,6.79 14.89,7.38C15.63,6.5 16.53,6 17.5,6C20,6 22,9.36 22,13.5C22,17.64 20,21 17.5,21C16.53,21 15.63,20.5 14.89,19.62C14.08,20.5 13.08,21 12,21C10.92,21 9.92,20.5 9.11,19.62C8.37,20.5 7.47,21 6.5,21C4,21 2,17.64 2,13.5C2,9.36 4,6 6.5,6M9,10L7.75,12.25H10.25L9,10M15,10L13.75,12.25H16.25L15,10M8,17H10L11,16L12,17H14L15,16L16,17L17.5,14L13.92,14.62L13,16L12,15H10L9,16L8,15L6,14L8,17Z"),
    "party": ("Party", "Scenes", "M14.53 1.45L13.45 2.53L15.05 4.13C15.27 4.38 15.38 4.67 15.38 5S15.27 5.64 15.05 5.86L11.5 9.47L12.5 10.55L16.13 6.94C16.66 6.35 16.92 5.7 16.92 5C16.92 4.3 16.66 3.64 16.13 3.05L14.53 1.45M10.55 3.47L9.47 4.55L10.08 5.11C10.3 5.33 10.41 5.63 10.41 6S10.3 6.67 10.08 6.89L9.47 7.45L10.55 8.53L11.11 7.92C11.64 7.33 11.91 6.69 11.91 6C11.91 5.28 11.64 4.63 11.11 4.03L10.55 3.47M21 5.06C20.31 5.06 19.67 5.33 19.08 5.86L13.45 11.5L14.53 12.5L20.11 6.94C20.36 6.69 20.66 6.56 21 6.56S21.64 6.69 21.89 6.94L22.5 7.55L23.53 6.47L22.97 5.86C22.38 5.33 21.72 5.06 21 5.06M7 8L2 22L16 17L7 8M19 11.06C18.3 11.06 17.66 11.33 17.06 11.86L15.47 13.45L16.55 14.53L18.14 12.94C18.39 12.69 18.67 12.56 19 12.56C19.33 12.56 19.63 12.69 19.88 12.94L21.5 14.53L22.55 13.5L20.95 11.86C20.36 11.33 19.7 11.06 19 11.06Z"),
    "swords": ("Swords", "Scenes", "M6.2,2.44L18.1,14.34L20.22,12.22L21.63,13.63L19.16,16.1L22.34,19.28C22.73,19.67 22.73,20.3 22.34,20.69L21.63,21.4C21.24,21.79 20.61,21.79 20.22,21.4L17,18.23L14.56,20.7L13.15,19.29L15.27,17.17L3.37,5.27V2.44H6.2M15.89,10L20.63,5.26V2.44H17.8L13.06,7.18L15.89,10M10.94,15L8.11,12.13L5.9,14.34L3.78,12.22L2.37,13.63L4.84,16.1L1.66,19.29C1.27,19.68 1.27,20.31 1.66,20.7L2.37,21.41C2.76,21.8 3.39,21.8 3.78,21.41L7,18.23L9.44,20.7L10.85,19.29L8.73,17.17L10.94,15Z"),
    "skull": ("Skull", "Scenes", "M12,2A9,9 0 0,0 3,11C3,14.03 4.53,16.82 7,18.47V22H9V19H11V22H13V19H15V22H17V18.46C19.47,16.81 21,14 21,11A9,9 0 0,0 12,2M8,11A2,2 0 0,1 10,13A2,2 0 0,1 8,15A2,2 0 0,1 6,13A2,2 0 0,1 8,11M16,11A2,2 0 0,1 18,13A2,2 0 0,1 16,15A2,2 0 0,1 14,13A2,2 0 0,1 16,11M12,14L13.5,17H10.5L12,14Z"),
}

VECTOR = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<!-- Generated by tools/make_icon_library.py — edit there, not here. -->\n'
    '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
    '    android:width="24dp" android:height="24dp"\n'
    '    android:viewportWidth="24" android:viewportHeight="24">\n{paths}</vector>\n'
)
PATH = (
    '    <path android:pathData="{d}" android:fillColor="#00000000" android:strokeColor="#FFFFFFFF" '
    'android:strokeWidth="1.8" android:strokeLineCap="round" android:strokeLineJoin="round" />\n'
)
SOLID_PATH = '    <path android:pathData="{d}" android:fillColor="#FFFFFFFF" />\n'


# Realistic icons (tools/realistic/icons.svg.html → PNGs by tools/realistic/render.js):
# their group in the Composer's list. Labels come from each icon's caption.
REAL_GROUPS = {
    "Watch": "tv screen projector bluray movie popcorn streamer media_box satellite game cctv sport",
    "Listen": "music speaker ceiling_speaker soundbar subwoofer amp headphones radio turntable mic smart_speaker",
    "Lights": "bulb downlight pendant floor_lamp led_strip scene",
    "Comfort": "aircon thermostat fan fireplace heater",
    "Shades": "blinds curtains shutter garage gate door lock alarm doorbell",
    "Home": "home sofa bed kitchen pool garden bar gym coffee",
    "General": "star power plug energy",
}


def realistic() -> dict[str, dict[str, str]]:
    """name -> {label, group} for every rendered realistic icon, in the Composer's order."""
    html = (ROOT / "tools/realistic/icons.svg.html").read_text()
    captions = dict(re.findall(r'<figure data-name="([a-z0-9_]+)">.*?<figcaption>(.*?)</figcaption>', html, re.S))
    rendered = {p.stem[5:] for p in (ROOT / "android/app/src/main/res/drawable-nodpi").glob("real_*.png")}
    out: dict[str, dict[str, str]] = {}
    for group, names in REAL_GROUPS.items():
        for name in names.split():
            if name in captions and name in rendered:
                out[f"real_{name}"] = {"label": captions[name], "group": f"Realistic · {group}"}
    missing = (set(captions) & rendered) - {k[5:] for k in out}
    if missing:
        raise SystemExit(f"Add these realistic icons to REAL_GROUPS: {sorted(missing)}")
    return out


def main() -> None:
    res = ROOT / "android/app/src/main/res/drawable"
    for old in res.glob("lib_*.xml"):
        old.unlink()
    for name, (_, _, paths) in ICONS.items():
        (res / f"lib_{name}.xml").write_text(VECTOR.format(paths="".join(PATH.format(d=d) for d in paths)))

    for name, (_, _, path) in SOLID.items():
        (res / f"lib_{name}.xml").write_text(VECTOR.format(paths=SOLID_PATH.format(d=path)))

    # Realistic (full colour, PNG) first, then the line icons (tinted like the app's own).
    lib = realistic()
    lib.update({name: {"label": label, "group": f"Line · {group}"} for name, (label, group, _) in ICONS.items()})
    lib.update({name: {"label": label, "group": f"Solid · {group}"} for name, (label, group, _) in SOLID.items()})
    (ROOT / "custom_components/ar_remote/icon_library.py").write_text(
        '"""Built-in icons the remote has (generated by tools/make_icon_library.py)."""\n\n'
        "# name -> {label, group}. Stored as \"icon:<name>\". real_<name>: drawable-nodpi/real_<name>.png,\n"
        "# shown in its own colours; any other name: drawable/lib_<name>, a line icon tinted like the app's.\n"
        f"ICON_LIBRARY: dict[str, dict[str, str]] = {json.dumps(lib, indent=4, ensure_ascii=False)}\n"
    )

    cells = "".join(
        f'<figure><svg viewBox="0 0 24 24" aria-hidden="true">'
        + "".join(f'<path d="{d}"/>' for d in paths)
        + f"</svg><figcaption>{label}<small>{name}</small></figcaption></figure>"
        for name, (label, _, paths) in ICONS.items()
    ) + "".join(
        f'<figure><svg viewBox="0 0 24 24" aria-hidden="true" style="fill:#E6E9EE;stroke:none"><path d="{path}"/></svg>'
        f"<figcaption>{label}<small>{name}</small></figcaption></figure>"
        for name, (label, _, path) in SOLID.items()
    )
    (ROOT / "tools/icon_library.html").write_text(
        "<!doctype html><meta charset=utf-8><title>AR Remote icons</title><style>"
        "body{margin:0;padding:24px;background:#0E1116;color:#E6E9EE;font:13px Inter,Roboto,sans-serif}"
        "main{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:18px 8px}"
        "figure{margin:0;display:flex;flex-direction:column;align-items:center;gap:8px}"
        "svg{width:56px;height:56px;fill:none;stroke:#E6E9EE;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}"
        "figcaption{text-align:center;line-height:1.3}small{display:block;color:#7D8693;font-size:11px}"
        f"</style><main>{cells}</main>"
    )
    print(f"{len(ICONS)} line icons, {len(SOLID)} solid icons, {len(lib) - len(ICONS) - len(SOLID)} realistic icons listed")


if __name__ == "__main__":
    main()
