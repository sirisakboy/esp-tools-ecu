package com.motorboy.ecu.hardware

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.core.content.edit
import com.motorboy.ecu.model.OtaEvent
import com.motorboy.ecu.model.OtaInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Dual-OTA:
 *  1) check() - over validated internet (4G/5G/home Wi-Fi) download manifest + verify SHA-256
 *  2) push()  - later, over ECU Wi-Fi, upload multipart firmware/filesystem to ESP8266 /update
 */
class OtaManager(private val ctx: Context) {
    private val dir = File(ctx.filesDir, "ota").apply { mkdirs() }
    private val prefs = ctx.getSharedPreferences("motorboy_ota", Context.MODE_PRIVATE)
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val busy = AtomicBoolean(false)

    private val fwFile get() = File(dir, "firmware.bin")
    private val fsFile get() = File(dir, "filesystem.bin")

    fun info(): OtaInfo {
        val url = CredentialStore.loadOtaUrl(ctx)
        return OtaInfo(
            enabled = url.isNotBlank(),
            manifestUrl = url,
            version = prefs.getString("version", "") ?: "",
            fwReady = fwFile.exists(),
            fsReady = fsFile.exists(),
            busy = busy.get()
        )
    }

    private fun internetNetwork(): Network? {
        val tracked = EcuNetwork.internetNetwork
        if (tracked != null && tracked != EcuNetwork.network) {
            val c = cm.getNetworkCapabilities(tracked)
            if (c != null &&
                c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            ) {
                return tracked
            }
        }
        val active = cm.activeNetwork
        if (active != null && active != EcuNetwork.network) {
            val c = cm.getNetworkCapabilities(active)
            if (c != null &&
                c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            ) {
                return active
            }
        }
        return null
    }

    suspend fun checkAndDownload(onEvent: (OtaEvent) -> Unit) = withContext(Dispatchers.IO) {
        val manifestUrl = CredentialStore.loadOtaUrl(ctx)
        if (manifestUrl.isBlank()) {
            onEvent(OtaEvent("error", 0, "ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)"))
            return@withContext
        }
        if (!manifestUrl.startsWith("https://", ignoreCase = true)) {
            onEvent(OtaEvent("error", 0, "URL อัปเดตต้องขึ้นต้นด้วย https:// เท่านั้น"))
            return@withContext
        }
        if (!busy.compareAndSet(false, true)) return@withContext
        try {
            val net = internetNetwork()
                ?: throw IllegalStateException("ไม่มีอินเทอร์เน็ต (เปิด 4G/5G ก่อน)")
            onEvent(OtaEvent("check", 2, "กำลังตรวจเวอร์ชัน"))
            val mf = JSONObject(httpText(net, manifestUrl))
            val version = mf.optString("version", "")
            val jobs = listOf(
                Triple("filesystem", mf.optJSONObject("filesystem"), fsFile),
                Triple("firmware", mf.optJSONObject("firmware"), fwFile)
            ).filter { it.second != null }

            if (jobs.isEmpty()) throw IllegalStateException("Manifest ไม่มีไฟล์อัปเดต")
            if (version.isNotEmpty() && version == prefs.getString("version", "") && jobs.all { it.third.exists() }) {
                onEvent(OtaEvent("done", 100, "ดาวน์โหลดไว้แล้ว เวอร์ชัน $version"))
                return@withContext
            }

            // Clear stale staged version/files before downloading a new release so versions never mix
            prefs.edit { remove("version") }
            fsFile.delete()
            fwFile.delete()

            jobs.forEachIndexed { i, (name, obj, target) ->
                val assetUrl = obj!!.getString("url")
                if (!assetUrl.startsWith("https://", ignoreCase = true)) {
                    throw IllegalStateException("ไฟล์ $name ต้องใช้ลิงก์ https:// เท่านั้น")
                }
                val base = i * 100 / jobs.size
                val span = 100 / jobs.size
                download(net, assetUrl, obj.optString("sha256", ""), target) { p ->
                    onEvent(OtaEvent("download", base + p * span / 100, "ดาวน์โหลด $name $p%"))
                }
            }
            prefs.edit { putString("version", version) }
            onEvent(OtaEvent("done", 100, "ดาวน์โหลดอัปเดตครบ เวอร์ชัน $version"))
        } catch (e: Exception) {
            onEvent(OtaEvent("error", 0, e.message ?: "ดาวน์โหลดล้มเหลว"))
        } finally {
            busy.set(false)
        }
    }

