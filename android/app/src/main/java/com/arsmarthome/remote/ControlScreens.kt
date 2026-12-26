package com.arsmarthome.remote

import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.widget.LinearLayout
import org.json.JSONObject

/** Pick between several Watch or Listen activities. */
class SourcesScreen(host: Host, private val kind: String) : Screen(host) {
    override val name = "sources"
    override val parent: (() -> Screen) = { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        val active = host.activeActivity()?.id
        val tiles = room.activitiesOf(kind).map { act -> tile(act, act.id == active) }
        val ask = if (kind == "listen") "What do you want to listen to?" else "What do you want to watch?"
        return page(
            header(room.name, if (kind == "listen") "Listen" else "Watch"),
            ctx.label(ask, 15f, Palette.soft),
            grid(tiles, 3, 12),
            scroll = true,
        )
    }

    private val iconsOnly get() = host.project?.device?.homeStyle == "icons"

    /**
     * Round logo (C4-style) and its name. Tapping the one that's playing just opens
     * its screen — Home Assistant doesn't re-run it; another one only switches sources.
     */
    private fun tile(act: Activity, on: Boolean): View {
        val col = ctx.column().apply {
            gravity = Gravity.CENTER_HORIZONTAL
            background = ctx.focusBg(android.graphics.Color.TRANSPARENT, 24)
            setPadding(ctx.dp(4), ctx.dp(8), ctx.dp(4), ctx.dp(8))
            tag = "act-${act.id}"
            contentDescription = if (on) "${act.name}, playing" else act.name
            clickable { host.startRoomActivity(act) }
        }
        // Icons only: just the logo, its tile cut away, a bit bigger.
        val size = if (iconsOnly) 104 else 92
        val lib = ctx.libraryIcon(act.logo)
        val bmp = if (lib == 0) host.logoCut(act) else null
        val art = android.widget.ImageView(ctx).apply {
            if (bmp != null) {
                setImageBitmap(bmp)
                scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
                val pad = if (iconsOnly) 0 else ctx.dp(18)
                setPadding(pad, pad, pad, pad)
            } else {
                setImageResource(if (lib != 0) lib else if (kind == "listen") R.drawable.ic_listen else R.drawable.ic_watch)
                // Realistic icons keep their colours; line icons are tinted like the app's own.
                val real = isRealIcon(act.logo)
                if (!real) imageTintList = android.content.res.ColorStateList.valueOf(if (on) Palette.accent else Palette.text)
                scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
                val pad = ctx.dp(if (iconsOnly) (if (real) 0 else 14) else if (real) 16 else 24)
                setPadding(pad, pad, pad, pad)
            }
            if (!iconsOnly) {
                background = ctx.bubble(on, size)
                clipToOutline = true
                if (!Palette.residence) elevation = ctx.dp(6).toFloat()
            }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        col.addView(art, LinearLayout.LayoutParams(ctx.dp(size), ctx.dp(size)))
        col.addView(ctx.label(act.name, 15f, bold = true).apply {
            gravity = Gravity.CENTER
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(0, ctx.dp(10), 0, 0)
        }, matchWrap())
        col.addView(ctx.label(if (on) "Playing" else " ", 11f, Palette.accent, bold = true, caps = true).apply {
            gravity = Gravity.CENTER
            setPadding(0, ctx.dp(3), 0, 0)
        }, matchWrap())
        return col
    }
}

/** Room list. */
class RoomsScreen(host: Host) : Screen(host) {
    override val name = "rooms"
    // The main page: nothing behind it.
    override val parent: (() -> Screen)? = null

    override fun build(): View {
        val project = host.project ?: return page(empty("Not programmed"))
        val rows = project.rooms.map { room ->
            val act = room.activity(host.live.roomActivity[room.id])
            ctx.row(16).apply {
                background = ctx.focusBg(if (room.id == host.room?.id) Palette.raised else Palette.surface, 20)
                setPadding(ctx.dp(20), ctx.dp(24), ctx.dp(20), ctx.dp(24))
                minimumHeight = ctx.dp(84)
                tag = "room-${room.id}"
                addView(ctx.icon(R.drawable.ic_home, if (act != null) Palette.accent else Palette.muted, 28))
                addView(ctx.label(room.name, 22f, bold = true).apply { maxLines = 1 }, weighted())
                addView(ctx.label(act?.name ?: "Off", 16f, if (act != null) Palette.accent else Palette.muted))
                clickable { host.selectRoom(room.id); host.home() }
            }
        }
        return page(header("Choose a room", "Rooms", back = null), *rows.toTypedArray(), scroll = true)
    }
}

/** Scenes + every load. UP/DOWN picks a load, LEFT/RIGHT dims, OK toggles. */
class LightsScreen(host: Host, private val from: (() -> Screen)? = null) : Screen(host) {
    override val name = "lights"
    override val parent: (() -> Screen) = from ?: { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        // Opened from a Watch screen: back returns there, not to the room home.
        val back: () -> Unit = if (from != null) ({ host.show(from.invoke()) }) else ({ host.home() })
        val parts = mutableListOf<View>(header(room.name, "Lights", back))
        if (room.scenes.isNotEmpty()) {
            parts += ctx.section("Scenes")
            parts += grid(room.scenes.map { s ->
                ctx.keyButton(s.name) { host.send("run", "entity" to s.entity) }.apply { tag = "scene-${s.entity}" }
            }, 3, 8)
        }
        if (room.lights.isNotEmpty()) {
            parts += ctx.section("Lights and switches")
            room.lights.forEach { parts += lightRow(it) }
            parts += ctx.label("Tap to switch · drag the bar to dim · Left / Right dims", 12f, Palette.muted).apply {
                gravity = Gravity.CENTER
            }
        }
        return page(*parts.toTypedArray(), scroll = true)
    }

