package com.motorboy.ecu

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Dual-OTA:
 *  1) check()  - while the phone has internet (4G/5G/other Wi-Fi) download the manifest + files
 *  2) push()   - later, while joined to the ECU Wi-Fi (no internet), upload them to ESP8266 /update
 *
 * Manifest JSON:
 * { "version": "4.1.1",
 *   "firmware":   { "url": "https://.../firmware.bin",   "sha256": "<hex>" },
 *   "filesystem": { "url": "https://.../littlefs.bin",   "sha256": "<hex>" } }
 * Either section may be omitted.
 */
class OtaManager(
    private val ctx: Context,
    private val emit: (JSONObject) -> Unit
) {
    private val dir = File(ctx.filesDir, "ota").apply { mkdirs() }
    private val prefs = ctx.getSharedPreferences("motorboy_ota", Context.MODE_PRIVATE)
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val pool = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean(false)

    private val fwFile get() = File(dir, "firmware.bin")
    private val fsFile get() = File(dir, "filesystem.bin")

    fun info(): JSONObject = JSONObject()
        .put("enabled", BuildConfig.MB_OTA_URL.isNotBlank())
        .put("version", prefs.getString("version", "") ?: "")
        .put("fwReady", fwFile.exists())
        .put("fsReady", fsFile.exists())
        .put("busy", busy.get())

    private fun ev(phase: String, pct: Int, msg: String) {
        emit(JSONObject().put("phase", phase).put("pct", pct).put("msg", msg))
    }

    // ------------------------------------------------------------------ download
    @Suppress("DEPRECATION")
    private fun internetNetwork(): Network? = cm.allNetworks.firstOrNull {
        val c = cm.getNetworkCapabilities(it)
        c != null && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    }

    fun check() {
        if (BuildConfig.MB_OTA_URL.isBlank()) { ev("error", 0, "ยังไม่ได้ตั้งค่า URL อัปเดต"); return }
        if (!busy.compareAndSet(false, true)) return
        pool.execute {
            try {
                val net = internetNetwork() ?: throw IllegalStateException("ไม่มีอินเทอร์เน็ต (เปิด 4G/5G ก่อน)")
                ev("check", 2, "กำลังตรวจเวอร์ชัน")
                val mf = JSONObject(httpText(net, BuildConfig.MB_OTA_URL))
                val version = mf.optString("version", "")
                val jobs = listOf(
                    Triple("filesystem", mf.optJSONObject("filesystem"), fsFile),
                    Triple("firmware", mf.optJSONObject("firmware"), fwFile)
                ).filter { it.second != null }
                if (jobs.isEmpty()) throw IllegalStateException("Manifest ไม่มีไฟล์อัปเดต")
                if (version.isNotEmpty() && version == prefs.getString("version", "") && jobs.all { it.third.exists() }) {
                    ev("done", 100, "ดาวน์โหลดไว้แล้ว เวอร์ชัน $version")
                    return@execute
                }
                jobs.forEachIndexed { i, (name, o, target) ->
                    val base = i * 100 / jobs.size
                    val span = 100 / jobs.size
                    download(net, o!!.getString("url"), o.optString("sha256", ""), target) { p ->
                        ev("download", base + p * span / 100, "ดาวน์โหลด $name $p%")
                    }
                }
                prefs.edit().putString("version", version).apply()
                ev("done", 100, "ดาวน์โหลดอัปเดตครบ เวอร์ชัน $version")
            } catch (e: Exception) {
                ev("error", 0, e.message ?: "ดาวน์โหลดล้มเหลว")
            } finally {
                busy.set(false)
            }
        }
    }

    private fun open(net: Network, url: String): HttpURLConnection {
        val u = URL(url)
        val c = net.openConnection(u) as HttpURLConnection
        c.connectTimeout = 10_000
        c.readTimeout = 30_000
        c.instanceFollowRedirects = true
        return c
    }

    private fun httpText(net: Network, url: String): String {
        val c = open(net, url)
        try {
            if (c.responseCode != 200) throw IllegalStateException("Manifest HTTP ${c.responseCode}")
            return c.inputStream.bufferedReader().use { it.readText() }
        } finally {
            c.disconnect()
        }
    }

    private fun download(net: Network, url: String, sha: String, target: File, progress: (Int) -> Unit) {
        val tmp = File(dir, target.name + ".part")
        if (sha.isBlank()) {
            // H5: a manifest without sha256 is rejected - never install an unverified binary
            throw IllegalStateException("Manifest ไม่ระบุ sha256 ปฏิเสธการอัปเดต")
        }
        val c = open(net, url)
        try {
            if (c.responseCode != 200) throw IllegalStateException("ดาวน์โหลดล้มเหลว HTTP ${c.responseCode}")
            val total = c.contentLengthLong
            val md = MessageDigest.getInstance("SHA-256")
            var got = 0L
            var lastP = -1
            c.inputStream.use { input ->
                tmp.outputStream().use { out ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        md.update(buf, 0, n)
                        got += n
                        if (total > 0) {
                            val p = (got * 100 / total).toInt()
                            if (p != lastP) { lastP = p; progress(p) }
                        }
                    }
                }
            }
            val hex = md.digest().joinToString("") { "%02x".format(it) }
            if (!hex.equals(sha.trim(), ignoreCase = true)) {
                tmp.delete()
                throw IllegalStateException("SHA-256 ไม่ตรง ไฟล์อาจเสียหาย")
            }
            if (got < 1024) { tmp.delete(); throw IllegalStateException("ไฟล์อัปเดตเล็กผิดปกติ") }
            target.delete()
            if (!tmp.renameTo(target)) throw IllegalStateException("บันทึกไฟล์ไม่สำเร็จ")
        } finally {
            c.disconnect()
        }
    }

    // ------------------------------------------------------------------ push to ESP8266
    fun push() {
        if (!busy.compareAndSet(false, true)) return
        pool.execute {
            try {
                val queue = listOf("filesystem" to fsFile, "firmware" to fwFile).filter { it.second.exists() }
                if (queue.isEmpty()) throw IllegalStateException("ไม่มีไฟล์อัปเดตที่ดาวน์โหลดไว้")
                queue.forEachIndexed { i, (field, file) ->
                    val base = i * 100 / queue.size
                    val span = 100 / queue.size
                    ev("push", base, "ส่ง $field ลงกล่อง")
                    upload(field, file) { p -> ev("push", base + p * span / 100, "ส่ง $field $p%") }
                    file.delete()
                    ev("push", base + span, "$field สำเร็จ รอกล่องรีสตาร์ท")
                    waitForEcu()
                }
                ev("done", 100, "อัปเดต OTA เสร็จ กล่องรีสตาร์ทแล้ว")
            } catch (e: Exception) {
                ev("error", 0, e.message ?: "OTA ล้มเหลว")
            } finally {
                busy.set(false)
            }
        }
    }

    private fun upload(field: String, file: File, progress: (Int) -> Unit) {
        val boundary = "----MotorBoy" + System.currentTimeMillis()
        val head = ("--$boundary\r\nContent-Disposition: form-data; name=\"$field\"; filename=\"${file.name}\"\r\n" +
            "Content-Type: application/octet-stream\r\n\r\n").toByteArray()
        val tail = "\r\n--$boundary--\r\n".toByteArray()
        val len = head.size + file.length() + tail.size
        val c = Ecu.open("/update", 8000, 120_000)
        try {
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            c.setFixedLengthStreamingMode(len)
            c.outputStream.use { out ->
                out.write(head)
                FileInputStream(file).use { input ->
                    val buf = ByteArray(4096)
                    var sent = 0L
                    var lastP = -1
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        sent += n
                        val p = (sent * 100 / file.length()).toInt()
                        if (p != lastP) { lastP = p; progress(p) }
                    }
                }
                out.write(tail)
            }
            val code = c.responseCode
            if (code != 200) {
                val err = (c.errorStream ?: c.inputStream).bufferedReader().use { it.readText() }
                val msg = runCatching { JSONObject(err).optString("error") }.getOrNull().orEmpty()
                throw IllegalStateException(if (msg.isNotBlank()) "OTA ถูกปฏิเสธ: $msg" else "OTA HTTP $code")
            }
        } finally {
            c.disconnect()
        }
    }

    private fun waitForEcu() {
        val until = System.currentTimeMillis() + 45_000
        Thread.sleep(3500)
        while (System.currentTimeMillis() < until) {
            try {
                val c = Ecu.open("/api/status", 2500, 2500)
                val ok = c.responseCode == 200
                c.disconnect()
                if (ok) return
            } catch (_: Exception) {
            }
            Thread.sleep(1200)
        }
        throw IllegalStateException("กล่องไม่กลับมาหลังรีสตาร์ท")
    }
}
