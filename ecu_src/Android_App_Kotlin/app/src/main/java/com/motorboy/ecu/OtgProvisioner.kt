package com.motorboy.ecu

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.hoho.android.usbserial.driver.UsbSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Talks to the ESP8266 over the USB port (OTG) using the MotorBoy provisioning protocol:
 * one JSON object per line, 115200 8N1. Protocol contract: PROVISIONING_OTG.md (repo root).
 *
 * First-time setup is mandatory over this link (no MB-SETUP AP any more):
 *   1. [connect]  - open the USB serial port, handshake {"cmd":"otg"}, read the box state
 *   2. [scan]     - the box lists the Wi-Fi networks it can see (for the STA role)
 *   3. [provision]- send the chosen Wi-Fi role/config; the box answers with the issued
 *                   token + AP credentials and reboots
 *   4. [factoryReset] - wipes the box (needs the current token once it is provisioned)
 */
class OtgProvisioner(private val ctx: Context) {

    data class ScanNet(val ssid: String, val rssi: Int, val auth: Boolean)

    private val main = Handler(Looper.getMainLooper())
    private val usb = ctx.getSystemService(Context.USB_SERVICE) as UsbManager
    private var port: UsbSerialPort? = null
    private var permissionCb: ((Boolean) -> Unit)? = null
    private val rx = StringBuilder()