    private fun level(light: LightItem): Int {
        val st = host.live.get(light.entity) ?: return 0
        if (st.optString("s") != "on") return 0
        return st.optInt("b", 100)
    }

    private fun lightRow(light: LightItem): View {
        val lvl = level(light)
        val col = ctx.column(10).apply {
            background = ctx.focusBg(Palette.surface, 16)
            setPadding(ctx.dp(16), ctx.dp(14), ctx.dp(16), ctx.dp(14))
            tag = "light:${light.entity}"
            clickable { toggle(light) }
        }
        val top = ctx.row()
        top.addView(ctx.label(light.name, 17f, bold = true).apply { maxLines = 1 }, weighted())
        val status = ctx.label(if (lvl > 0) (if (light.dimmable) "$lvl%" else "On") else "Off", 15f, if (lvl > 0) Palette.accent else Palette.soft)
        top.addView(status)
        col.addView(top, matchWrap())
        if (light.dimmable) {
            // Drag with a finger; tap the rest of the row to switch on / off.
            col.addView(DimmerView(ctx, lvl) { level, final ->
                status.text = if (level > 0) "$level%" else "Off"
                if (final) {
                    // Redraw after the touch has finished, not in the middle of it.
                    android.os.Handler(android.os.Looper.getMainLooper()).post { optimistic(light.entity, level) }
                }
                host.send("light", "entity" to light.entity, "action" to "set", "brightness" to level)
            }, matchWrap())
        }
        return col
    }

    private fun toggle(light: LightItem) {
        val on = level(light) > 0
        optimistic(light.entity, if (on) 0 else 100)
        host.send("light", "entity" to light.entity, "action" to "toggle")
    }

    private fun dim(light: LightItem, delta: Int) {
        val target = (level(light) + delta).coerceIn(0, 100)
        optimistic(light.entity, target)
        host.send("light", "entity" to light.entity, "action" to "set", "brightness" to target)
    }

    private fun optimistic(entity: String, level: Int) {
        host.live.entities[entity] = JSONObject().put("s", if (level > 0) "on" else "off").put("b", level)
        host.refreshNow()
    }

    override fun onKey(key: Key, event: KeyEvent): Boolean {
        if (key != Key.LEFT && key != Key.RIGHT) return false
        val tag = (ctx as? android.app.Activity)?.currentFocus?.tag as? String ?: return false
        if (!tag.startsWith("light:")) return false
        val light = host.room?.lights?.firstOrNull { it.entity == tag.removePrefix("light:") } ?: return false
        if (!light.dimmable) return true
        dim(light, if (key == Key.RIGHT) 10 else -10)
        return true
    }
}

/** Cinema lighting: the room's colour scenes, one press each. The one that is on has the ring. */
class CinemaScreen(host: Host, private val from: (() -> Screen)? = null) : Screen(host) {
    override val name = "cinema"
    override val parent: (() -> Screen) = from ?: { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        val back: () -> Unit = if (from != null) ({ host.show(from.invoke()) }) else ({ host.home() })
        val cinema = room.cinema ?: return page(header(room.name, "Cinema lighting", back), empty("No scenes in this room"))
        val now = host.live.roomScene[room.id]
        return page(
            header(room.name, "${cinema.name} lighting", back),
            ctx.label("Select your ${cinema.name.lowercase()} atmosphere", 15f, Palette.soft),
            grid(cinema.scenes.map { tile(room, it, it.id == now) }, 3, 12),
            scroll = true,
        )
    }

