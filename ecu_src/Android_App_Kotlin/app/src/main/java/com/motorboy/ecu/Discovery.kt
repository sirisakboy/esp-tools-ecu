package com.motorboy.ecu

import android.net.Network
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import org.json.JSONObject

/**
 * Finds the box on the home Wi-Fi by UDP broadcast (port 47808).
 * Sends "MOTORBOY?"; the box answers "MOTORBOY {json}". No secret is sent or received.
 */
object Discovery {
    const val PORT = 47808

    class Found(val ip: String, val provisioned: Boolean)

    /**
     * First box that answers within [timeoutMs], or null. Blocking: call off the UI thread.
     * With [network] (the home Wi-Fi) the broadcast goes out there even when mobile data is on;
     * if that bind fails it falls back to the default network.
     */
    fun find(timeoutMs: Int = 3000, network: Network? = null): Found? {
        val msg = "MOTORBOY?".toByteArray(Charsets.UTF_8)
        val bcast = InetAddress.getByName("255.255.255.255")
        val buf = ByteArray(512)
        DatagramSocket().use { s ->
            network?.let { n -> runCatching { n.bindSocket(s) } }
            s.broadcast = true
            s.soTimeout = 400
            val deadline = System.currentTimeMillis() + timeoutMs
            var lastSend = 0L
            while (System.currentTimeMillis() < deadline) {
                val now = System.currentTimeMillis()
                if (now - lastSend >= 500) {
                    s.send(DatagramPacket(msg, msg.size, bcast, PORT))
                    lastSend = now
                }
                try {
                    val p = DatagramPacket(buf, buf.size)
                    s.receive(p)
                    val text = String(p.data, 0, p.length, Charsets.UTF_8)
                    if (!text.startsWith("MOTORBOY ")) continue
                    val j = JSONObject(text.substring(9))
                    if (j.optString("name") != "MotorBoy") continue
                    val ip = p.address.hostAddress ?: continue
                    return Found(ip, j.optBoolean("provisioned", false))
                } catch (e: SocketTimeoutException) {
                    // no answer yet; the loop resends
                } catch (e: Exception) {
                    // malformed packet from another device; ignore
                }
            }
        }
        return null
    }
}