    private val permissionRx = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            val granted = i.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
            val cb = permissionCb
            permissionCb = null
            cb?.invoke(granted)
        }
    }

    // ------------------------------------------------------------------ device / permission

    fun findDriver(): UsbSerialDriver? =
        UsbSerialProber.getDefaultProber().findAllDrivers(usb).firstOrNull()

    fun device(): UsbDevice? = findDriver()?.device

    fun hasPermission(): Boolean {
        val d = device() ?: return false
        return usb.hasPermission(d)
    }

    private var receiverRegistered = false

    fun requestPermission(cb: (Boolean) -> Unit) {
        val d = device()
        if (d == null) {
            cb(false)
            return
        }
        if (usb.hasPermission(d)) {
            cb(true)
            return
        }
        permissionCb = cb
        if (!receiverRegistered) {
            ContextCompat.registerReceiver(ctx, permissionRx, IntentFilter(ACTION_USB_PERMISSION), ContextCompat.RECEIVER_NOT_EXPORTED)
            receiverRegistered = true
        }
        val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(ctx.packageName)
        val pi = PendingIntent.getBroadcast(ctx, 0, intent, flags)
        usb.requestPermission(d, pi)
    }

    /** Unregisters the USB-permission receiver and closes the port. Call from Activity.onDestroy(). */
    fun dispose() {
        if (receiverRegistered) {
            runCatching { ctx.unregisterReceiver(permissionRx) }
            receiverRegistered = false
        }
        closePort()
    }

    // ------------------------------------------------------------------ line transport

    private fun openPort() {
        closePort()
        val driver = findDriver() ?: throw IllegalStateException("ไม่พบอุปกรณ์ USB serial (เสียบสาย OTG อีกครั้ง)")
        val p = driver.ports[0]
        p.open(usb.openDevice(driver.device))
        p.setParameters(BAUD, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        port = p
    }

    private fun closePort() {
        val p = port
        port = null
        rx.setLength(0)
        if (p != null) runCatching { p.close() }
    }

    private fun send(line: String) {
        val p = port ?: throw IllegalStateException("USB ยังไม่เปิด")
        p.write((line + "\n").toByteArray(Charsets.UTF_8), WRITE_TIMEOUT_MS)
    }

    /** Reads one JSON line; keeps partial data between calls. Null = timed out. */
    private fun readLine(timeoutMs: Long): String? {
        val p = port ?: throw IllegalStateException("USB ยังไม่เปิด")
        val deadline = System.currentTimeMillis() + timeoutMs
        val buf = ByteArray(256)
        while (System.currentTimeMillis() < deadline) {
            val nl = rx.indexOf("\n")
            if (nl >= 0) {
                val line = rx.substring(0, nl).trim()
                rx.delete(0, nl + 1)
                if (line.isNotEmpty()) return line
                continue
            }
            if (rx.length > 4096) rx.setLength(0)
            val wait = minOf(deadline - System.currentTimeMillis(), 200L)
            val n = try {
                p.read(buf, wait.coerceAtLeast(50L).toInt())
            } catch (e: Exception) {
                if (System.currentTimeMillis() >= deadline) 0 else throw e
            }
            if (n > 0) rx.append(String(buf, 0, n, Charsets.UTF_8))
        }
        val nl = rx.indexOf("\n")
        if (nl >= 0) {
            val line = rx.substring(0, nl).trim()
            rx.delete(0, nl + 1)
            if (line.isNotEmpty()) return line
        }
        return null
    }

    private fun readJson(timeoutMs: Long): JSONObject? {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val line = readLine(deadline - System.currentTimeMillis()) ?: return null
            val j = runCatching { JSONObject(line) }.getOrNull() ?: continue
            if (j.has("ok")) return j  // skip the periodic {"evt":"otg-ready"} greetings
        }
        return null
    }

    private fun onUi(cb: (JSONObject?) -> Unit, value: JSONObject?) {
        main.post { cb(value) }
    }

    private fun exec(cb: (JSONObject?) -> Unit, block: () -> JSONObject) {
        thread(name = "mb-otg") {
            val result = try {
                block()
            } catch (e: Exception) {
                JSONObject().put("ok", false).put("error", e.message ?: "ผิดพลาด")
            }
            onUi(cb, result)
        }
    }

    // ------------------------------------------------------------------ protocol steps

    /**
     * Opens the port and handshakes. Most NodeMCU-style boards auto-reset when the port
     * opens, so a few retries cover the reboot + the 5 s service window. Null on failure.
     */
    fun connect(cb: (JSONObject?) -> Unit) {
        thread(name = "mb-otg") {
            var lastError = "ไม่ตอบสนอง"
            repeat(10) {
                try {
                    openPort()
                    rx.setLength(0)
                    send(PROTO_HELLO)
                    val j = readJson(HANDSHAKE_TIMEOUT_MS)
                    if (j != null && j.optBoolean("ok", false)) {
                        onUi(cb, j)
                        return@thread
                    }
                    if (j != null) lastError = j.optString("error", lastError)
                } catch (e: Exception) {
                    lastError = e.message ?: lastError
                }
                closePort()
                runCatching { Thread.sleep(700) }
            }
            onUi(cb, JSONObject().put("ok", false).put("error", lastError))
        }
    }

    /** {"cmd":"scan"} -> list of networks the box can see. */
    fun scan(cb: (List<ScanNet>) -> Unit) {
        exec({ j -> cb(toNets(j)) }, {
            send(PROTO_SCAN)
            val j = readJson(SCAN_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (scan)")
            j
        })
    }

    /** {"cmd":"provision"} with the chosen Wi-Fi role. Response carries token + AP config. */
    fun provision(
        mode: String,
        apSsid: String,
        apPass: String,
        staSsid: String,
        staPass: String,
        hidden: Boolean,
        token: String?,
        cb: (JSONObject?) -> Unit
    ) {
        exec({ j -> j }, {
            val wf = JSONObject().put("mode", mode).put("hidden", hidden)
            if (apSsid.isNotBlank()) wf.put("ap_ssid", apSsid.trim())
            if (apPass.isNotBlank()) wf.put("ap_pass", apPass)
            if (staSsid.isNotBlank()) wf.put("sta_ssid", staSsid.trim())
            if (staPass.isNotBlank()) wf.put("sta_pass", staPass)
            val cmd = JSONObject().put("cmd", "provision").put("wifi", wf)
            if (!token.isNullOrBlank()) cmd.put("token", token)
            send(cmd.toString())
            val j = readJson(PROVISION_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (provision)")
            if (!j.optBoolean("ok", false)) throw IllegalStateException(j.optString("error", "ปฏิเสธคำสั่ง"))
            j
        })
    }

    /** {"cmd":"factory_reset"} - needs the current token once the box is provisioned. */
    fun factoryReset(token: String?, cb: (JSONObject?) -> Unit) {
        exec({ j -> j }, {
            val cmd = JSONObject().put("cmd", "factory_reset")
            if (!token.isNullOrBlank()) cmd.put("token", token)
            send(cmd.toString())
            val j = readJson(RESET_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (reset)")
            if (!j.optBoolean("ok", false)) throw IllegalStateException(j.optString("error", "ปฏิเสธคำสั่ง"))
            j
        })
    }

    fun close() {
        thread(name = "mb-otg-close") { closePort() }
    }

    // ------------------------------------------------------------------ helpers

    private fun toNets(j: JSONObject?): List<ScanNet> {
        if (j == null || !j.optBoolean("ok", false)) return emptyList()
        val arr = j.optJSONArray("networks") ?: return emptyList()
        val out = mutableListOf<ScanNet>()
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            out.add(ScanNet(o.optString("ssid"), o.optInt("rssi"), o.optBoolean("auth", true)))
        }
        return out.sortedByDescending { it.rssi }
    }

    companion object {
        const val ACTION_USB_PERMISSION = "com.motorboy.ecu.USB_PERMISSION"
        const val BAUD = 115200
        private const val WRITE_TIMEOUT_MS = 2000
        private const val HANDSHAKE_TIMEOUT_MS = 4000L
        private const val SCAN_TIMEOUT_MS = 9000L
        private const val PROVISION_TIMEOUT_MS = 10000L
        private const val RESET_TIMEOUT_MS = 10000L
        private const val PROTO_HELLO = "{\"cmd\":\"otg\"}"
        private const val PROTO_SCAN = "{\"cmd\":\"scan\"}"
    }
}
