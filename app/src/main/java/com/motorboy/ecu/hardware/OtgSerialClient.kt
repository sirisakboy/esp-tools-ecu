package com.motorboy.ecu.hardware

import android.content.Context
import android.hardware.usb.UsbDevice
import android.os.SystemClock
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import com.motorboy.ecu.model.OtgBoxStatus
import com.motorboy.ecu.model.OtgNetwork
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

/**
 * MotorBoy provisioning protocol over USB OTG serial — the phone is the USB host and
 * the ESP8266 UART0 (on the USB pins, 115200 8N1) speaks one JSON object per line.
 * Contract: PROVISIONING_OTG.md (proto 1).
 *
 *  - factory box answers forever (state "unprovisioned")
 *  - provisioned box opens a ~5 s service window after boot (send "exit" to boot normally)
 *  - re-provision / factory_reset on a provisioned box require the current app token
 *
 * Most boards auto-reset their MCU when the serial port opens, so [handshake] retries.
 */
class OtgSerialClient(context: Context, device: UsbDevice) : AutoCloseable {

    private val usbManager = context.getSystemService(Context.USB_SERVICE) as android.hardware.usb.UsbManager
    private val connection = usbManager.openDevice(device)
        ?: throw IOException("เปิด USB connection ไม่สำเร็จ (ยังไม่ได้รับสิทธิ์ USB?)")
    private val port: UsbSerialPort

    init {
        val driver = UsbSerialProber.getDefaultProber().probeDevice(device)
            ?: throw IOException("ไม่พบไดรเวอร์ USB-Serial สำหรับอุปกรณ์นี้ (รองรับ CH340/CP210x/FTDI/PL2303)")
        if (driver.ports.isEmpty()) throw IOException("อุปกรณ์นี้ไม่มีพอร์ต serial")
        port = driver.ports[0]
        port.open(connection, 0)
        port.setParameters(BAUD, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
    }

    /** Handshake with retries: {"cmd":"otg"} until the box answers with a status doc. */
    suspend fun handshake(): OtgBoxStatus = withContext(Dispatchers.IO) {
        var last: IOException? = null
        repeat(HANDSHAKE_RETRIES) {
            try {
                val doc = command("""{"cmd":"otg"}""", 1200)
                return@withContext statusFrom(doc)
            } catch (e: IOException) {
                last = e
                Thread.sleep(700)
            }
        }
        throw last ?: IOException("กล่องไม่ตอบสนองผ่าน OTG")
    }

    suspend fun status(): OtgBoxStatus = withContext(Dispatchers.IO) {
        statusFrom(command("""{"cmd":"status"}""", 2500))
    }

    /** The box scans the user's Wi-Fi (STA role); returns the list sorted by signal. */
    suspend fun scan(): List<OtgNetwork> = withContext(Dispatchers.IO) {
        val doc = command("""{"cmd":"scan"}""", 9000)
        if (!doc.optBoolean("ok", false)) throw IOException(doc.optString("error", "สแกน Wi-Fi ไม่สำเร็จ"))
        val arr = doc.optJSONArray("networks") ?: JSONArray()
        (0 until arr.length()).mapNotNull { i ->
            val o = arr.optJSONObject(i) ?: return@mapNotNull null
            OtgNetwork(
                ssid = o.optString("ssid"),
                rssi = o.optInt("rssi", -100),
                channel = o.optInt("ch", 1),
                auth = o.optBoolean("auth", true)
            )
        }.sortedByDescending { it.rssi }
    }

    /**
     * Save Wi-Fi config on the box. [mode] is "auto" | "ap" | "sta". On a provisioned
     * box [token] must be the current app token. Returns the full reply doc, which
     * always carries ap.pass (may be auto-generated) and token — the caller MUST store
     * both: the box reboots right after replying.
     */
    suspend fun provision(mode: String, staSsid: String, staPass: String, token: String?): JSONObject =
        withContext(Dispatchers.IO) {
            val wifi = JSONObject().apply {
                put("mode", mode)
                if (staSsid.isNotEmpty()) put("sta_ssid", staSsid)
                if (staPass.isNotEmpty()) put("sta_pass", staPass)
            }
            val body = JSONObject().apply {
                put("cmd", "provision")
                put("wifi", wifi)
                if (!token.isNullOrBlank()) put("token", token)
            }
            val doc = command(body.toString(), 4000)
            if (!doc.optBoolean("ok", false)) throw IOException(doc.optString("error", "ตั้งค่าไม่สำเร็จ"))
            doc
        }

    /** Wipe the box back to factory state (token required once provisioned). */
    suspend fun factoryReset(token: String?): Unit = withContext(Dispatchers.IO) {
        val body = JSONObject().apply {
            put("cmd", "factory_reset")
            if (!token.isNullOrBlank()) put("token", token)
        }
        val doc = command(body.toString(), 3000)
        if (!doc.optBoolean("ok", false)) throw IOException(doc.optString("error", "รีเซ็ตไม่สำเร็จ"))
    }

    /** Ask the box to leave the service window and boot normally (device reboots). */
    suspend fun exit(): Unit = withContext(Dispatchers.IO) {
        runCatching { command("""{"cmd":"exit"}""", 1500) }
    }

    override fun close() {
        runCatching { port.close() }
        runCatching { connection.close() }
    }

    /**
     * Send one JSON line and read the first JSON reply. Skips boot noise (non-JSON
     * greeting lines) and the periodic {"evt":"otg-ready"} events the box emits.
     */
    private fun command(line: String, timeoutMs: Long): JSONObject {
        port.write((line + "\n").toByteArray(Charsets.UTF_8), (timeoutMs / 2).toInt())
        val deadline = SystemClock.elapsedRealtime() + timeoutMs
        val buf = ByteArray(256)
        val sb = StringBuilder()
        while (SystemClock.elapsedRealtime() < deadline) {
            val remaining = (deadline - SystemClock.elapsedRealtime()).toInt().coerceAtLeast(50)
            val n = try {
                port.read(buf, remaining)
            } catch (e: Exception) {
                throw IOException("อ่านข้อมูลจากกล่องไม่สำเร็จ: ${e.message}", e)
            }
            if (n <= 0) continue
            sb.append(String(buf, 0, n, Charsets.UTF_8))
            while (true) {
                val idx = sb.indexOf('\n')
                if (idx < 0) break
                val candidate = sb.substring(0, idx).trim()
                sb.delete(0, idx + 1)
                if (candidate.isEmpty() || !candidate.startsWith("{")) continue  // boot noise
                val doc = try {
                    JSONObject(candidate)
                } catch (_: Exception) {
                    continue
                }
                if (doc.has("evt") && !doc.has("ok")) continue  // periodic otg-ready event
                return doc
            }
        }
        throw IOException("กล่องไม่ตอบกลับ (timeout)")
    }

    private fun statusFrom(doc: JSONObject): OtgBoxStatus {
        if (!doc.optBoolean("ok", false)) throw IOException(doc.optString("error", "กล่องไม่ตอบสนอง"))
        val ap = doc.optJSONObject("ap") ?: JSONObject()
        val st = doc.optJSONObject("sta") ?: JSONObject()
        return OtgBoxStatus(
            provisioned = doc.optString("state") == "provisioned",
            mode = doc.optString("mode", "auto"),
            apSsid = ap.optString("ssid"),
            apHidden = ap.optBoolean("hidden", false),
            staSsid = st.optString("ssid"),
            version = doc.optString("ver"),
            proto = doc.optInt("proto", 1)
        )
    }

    private companion object {
        const val BAUD = 115200
        const val HANDSHAKE_RETRIES = 10
    }
}
