package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/** Shared access point to the ESP8266 (always through the bound Wi-Fi network). */
object Ecu {
    const val HOST = "192.168.4.1"
    const val BASE = "http://192.168.4.1"
    const val HEADER = "X-MotorBoy-App"

    @Volatile
    var network: Network? = null

    /** Per-device app token, loaded from [CredentialStore] (never compiled into the APK). */
    @Volatile
    var token: String = ""

    /** Opens a connection to the ECU with the app secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(BASE + path)
        val conn = (network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        conn.setRequestProperty(HEADER, token)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }
}
