package com.motorboy.ecu

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * ECU profile store.
 *
 * Two sources:
 *  - seed:    assets/ecu_profiles.json (shipped with the app, verified rows only)
 *  - learned: filesDir/ecu_profiles_learned.json (written automatically on every real connection)
 *
 * Matching uses the ECM ID the box reads (status link.id) and the image size:
 *  - "size": same ECM ID and same file size  (strongest)
 *  - "ecm":  same ECM ID only
 *  - "none": nothing known yet
 *
 * checksumOffset / checksumAlgo are stored for the future auto checksum fix. Nothing writes to the ECU from here.
 * Every connection is recorded (seen counter, lastSeen), so the data is kept even before the user names the car.
 */
object EcuProfiles {
    private const val LEARNED = "ecu_profiles_learned.json"

    private fun norm(s: String) = s.trim().uppercase()

    private fun readSeed(ctx: Context): JSONArray =
        runCatching {
            ctx.assets.open("ecu_profiles.json").bufferedReader().use { JSONObject(it.readText()).optJSONArray("profiles") }
        }.getOrNull() ?: JSONArray()

    private fun learnedFile(ctx: Context) = File(ctx.filesDir, LEARNED)

    private fun readLearned(ctx: Context): JSONObject {
        val f = learnedFile(ctx)
        val root = if (f.exists()) runCatching { JSONObject(f.readText()) }.getOrNull() else null
        return root ?: JSONObject().put("schema", 1).put("profiles", JSONArray())
    }

    private fun all(ctx: Context): List<JSONObject> {
        val out = mutableListOf<JSONObject>()
        val seed = readSeed(ctx)
        for (i in 0 until seed.length()) seed.optJSONObject(i)?.let { out.add(it) }
        val learned = readLearned(ctx).optJSONArray("profiles") ?: JSONArray()
        for (i in 0 until learned.length()) learned.optJSONObject(i)?.let { out.add(it) }
        return out
    }

    /** Best match for this ECU. sizeBytes = 0 when no image is available yet. */
    fun match(ctx: Context, ecmId: String, sizeBytes: Long): JSONObject {
        val id = norm(ecmId)
        val res = JSONObject().put("confidence", "none").put("profile", JSONObject.NULL).put("candidates", 0)
        if (id.isEmpty()) return res
        val same = all(ctx).filter { norm(it.optString("ecmId")) == id }
        res.put("candidates", same.size)
        if (same.isEmpty()) return res
        val sized = if (sizeBytes > 0) same.firstOrNull { it.optLong("sizeBytes", 0) == sizeBytes } else null
        return if (sized != null) res.put("confidence", "size").put("profile", sized)
        else res.put("confidence", "ecm").put("profile", same.first())
    }

    /**
     * Record one connection. Upserts by ECM ID + size: a seen-counter goes up and any non-empty
     * model / year / ecuCode the user typed replaces the old value. Returns the stored row.
     */
    @Synchronized
    fun learn(ctx: Context, ecmId: String, sizeBytes: Long, model: String, year: String, ecuCode: String): JSONObject {
        val id = norm(ecmId)
        require(id.isNotEmpty()) { "ไม่มี ECM ID" }
        val root = readLearned(ctx)
        val arr = root.optJSONArray("profiles") ?: JSONArray()
        val now = System.currentTimeMillis()
        // Find the existing row (same ECM ID and size) or create one. Non-null from here on.
        var found: JSONObject? = null
        for (i in 0 until arr.length()) {
            val r = arr.optJSONObject(i) ?: continue
            if (norm(r.optString("ecmId")) == id && r.optLong("sizeBytes", 0L) == sizeBytes) {
                found = r
                break
            }
        }
        val row: JSONObject = found ?: newRow(id, sizeBytes, now).also { arr.put(it) }
        if (model.isNotBlank()) row.put("model", model.trim())
        if (year.isNotBlank()) row.put("year", year.trim())
        if (ecuCode.isNotBlank()) row.put("ecuCode", ecuCode.trim().uppercase())
        row.put("seen", row.optInt("seen", 0) + 1)
        row.put("lastSeen", now)
        root.put("profiles", arr)
        learnedFile(ctx).writeText(root.toString(2))
        return row
    }

    private fun newRow(id: String, sizeBytes: Long, now: Long): JSONObject =
        JSONObject()
            .put("ecmId", id)
            .put("sizeBytes", sizeBytes)
            .put("sizeKB", sizeBytes / 1024L)
            .put("model", "")
            .put("year", "")
            .put("ecuCode", "")
            .put("checksumOffset", JSONObject.NULL)
            .put("checksumAlgo", JSONObject.NULL)
            .put("source", "learned")
            .put("seen", 0)
            .put("firstSeen", now)

    // ------------------------------------------------------------ dump file names
    // Rule (profiles/README.md): <read0|read1>_<ECU code or NOECU>_<ECM ID>_<CS offset or NOCS>.bin
    // read0 = first read of an ECM ID (before repair), read1 = the read after it. One of each per ECM ID.

    private fun token(s: String) = s.trim().uppercase().replace(Regex("[^A-Z0-9-]"), "")

    private fun nextState(root: JSONObject, id: String): String {
        val done = root.optJSONObject("dumps")?.optJSONObject(id)
        return if (done?.optBoolean("read0", false) == true) "read1" else "read0"
    }

    /** Which read the next dump of this ECM ID will be. */
    fun dumpNext(ctx: Context, ecmId: String): String = nextState(readLearned(ctx), norm(ecmId))

    /** File name for the next dump of this ECM ID; remembers that the state was used. */
    @Synchronized
    fun dumpName(ctx: Context, ecmId: String, ecuCode: String, csOffset: String): String {
        val id = norm(ecmId)
        require(id.isNotEmpty()) { "ไม่มี ECM ID" }
        val root = readLearned(ctx)
        val state = nextState(root, id)
        val dumps = root.optJSONObject("dumps") ?: JSONObject().also { root.put("dumps", it) }
        val entry = dumps.optJSONObject(id) ?: JSONObject().also { dumps.put(id, it) }
        entry.put(state, true)
        learnedFile(ctx).writeText(root.toString(2))
        val ecu = token(ecuCode).ifEmpty { "NOECU" }
        val cs = csOffset.trim().toLongOrNull()?.let { "CS%04X".format(it) } ?: "NOCS"
        return "${state}_${ecu}_${id}_${cs}.bin"
    }

    /** Start a new car with the same ECM ID: the next dump becomes read0 again. */
    @Synchronized
    fun dumpReset(ctx: Context, ecmId: String) {
        val root = readLearned(ctx)
        root.optJSONObject("dumps")?.remove(norm(ecmId))
        learnedFile(ctx).writeText(root.toString(2))
    }

    /** Learned rows as text, for export to Downloads. */
    fun learnedText(ctx: Context): String = readLearned(ctx).toString(2)
}