    private fun tile(room: Room, scene: CinemaScene, on: Boolean): View {
        val col = ctx.column().apply {
            gravity = Gravity.CENTER_HORIZONTAL
            background = ctx.focusBg(android.graphics.Color.TRANSPARENT, 24)
            setPadding(ctx.dp(2), ctx.dp(6), ctx.dp(2), ctx.dp(6))
            tag = "cinema-${scene.id}"
            contentDescription = if (on) "${scene.name}, on" else scene.name
            clickable {
                host.live.roomScene[room.id] = scene.id // optimistic; HA confirms via state push
                host.send("cinema", "scene" to scene.id)
                host.refreshNow()
            }
        }
        val lib = ctx.libraryIcon(scene.icon)
        val real = lib != 0 && isRealIcon(scene.icon)
        val glyph = ctx.homeGlyph(null, if (lib != 0) lib else R.drawable.lib_scene, false, if (real) 52 else 34, tint = !real)
        val bubble = android.widget.FrameLayout(ctx).apply { background = ctx.sceneBubble(scene.colors, on, 80) }
        bubble.addView(glyph, android.widget.FrameLayout.LayoutParams(glyph.layoutParams.width, glyph.layoutParams.height, Gravity.CENTER))
        col.addView(bubble, LinearLayout.LayoutParams(ctx.dp(80), ctx.dp(80)))
        col.addView(ctx.label(scene.name, 15f, if (on) Palette.accent else Palette.text, bold = true).apply {
            gravity = Gravity.CENTER
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(0, ctx.dp(8), 0, 0)
        }, matchWrap())
        return col
    }
}

/** One climate entity: big temperature, setpoint, modes. */
class ComfortScreen(host: Host, private val from: (() -> Screen)? = null) : Screen(host) {
    override val name = "comfort"
    override val parent: (() -> Screen) = from ?: { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        val climate = room.climate ?: return page(header(room.name, "Comfort"), empty("No climate in this room"))
        val st = host.live.get(climate.entity) ?: JSONObject()
        val mode = st.optString("s", "off")

        val big = ctx.column(4).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            background = ctx.rounded(Palette.surface, 20)
            setPadding(ctx.dp(16), ctx.dp(22), ctx.dp(16), ctx.dp(22))
        }
        big.addView(ctx.label("Inside", 13f, Palette.muted))
        big.addView(ctx.label(if (st.has("c") && !st.isNull("c")) "${"%.1f".format(st.optDouble("c"))}°" else "—", 44f, bold = true))
        big.addView(ctx.label(climate.name, 14f, Palette.muted))

        val setRow = ctx.row(14).apply { gravity = Gravity.CENTER }
        setRow.addView(ctx.keyButton("–") { host.send("climate", "entity" to climate.entity, "action" to "temp_down") }.apply {
            tag = "temp-down"; textSize = 26f
        }, weighted(1f, ctx.dp(64)))
        val target = ctx.column(2).apply { gravity = Gravity.CENTER }
        target.addView(ctx.label("Set to", 12f, Palette.muted, caps = true))
        target.addView(ctx.label(if (st.has("t") && !st.isNull("t")) "${"%.0f".format(st.optDouble("t"))}°" else "—", 30f, Palette.accent, bold = true))
        setRow.addView(target, weighted(1.2f))
        setRow.addView(ctx.keyButton("+") { host.send("climate", "entity" to climate.entity, "action" to "temp_up") }.apply {
            tag = "temp-up"; textSize = 26f
        }, weighted(1f, ctx.dp(64)))

        val modes = st.optJSONArray("modes")?.strings()?.takeIf { it.isNotEmpty() } ?: listOf("off", "cool", "heat", "auto")
        val chips = modes.map { m ->
            ctx.pill(m.replace('_', ' ').replaceFirstChar { it.uppercase() }, m == mode) {
                host.send("climate", "entity" to climate.entity, "action" to "mode", "value" to m)
            }.apply { tag = "mode-$m" }
        }
        val back: () -> Unit = if (from != null) ({ host.show(from.invoke()) }) else ({ host.home() })

        // On / off in one press (the unit comes back in the mode it was in).
        val on = mode != "off" && mode != "unavailable" && mode != "unknown" && mode.isNotEmpty()
        val power = ctx.keyButton(if (on) "Turn off" else "Turn on", active = on) {
            host.send("climate", "entity" to climate.entity, "action" to "power")
        }.apply { tag = "climate-power" }

        val parts = mutableListOf(header(room.name, "Comfort", back), big, setRow, power, ctx.section("Mode"), grid(chips, 3, 8))
        // Fan speed, swing and preset: each shown only when this unit has it.
        listOf(
            Triple("Fan speed", "fan", "fans"),
            Triple("Swing", "swing", "swings"),
            Triple("Swing left / right", "swing_h", "swings_h"),
            Triple("Preset", "preset", "presets"),
        ).forEach { (title, key, listKey) ->
            val options = st.optJSONArray(listKey)?.strings()?.filter { it.isNotEmpty() } ?: emptyList()
            if (options.isEmpty()) return@forEach
            val current = st.optString(key, "")
            parts += ctx.section(title)
            parts += grid(options.map { o ->
                ctx.pill(o.replace('_', ' ').replaceFirstChar { it.uppercase() }, o == current) {
                    host.send("climate", "entity" to climate.entity, "action" to key, "value" to o)
                }.apply { tag = "$key-$o" }
            }, 3, 8)
        }
        return page(*parts.toTypedArray(), scroll = true)
    }
}