    suspend fun pushToEcu(onEvent: (OtaEvent) -> Unit) = withContext(Dispatchers.IO) {
        if (!busy.compareAndSet(false, true)) return@withContext
        try {
            val queue = listOf("filesystem" to fsFile, "firmware" to fwFile).filter { it.second.exists() }
            if (queue.isEmpty()) throw IllegalStateException("ไม่มีไฟล์อัปเดตที่ดาวน์โหลดไว้")
            queue.forEachIndexed { i, (field, file) ->
                val base = i * 100 / queue.size
                val span = 100 / queue.size
                onEvent(OtaEvent("push", base, "ส่ง $field ลงกล่อง"))
                upload(field, file) { p ->
                    onEvent(OtaEvent("push", base + p * span / 100, "ส่ง $field $p%"))
                }
                file.delete()
                onEvent(OtaEvent("push", base + span, "$field สำเร็จ รอกล่องรีสตาร์ท"))
                waitForEcu()
            }
            onEvent(OtaEvent("done", 100, "อัปเดต OTA เสร็จ กล่องรีสตาร์ทแล้ว"))
        } catch (e: Exception) {
            onEvent(OtaEvent("error", 0, e.message ?: "OTA ล้มเหลว"))
        } finally {
            busy.set(false)
        }
    }

    private fun openInternet(net: Network, url: String): HttpURLConnection {
        val c = net.openConnection(URL(url)) as HttpURLConnection
        c.connectTimeout = 10_000
        c.readTimeout = 30_000
        c.instanceFollowRedirects = true
        return c
    }

    private fun httpText(net: Network, url: String): String {
        val c = openInternet(net, url)
        return try {
            if (c.responseCode != 200) throw IllegalStateException("Manifest HTTP ${c.responseCode}")
            c.inputStream.bufferedReader().use { it.readText() }
        } finally {
            c.disconnect()
        }
    }

    private fun download(net: Network, url: String, sha: String, target: File, progress: (Int) -> Unit) {
        val tmp = File(dir, target.name + ".part")
        if (sha.isBlank()) {
            // a manifest without sha256 is rejected - never install an unverified binary
            throw IllegalStateException("Manifest ไม่ระบุ sha256 ปฏิเสธการอัปเดต")
        }
        val c = openInternet(net, url)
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
                            if (p != lastP) {
                                lastP = p
                                progress(p)
                            }
                        }
                    }
                }
            }
            val hex = md.digest().joinToString("") { "%02x".format(it) }
            if (sha.isNotBlank() && !hex.equals(sha.trim(), ignoreCase = true)) {
                tmp.delete()
                throw IllegalStateException("SHA-256 ไม่ตรง ไฟล์อาจเสียหาย")
            }
            if (got < 1024) {
                tmp.delete()
                throw IllegalStateException("ไฟล์อัปเดตเล็กผิดปกติ")
            }
            if (target.exists() && !target.delete()) {
                throw IllegalStateException("ลบไฟล์เดิมไม่สำเร็จ")
            }
            if (!tmp.renameTo(target)) throw IllegalStateException("บันทึกไฟล์ไม่สำเร็จ")
        } finally {
            tmp.delete()
            c.disconnect()
        }
    }

    private fun upload(field: String, file: File, progress: (Int) -> Unit) {
        val boundary = "----MotorBoyOta" + System.currentTimeMillis()
        val head = (
            "--$boundary\r\n" +
                "Content-Disposition: form-data; name=\"$field\"; filename=\"${file.name}\"\r\n" +
                "Content-Type: application/octet-stream\r\n\r\n"
            ).toByteArray()
        val tail = "\r\n--$boundary--\r\n".toByteArray()
        val len = head.size.toLong() + file.length() + tail.size.toLong()
        val url = URL(EcuNetwork.BASE + "/update")
        val c = (EcuNetwork.network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        try {
            c.setRequestProperty(EcuNetwork.HEADER, EcuNetwork.token)
            c.connectTimeout = 8000
            c.readTimeout = 120_000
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
                        if (p != lastP) {
                            lastP = p
                            progress(p)
                        }
                    }
                }
                out.write(tail)
            }
            val code = c.responseCode
            if (code != 200) {
                val err = (c.errorStream ?: c.inputStream)?.bufferedReader()?.use { it.readText() }.orEmpty()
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
                val url = URL(EcuNetwork.BASE + "/api/status")
                val c = (EcuNetwork.network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
                c.setRequestProperty(EcuNetwork.HEADER, EcuNetwork.token)
                c.connectTimeout = 2500
                c.readTimeout = 2500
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
