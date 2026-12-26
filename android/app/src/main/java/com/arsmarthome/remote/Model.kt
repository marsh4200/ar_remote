package com.arsmarthome.remote

import org.json.JSONArray
import org.json.JSONObject

data class Item(val entity: String, val name: String)

data class LightItem(val entity: String, val name: String, val dimmable: Boolean)

data class Activity(
    val id: String,
    val name: String,
    val kind: String,
    val source: String?,
    val volume: String?,
    val custom: List<String>,
    val colors: Map<String, String>,
    val hasDpad: Boolean,
    val logo: String? = null,
    /** Key name (UP, VOLUME_UP …) → IR code the remote sends itself. */
    val ir: Map<String, String> = emptyMap(),
)

/** One "your choice" item on the Room Off sheet (the lights, the aircon, a device). */
data class OffChoice(val id: String, val name: String, val hint: String, val defaultOff: Boolean)

/** What Room Off does in a room, for the remote's Room Off sheet. */
data class RoomOff(
    val ask: Boolean = false,
    val turnsOff: List<String> = emptyList(),
    val choices: List<OffChoice> = emptyList(),
    /** name → minutes it keeps running. */
    val staysOn: List<Pair<String, Double>> = emptyList(),
) {
    companion object {
        fun parse(o: JSONObject?): RoomOff {
            if (o == null) return RoomOff()
            return RoomOff(
                ask = o.optBoolean("ask", false),
                turnsOff = o.optJSONArray("turns_off").strings().filter { it.isNotBlank() },
                choices = o.optJSONArray("choices").objects().mapNotNull { c ->
                    val id = c.optStr("id") ?: return@mapNotNull null
                    OffChoice(id, c.optString("name", id), c.optString("hint", ""), c.optBoolean("default_off", true))
                },
                staysOn = o.optJSONArray("stays_on").objects().map { it.optString("name") to it.optDouble("minutes", 0.0) },
            )
        }
    }
}

/** A cinema lighting scene. [colors]: one or two, for its round button. */
data class CinemaScene(val id: String, val name: String, val icon: String, val colors: List<Int>)

/** The room's cinema lighting page. The script behind it stays in Home Assistant. */
data class Cinema(val name: String, val scenes: List<CinemaScene>) {
    fun scene(id: String?): CinemaScene? = scenes.firstOrNull { it.id == id }

    companion object {
        fun parse(o: JSONObject?): Cinema? {
            if (o == null) return null
            val scenes = o.optJSONArray("scenes").objects().mapNotNull { s ->
                val id = s.optStr("id") ?: return@mapNotNull null
                CinemaScene(
                    id, s.optString("name", id), s.optString("icon", ""),
                    s.optJSONArray("colors").strings().mapNotNull { c ->
                        try { android.graphics.Color.parseColor(c) } catch (e: IllegalArgumentException) { null }
                    }.take(2),
                )
            }
            return if (scenes.isEmpty()) null else Cinema(o.optStr("name") ?: "Cinema", scenes)
        }
    }
}

data class Room(
    val id: String,
    val name: String,
    val temperature: String?,
    val activities: List<Activity>,
    val lights: List<LightItem>,
    val scenes: List<Item>,
    val climate: Item?,
    val covers: List<Item>,
    val favourites: List<Item>,
    val off: RoomOff = RoomOff(),
    val cinema: Cinema? = null,
) {
    fun activity(id: String?): Activity? = activities.firstOrNull { it.id == id }
    fun activitiesOf(kind: String): List<Activity> = activities.filter { it.kind == kind }
}

/** Remote settings from the Composer (charging screen, wake on pick-up, logo). */
data class DeviceSettings(
    val logo: String? = null,
    val splashSeconds: Int = 2,
    val chargingScreen: Boolean = true,
    val pickup: String = "auto",
    val pickupSensitivity: String = "normal",
    val clock: String = "charging", // off | charging | always
    val clockAfter: Int = 30, // seconds without a key press
    val pinHash: String? = null, // installer PIN (sha256), set in HA
    val clockX: Float? = null, // clock hands centre, % across the logo (null = automatic)
    val clockY: Float? = null, // % down the logo
    /** ⏪ ⏵ ⏹ ⏩: lights | shades | music | comfort | transport | action. Empty = old play controls. */
    val keys: Map<String, String> = emptyMap(),
    /** Seconds the clock keeps the screen on before it may go dark; 0 = always. */
    val clockFor: Int = 0,
    /** Room home: "round" icon bubbles or "icons" only. */
    val homeStyle: String = "round",
    /** Icons used where the installer picked none: "realistic" (full colour) or "line". */
    val iconSet: String = "realistic",
    /** Home icon (watch, listen, lights, comfort, shades, favourites, room_off) → image address. */
    val icons: Map<String, String> = emptyMap(),
    /** "classic" (flat dark, amber) or "residence" (photo, glass, champagne). */
    val look: String = "classic",
    /** Residence: the photo behind everything (drawable bg_<name>), or "none". */
    val background: String = "lounge",
) {
    companion object {
        fun parse(d: JSONObject?): DeviceSettings {
            if (d == null) return DeviceSettings()
            return DeviceSettings(
                logo = d.optStr("logo"),
                splashSeconds = d.optInt("splash_seconds", 2).coerceIn(0, 10),
                chargingScreen = d.optBoolean("charging_screen", true),
                pickup = d.optString("pickup", "auto"),
                pickupSensitivity = d.optString("pickup_sensitivity", "normal"),
                clock = d.optString("clock", "charging"),
                clockAfter = d.optInt("clock_after", 30).coerceIn(10, 600),
                pinHash = d.optStr("pin_hash"),
                clockX = if (d.isNull("clock_x") || !d.has("clock_x")) null else d.optDouble("clock_x").toFloat(),
                clockY = if (d.isNull("clock_y") || !d.has("clock_y")) null else d.optDouble("clock_y").toFloat(),
                clockFor = d.optInt("clock_for", 0).coerceIn(0, 86_400),
                keys = d.optJSONObject("keys")?.let { o ->
                    o.keys().asSequence().associateWith { o.optString(it, "") }
                } ?: emptyMap(),
                homeStyle = if (d.optString("home_style", "round") == "icons") "icons" else "round",
                iconSet = if (d.optString("icon_set", "realistic") == "line") "line" else "realistic",
                icons = d.optJSONObject("icons")?.let { o ->
                    o.keys().asSequence().associateWith { o.optString(it, "") }.filterValues { it.isNotBlank() }
                } ?: emptyMap(),
                look = if (d.optString("look", "classic") == "residence") "residence" else "classic",
                background = d.optString("background", "lounge")
                    .filter { it in 'a'..'z' || it in '0'..'9' || it == '_' }.ifEmpty { "none" },
            )
        }
    }
}

