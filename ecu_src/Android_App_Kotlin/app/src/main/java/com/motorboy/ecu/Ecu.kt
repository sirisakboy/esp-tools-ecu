package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/**
 * Shared access point to the box.
 * [host] is the setup AP address while the box is in first-time setup; after setup it is the
 * box's IP on the home Wi-Fi, found by [Discovery].
 */
object Ecu {
    const val SETUP_HOST = "192.168.4.1"
    const val HEADER = "X-MotorBoy-App"

    @Volatile
    var host: String = SETUP_HOST

    val base: String get() = "http://$host"

    /** Network to bind requests to (only during setup on the MB-SETUP AP); null = normal network. */
    @Volatile
    var network: Network? = null

    /** Per-device app token, loaded from [CredentialStore] (never compiled into the APK). */
    @Volatile
    var token: String = ""

    fun isEcuHost(h: String?): Boolean = h != null && h == host

    /** Opens a connection to the box with the app secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(base + path)
        val conn = (network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        conn.setRequestProperty(HEADER, token)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }
}
