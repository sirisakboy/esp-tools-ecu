package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/** Shared access point to the ESP8266 (always through the bound Wi-Fi network). */
object Ecu {
    const val HEADER = "X-MotorBoy-App"

    /** Default AP address; changed to a user network IP when the box runs in STA-only mode. */
    const val AP_HOST = "192.168.4.1"

    /**
     * Host the box is reachable on right now:
     *  - AP / AUTO mode: 192.168.4.1 (the box's own AP)
     *  - STA-only mode : the IP on the user's Wi-Fi (entered at OTG provisioning; the box also
     *    answers to "motorboy-<id>.local" via mDNS - resolve it with NsdManager if needed).
     */
    @Volatile
    var host: String = AP_HOST

    val base: String get() = "http://$host"

    /** Per-device app token, loaded from [CredentialStore] (never compiled into the APK). */
    @Volatile
    var token: String = ""

    /**
     * Wi-Fi network bound to this process (set by [WifiConnector]). All traffic to the box
     * goes through it; null = the box AP is not joined right now.
     */
    @Volatile
    var network: Network? = null

    /** Opens a connection to the ECU with the app secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(base + path)
        val conn = (network?.openConnection(url) ?: defaultNetworkOpen(url)) as HttpURLConnection
        conn.setRequestProperty(HEADER, token)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }

    /**
     * No bound ECU Wi-Fi: allowed ONLY in STA mode where the box lives on the phone's own
     * network (host differs from the AP address). Never send the secret header to the box AP
     * address through some other LAN - that would leak the token.
     */
    private fun defaultNetworkOpen(url: URL): java.net.URLConnection {
        if (host == AP_HOST) throw IllegalStateException("ยังไม่เชื่อมกับ Wi-Fi ของกล่อง")
        return url.openConnection()
    }
}