data class Project(
    val version: String,
    val defaultRoom: String?,
    val rooms: List<Room>,
    val device: DeviceSettings = DeviceSettings(),
) {
    fun room(id: String?): Room? = rooms.firstOrNull { it.id == id }

    companion object {
        fun parse(json: JSONObject): Project = Project(
            version = json.optString("version", ""),
            defaultRoom = json.optStr("default_room"),
            rooms = json.optJSONArray("rooms").objects().map { parseRoom(it) },
            device = DeviceSettings.parse(json.optJSONObject("device")),
        )

        private fun parseRoom(r: JSONObject): Room = Room(
            id = r.getString("id"),
            name = r.optString("name", r.getString("id")),
            temperature = r.optStr("temperature"),
            activities = r.optJSONArray("activities").objects().map { a ->
                val colors = a.optJSONObject("colors")
                Activity(
                    id = a.getString("id"),
                    name = a.optString("name", a.getString("id")),
                    kind = a.optString("kind", "watch"),
                    source = a.optStr("source"),
                    volume = a.optStr("volume"),
                    custom = a.optJSONArray("custom").strings(),
                    colors = listOf("red", "green", "blue", "yellow")
                        .associateWith { colors?.optString(it, "") ?: "" },
                    hasDpad = a.optBoolean("has_dpad", false),
                    logo = a.optStr("logo"),
                    ir = a.optJSONObject("ir")?.let { o ->
                        o.keys().asSequence().associateWith { o.optString(it, "") }.filterValues { it.isNotBlank() }
                    } ?: emptyMap(),
                )
            },
            lights = r.optJSONArray("lights").objects().map {
                LightItem(it.getString("entity"), it.optString("name"), it.optBoolean("dimmable", true))
            },
            scenes = items(r.optJSONArray("scenes")),
            climate = r.optJSONObject("climate")?.let { Item(it.getString("entity"), it.optString("name")) },
            covers = items(r.optJSONArray("covers")),
            favourites = items(r.optJSONArray("favourites")),
            off = RoomOff.parse(r.optJSONObject("off")),
            cinema = Cinema.parse(r.optJSONObject("cinema")),
        )

        private fun items(arr: JSONArray?): List<Item> =
            arr.objects().map { Item(it.getString("entity"), it.optString("name")) }
    }
}

/** Live entity state pushed by HA (docs/PROTOCOL.md section 4). */
class LiveState {
    val entities = HashMap<String, JSONObject>()
    val roomActivity = HashMap<String, String?>()
    /** Room → the cinema lighting scene that is on. */
    val roomScene = HashMap<String, String?>()

    fun apply(json: JSONObject) {
        if (json.optBoolean("full", false)) {
            entities.clear()
            roomActivity.clear()
            roomScene.clear()
        }
        json.optJSONObject("entities")?.let { ents ->
            ents.keys().forEach { id -> ents.optJSONObject(id)?.let { entities[id] = it } }
        }
        json.optJSONObject("rooms")?.let { rooms ->
            rooms.keys().forEach { id ->
                roomActivity[id] = rooms.optJSONObject(id)?.optStr("activity")
                roomScene[id] = rooms.optJSONObject(id)?.optStr("scene")
            }
        }
    }

    fun get(entity: String?): JSONObject? = entity?.let { entities[it] }
    fun state(entity: String?): String = get(entity)?.optString("s", "") ?: ""
    fun isOn(entity: String?): Boolean =
        state(entity) !in setOf("", "off", "unavailable", "unknown", "standby", "closed")
}

fun JSONObject.optStr(key: String): String? =
    if (has(key) && !isNull(key)) optString(key).takeIf { it.isNotEmpty() } else null

fun JSONArray?.objects(): List<JSONObject> =
    if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }

fun JSONArray?.strings(): List<String> =
    if (this == null) emptyList() else (0 until length()).map { optString(it, "") }
