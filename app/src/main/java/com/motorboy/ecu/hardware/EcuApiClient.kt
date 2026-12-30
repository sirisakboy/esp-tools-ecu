package com.motorboy.ecu.hardware

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import com.motorboy.ecu.model.Credentials
import com.motorboy.ecu.model.DtcCode
import com.motorboy.ecu.model.EcuFilesInfo
import com.motorboy.ecu.model.EcuJobInfo
import com.motorboy.ecu.model.EcuLinkInfo
import com.motorboy.ecu.model.EcuStatus
import com.motorboy.ecu.model.HeartbeatBeat
import com.motorboy.ecu.model.LiveMapChannel
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.SavedFileKind
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class EcuHttpException(val statusCode: Int, message: String) : IllegalStateException(message)

/**
 * Direct REST client to the ESP8266 firmware (192.168.4.1) over the bound Wi-Fi network.
 */
class EcuApiClient(private val context: Context) {

    private fun open(path: String, connectTimeout: Int = 5000, readTimeout: Int = 15000): HttpURLConnection {
        val url = URL(EcuNetwork.BASE + path)
        val conn = (EcuNetwork.network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        if (EcuNetwork.token.isNotEmpty()) {
            conn.setRequestProperty(EcuNetwork.HEADER, EcuNetwork.token)
        }
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }

    private suspend fun requestJson(
        method: String,
        path: String,
        bodyJson: JSONObject? = null,
        connectTimeout: Int = 5000,
        readTimeout: Int = 15000
    ): JSONObject = withContext(Dispatchers.IO) {
        val c = open(path, connectTimeout, readTimeout)
        try {
            c.requestMethod = method
            if (bodyJson != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                c.outputStream.use { it.write(bodyJson.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = c.responseCode
            val raw = (if (code in 200..299) c.inputStream else c.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            val json = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
            if (code !in 200..299) {
                val msg = json.optString("error").ifBlank { "HTTP $code" }
                throw EcuHttpException(code, msg)
            }
            if (json.has("ok") && !json.optBoolean("ok", true)) {
                throw EcuHttpException(code, json.optString("error").ifBlank { "คำสั่งล้มเหลว" })
            }
            json
        } finally {
            c.disconnect()
        }
    }

    suspend fun provisionSetup(code: String): Credentials {
        val payload = JSONObject().put("code", code)
        val j = requestJson("POST", "/api/setup", payload, connectTimeout = 6000, readTimeout = 15000)
        return Credentials(
            ssid = j.getString("ssid"),
            pass = j.getString("pass"),
            token = j.getString("token")
        )
    }

    suspend fun getStatus(): EcuStatus {
        val j = requestJson("GET", "/api/status", connectTimeout = 3000, readTimeout = 5000)
        val l = j.optJSONObject("link") ?: JSONObject()
        val jb = j.optJSONObject("job") ?: JSONObject()
        val f = j.optJSONObject("files") ?: JSONObject()
        return EcuStatus(
            version = j.optString("ver", ""),
            isDemoFirmware = j.optBoolean("demo", false),
            uptimeSec = j.optLong("uptime", 0L),
            heapBytes = j.optLong("heap", 0L),
            nowMs = j.optLong("now", 0L),
            link = EcuLinkInfo(
                ecu = l.optBoolean("ecu", false),
                rttMs = l.optInt("rtt", 0),
                ageMs = l.optLong("age", 99_999L),
                okCount = l.optInt("ok", 0),
                errCount = l.optInt("err", 0),
                live = l.optBoolean("live", false),
                id = l.optString("id", "")
            ),
            job = EcuJobInfo(
                kind = jb.optString("kind", "none"),
                state = jb.optString("state", "idle"),
                stage = jb.optString("stage", ""),
                pct = jb.optInt("pct", 0),
                done = jb.optLong("done", 0L),
                total = jb.optLong("total", 0L),
                msg = jb.optString("msg", "")
            ),
            files = EcuFilesInfo(
                uploadBytes = f.optLong("upload", 0L),
                dumpBytes = f.optLong("dump", 0L),
                backupBytes = f.optLong("backup", 0L),
                freeBytes = f.optLong("free", 0L)
            )
        )
    }

    suspend fun getLive(sinceSeq: Long): LiveTelemetry {
        val j = requestJson("GET", "/api/live?since=$sinceSeq", connectTimeout = 2500, readTimeout = 4000)
        val beatsArr: JSONArray? = j.optJSONArray("beats")
        val beats = buildList {
            if (beatsArr != null) {
                for (i in 0 until beatsArr.length()) {
                    val pair = beatsArr.optJSONArray(i) ?: continue
                    if (pair.length() >= 2) {
                        add(HeartbeatBeat(pair.optLong(0), pair.optInt(1)))
                    }
                }
            }
        }
        fun optFloat(key: String): Float? =
            if (j.has(key) && !j.isNull(key)) j.optDouble(key).toFloat() else null

        return LiveTelemetry(
            nowMs = j.optLong("now", 0L),
            seq = j.optLong("seq", sinceSeq),
            rttMs = j.optInt("rtt", 0),
            ageMs = j.optLong("age", 99_999L),
            ecu = j.optBoolean("ecu", false),
            rpm = optFloat("rpm"),
            tps = optFloat("tps"),
            bat = optFloat("bat"),
            ect = optFloat("ect"),
            o2 = optFloat("o2"),
            ign = optFloat("ign"),
            inj = optFloat("inj"),
            beats = beats
        )
    }

    suspend fun connectEcu() {
        requestJson("POST", "/api/connect", readTimeout = 10_000)
    }

    suspend fun setLiveMode(on: Boolean) {
        requestJson("POST", "/api/livemode?on=${if (on) 1 else 0}")
    }

    suspend fun readDtc(): List<DtcCode> {
        val j = requestJson("GET", "/api/dtc")
        val arr = j.optJSONArray("codes") ?: return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val item = arr.optJSONObject(i) ?: continue
                add(DtcCode(code = item.optInt("code"), active = item.optBoolean("active")))
            }
        }
    }

    suspend fun clearDtc() {
        requestJson("POST", "/api/dtc/clear")
    }

    suspend fun uploadBin(fileName: String, bytes: ByteArray): Pair<Long, Int> = withContext(Dispatchers.IO) {
        val safeName = fileName.replace(Regex("[\"\\r\\n]"), "_").ifBlank { "firmware.bin" }
        val boundary = "----MotorBoyBin" + System.currentTimeMillis()
        val head = (
            "--$boundary\r\n" +
                "Content-Disposition: form-data; name=\"file\"; filename=\"$safeName\"\r\n" +
                "Content-Type: application/octet-stream\r\n\r\n"
            ).toByteArray(Charsets.UTF_8)
        val tail = "\r\n--$boundary--\r\n".toByteArray(Charsets.UTF_8)
        val totalLen = head.size.toLong() + bytes.size.toLong() + tail.size.toLong()
        val c = open("/api/upload", connectTimeout = 6000, readTimeout = 45000)
        try {
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            c.setFixedLengthStreamingMode(totalLen)
            c.outputStream.use { out ->
                out.write(head)
                out.write(bytes)
                out.write(tail)
            }
            val code = c.responseCode
            val raw = (if (code in 200..299) c.inputStream else c.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            val j = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
            if (code !in 200..299 || !j.optBoolean("ok", true)) {
                throw EcuHttpException(code, j.optString("error").ifBlank { "อัปโหลดไม่สำเร็จ (HTTP $code)" })
            }
            j.optLong("size", bytes.size.toLong()) to j.optInt("sizeKB", bytes.size / 1024)
        } finally {
            c.disconnect()
        }
    }

    suspend fun checksum(fix: Boolean, algo: ChecksumAlgo): ChecksumReport {
        val mode = if (fix) "fix" else "check"
        val j = requestJson("POST", "/api/checksum?mode=$mode&algo=${algo.apiValue}")
        return ChecksumReport(
            size = j.optLong("size", 0L),
            sizeKb = j.optInt("sizeKB", 0),
            sizeOk = j.optBoolean("sizeOk", false),
            valid = j.optBoolean("valid", false),
            valid16 = j.optBoolean("valid16", false),
            valid32 = j.optBoolean("valid32", false),
            algo = j.optString("algo", "none"),
            fixed = j.optBoolean("fixed", false),
            stored = j.optLong("stored", 0L),
            expected = j.optLong("expected", j.optLong("stored", 0L))
        )
    }

    suspend fun startDump() {
        requestJson("POST", "/api/dump/start")
    }

    suspend fun startFlash(recovery: Boolean) {
        val suffix = if (recovery) "?recovery=1" else ""
        requestJson("POST", "/api/flash/start$suffix")
    }

    suspend fun abortJob() {
        requestJson("POST", "/api/abort")
    }

    suspend fun downloadToDevice(kind: SavedFileKind): String = withContext(Dispatchers.IO) {
        val c = open("/api/download?f=${kind.apiParam}", connectTimeout = 6000, readTimeout = 60_000)
        try {
            if (c.responseCode != 200) throw EcuHttpException(c.responseCode, "HTTP ${c.responseCode}")
            val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
            val fileName = kind.baseName.removeSuffix(".bin") + "_$stamp.bin"
            saveBytesToDownloads(fileName) { out ->
                c.inputStream.use { it.copyTo(out) }
            }
        } finally {
            c.disconnect()
        }
    }

    fun saveBytesToDownloads(fileName: String, writer: (OutputStream) -> Unit): String {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                put(MediaStore.Downloads.MIME_TYPE, "application/octet-stream")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/MotorBoy")
            }
            val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("สร้างไฟล์ใน Download/MotorBoy ไม่ได้")
            context.contentResolver.openOutputStream(uri)?.use(writer)
                ?: throw IllegalStateException("เปิดไฟล์ปลายทางไม่ได้")
            return "Download/MotorBoy/$fileName"
        }
        val dir = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir
        val f = File(dir, fileName)
        f.outputStream().use(writer)
        return f.absolutePath
    }

    suspend fun getLiveMap(): List<LiveMapChannel> {
        val j = requestJson("GET", "/api/map")
        val labels = mapOf(
            "rpm" to "RPM",
            "tps" to "TPS (%)",
            "bat" to "Battery (V)",
            "ect" to "ECT (°C)",
            "o2" to "O2 Sensor (V)",
            "ign" to "Ignition (°)",
            "inj" to "Injector (ms)"
        )
        return listOf("rpm", "tps", "bat", "ect", "o2", "ign", "inj").mapNotNull { key ->
            val o = j.optJSONObject(key) ?: return@mapNotNull null
            LiveMapChannel(
                key = key,
                label = labels[key] ?: key.uppercase(),
                table = o.optInt("t", 0x11),
                offset = o.optInt("o", 0),
                length = o.optInt("l", 1),
                scale = o.optDouble("s", 1.0).toFloat(),
                bias = o.optDouble("b", 0.0).toFloat()
            )
        }
    }

    suspend fun saveLiveMap(channels: List<LiveMapChannel>) {
        val body = JSONObject()
        channels.forEach { ch ->
            body.put(
                ch.key,
                JSONObject()
                    .put("t", ch.table)
                    .put("o", ch.offset)
                    .put("l", ch.length)
                    .put("s", ch.scale.toDouble())
                    .put("b", ch.bias.toDouble())
            )
        }
        requestJson("POST", "/api/map", body)
    }
}