/** Shades with open / stop / close. */
class ShadesScreen(host: Host) : Screen(host) {
    override val name = "shades"
    override val parent: (() -> Screen) = { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        val rows = room.covers.map { cover ->
            val st = host.live.get(cover.entity)
            val col = ctx.column(10).apply {
                background = ctx.rounded(Palette.surface, 16)
                setPadding(ctx.dp(16), ctx.dp(14), ctx.dp(16), ctx.dp(14))
            }
            val top = ctx.row()
            top.addView(ctx.label(cover.name, 17f, bold = true).apply { maxLines = 1 }, weighted())
            val pos = st?.optInt("p", -1) ?: -1
            top.addView(ctx.label(if (pos >= 0) "$pos%" else (st?.optString("s") ?: "—").replaceFirstChar { it.uppercase() }, 15f, Palette.soft))
            col.addView(top, matchWrap())
            val buttons = listOf("open" to "Open", "stop" to "Stop", "close" to "Close").map { (action, text) ->
                ctx.keyButton(text) { host.send("cover", "entity" to cover.entity, "action" to action) }.apply {
                    tag = "cover-$action-${cover.entity}"
                    minHeight = ctx.dp(44)
                }
            }
            col.addView(grid(buttons, 3, 8), matchWrap())
            col
        }
        return page(header(room.name, "Shades"), *rows.toTypedArray(), scroll = true)
    }
}

/** Favourites: one-press scenes and scripts. */
class FavouritesScreen(host: Host) : Screen(host) {
    override val name = "favourites"
    override val parent: (() -> Screen) = { HomeScreen(host) }

    override fun build(): View {
        val room = host.room ?: return page(empty("No room"))
        val buttons = room.favourites.map { f ->
            ctx.column(10).apply {
                background = ctx.focusBg(Palette.surface, 18)
                setPadding(ctx.dp(14), ctx.dp(14), ctx.dp(14), ctx.dp(14))
                tag = "fav-${f.entity}"
                addView(ctx.icon(R.drawable.ic_star, Palette.accent, 24))
                addView(View(ctx), LinearLayout.LayoutParams(1, 0, 1f))
                addView(ctx.label(f.name, 16f, bold = true).apply { maxLines = 2 })
                clickable { host.send("run", "entity" to f.entity) }
            }
        }
        return page(header(room.name, "Favourites"), grid(buttons, 2, 10, rowHeightDp = 100), scroll = true)
    }
}

/** Shown until Home Assistant links the remote. */
class SetupScreen(host: Host, private val address: String) : Screen(host) {
    override val name = "setup"

    override fun build(): View {
        val col = ctx.column(16).apply {
            gravity = Gravity.CENTER
            setPadding(ctx.dp(24), ctx.dp(24), ctx.dp(24), ctx.dp(24))
        }
        val logo = Logo.bitmap(ctx)
        if (logo != null) {
            col.addView(android.widget.ImageView(ctx).apply {
                setImageBitmap(logo)
                adjustViewBounds = true
                maxHeight = ctx.dp(96)
                maxWidth = ctx.dp(220)
            }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { gravity = Gravity.CENTER_HORIZONTAL })
        } else {
            col.addView(ctx.icon(R.drawable.ic_launcher, Palette.accent, 64).apply { imageTintList = null })
        }
        col.addView(ctx.label("AR Remote", 28f, bold = true).apply { gravity = Gravity.CENTER })
        col.addView(ctx.label("Waiting for Home Assistant", 16f, Palette.soft).apply { gravity = Gravity.CENTER })
        col.addView(ctx.label(address, 22f, Palette.accent, bold = true).apply { gravity = Gravity.CENTER })
        col.addView(
            ctx.label(
                "In Home Assistant add the AR Remote integration with this address, then open Configure to build your rooms.",
                14f, Palette.muted,
            ).apply { gravity = Gravity.CENTER },
        )
        // First start at a client's house: join their Wi-Fi right here.
        col.addView(ctx.keyButton("Connect to Wi-Fi", active = true) {
            host.show(WifiScreen(host, this))
        }.apply { tag = "setup-wifi" }, LinearLayout.LayoutParams(ctx.dp(240), ctx.dp(56)).apply { gravity = Gravity.CENTER_HORIZONTAL })
        col.addView(ctx.label("Swipe down from the top for settings", 12f, Palette.muted).apply { gravity = Gravity.CENTER })
        return col
    }
}
