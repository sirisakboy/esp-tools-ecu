package com.motorboy.ecu.hardware

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiConfiguration
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat

/**
 * Shared network handle bound to the ESP8266 softAP.
 */
object EcuNetwork {
    const val HOST = "192.168.4.1"
    const val BASE = "http://192.168.4.1"
    const val HEADER = "X-MotorBoy-App"

    @Volatile
    var network: Network? = null

    @Volatile
    var internetNetwork: Network? = null

    @Volatile
    var token: String = ""
}

/**
 * Dual-version automatic Wi-Fi join for the hidden MotorBoy SSID.
 *  - Android 8-9  (API 26-28): WifiConfiguration + BroadcastReceiver
 *  - Android 10+  (API 29+)  : WifiNetworkSpecifier + bindProcessToNetwork
 */
class WifiConnector(
    context: Context,
    private val ssid: String,
    private val pass: String,
    private val hidden: Boolean = true
) {
    enum class State { CONNECTING, CONNECTED, LOST, FAILED }

    fun interface Listener {
        fun onState(state: State, detail: String)
    }

    private val ctx = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val wifi = ctx.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    private var specCallback: ConnectivityManager.NetworkCallback? = null
    private var cellularKeepAliveCallback: ConnectivityManager.NetworkCallback? = null
    private var receiver: BroadcastReceiver? = null
    private var timeout: Runnable? = null
    private var listener: Listener? = null

    fun connect(l: Listener) {
        disconnect()
        listener = l
        post(State.CONNECTING, ssid)
        keepCellularInternetAlive()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            connectModern()
        } else {
            connectLegacy()
        }
    }

    fun disconnect() {
        timeout?.let { main.removeCallbacks(it) }
        timeout = null
        specCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        specCallback = null
        cellularKeepAliveCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        cellularKeepAliveCallback = null
        receiver?.let { runCatching { ctx.unregisterReceiver(it) } }
        receiver = null
        runCatching { cm.bindProcessToNetwork(null) }
        EcuNetwork.network = null
    }

    private fun keepCellularInternetAlive() {
        val req = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (network != EcuNetwork.network) {
                    EcuNetwork.internetNetwork = network
                }
            }
        }
        cellularKeepAliveCallback = cb
        runCatching { cm.requestNetwork(req, cb) }
    }

    private fun post(s: State, d: String) {
        main.post { listener?.onState(s, d) }
    }

    private fun armTimeout(ms: Long) {
        timeout?.let { main.removeCallbacks(it) }
        val r = Runnable { post(State.FAILED, "timeout") }
        timeout = r
        main.postDelayed(r, ms)
    }

    private fun bound(n: Network) {
        if (EcuNetwork.network == n) return
        timeout?.let { main.removeCallbacks(it) }
        // Bind ONLY EcuNetwork.network per-socket via network.openConnection(url) instead of
        // cm.bindProcessToNetwork(n) so Mobile 4G/5G Internet stays online without collision.
        EcuNetwork.network = n
        post(State.CONNECTED, ssid)
    }

    @RequiresApi(Build.VERSION_CODES.Q)
    private fun connectModern() {
        val specifier = WifiNetworkSpecifier.Builder().apply {
            setSsid(ssid)
            setIsHiddenSsid(hidden)
            if (pass.isNotEmpty()) setWpa2Passphrase(pass)
        }.build()
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .setNetworkSpecifier(specifier)
            .build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                main.post { bound(network) }
            }

            override fun onUnavailable() {
                post(State.FAILED, "unavailable")
            }

            override fun onLost(network: Network) {
                if (EcuNetwork.network == network) {
                    EcuNetwork.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        specCallback = cb
        cm.requestNetwork(request, cb, 30_000)
    }

    @Suppress("DEPRECATION")
    private fun connectLegacy() {
        if (!wifi.isWifiEnabled) wifi.isWifiEnabled = true
        val quoted = "\"$ssid\""
        val filter = IntentFilter(WifiManager.NETWORK_STATE_CHANGED_ACTION)
        val rx = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                val info = intent.getParcelableExtra<android.net.NetworkInfo>(WifiManager.EXTRA_NETWORK_INFO) ?: return
                if (info.state == android.net.NetworkInfo.State.DISCONNECTED && EcuNetwork.network != null) {
                    EcuNetwork.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        receiver = rx
        ContextCompat.registerReceiver(ctx, rx, filter, ContextCompat.RECEIVER_NOT_EXPORTED)

        val hasFineLoc = ContextCompat.checkSelfPermission(
            ctx,
            android.Manifest.permission.ACCESS_FINE_LOCATION
        ) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!hasFineLoc) {
            post(State.FAILED, "ขาดสิทธิ์ตำแหน่งสำหรับเชื่อม Wi-Fi")
            return
        }

        val conf = WifiConfiguration().apply {
            SSID = quoted
            hiddenSSID = hidden
            status = WifiConfiguration.Status.ENABLED
            if (pass.isNotEmpty()) {
                preSharedKey = "\"$pass\""
                allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK)
                allowedProtocols.set(WifiConfiguration.Protocol.RSN)
                allowedPairwiseCiphers.set(WifiConfiguration.PairwiseCipher.CCMP)
                allowedGroupCiphers.set(WifiConfiguration.GroupCipher.CCMP)
            } else {
                allowedKeyManagement.set(WifiConfiguration.KeyMgmt.NONE)
            }
        }
        val id = try {
            wifi.configuredNetworks?.filter { it.SSID == quoted }?.forEach { wifi.removeNetwork(it.networkId) }
            wifi.addNetwork(conf)
        } catch (_: SecurityException) {
            post(State.FAILED, "ขาดสิทธิ์ Wi-Fi / ตำแหน่ง")
            return
        }
        if (id < 0) {
            post(State.FAILED, "addNetwork")
            return
        }
        armTimeout(35_000)
        try {
            wifi.disconnect()
            wifi.enableNetwork(id, true)
            wifi.reconnect()
        } catch (_: SecurityException) {
            post(State.FAILED, "ขาดสิทธิ์ Wi-Fi")
            return
        }
        holdLegacyNetwork()
    }

    private fun holdLegacyNetwork() {
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onLinkPropertiesChanged(network: Network, lp: LinkProperties) {
                if (isEcuLink(lp)) main.post { bound(network) }
            }

            override fun onUnavailable() {
                post(State.FAILED, "ไม่พบเครือข่ายกล่อง 192.168.4.x")
            }

            override fun onLost(network: Network) {
                if (EcuNetwork.network == network) {
                    EcuNetwork.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        specCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        specCallback = cb
        cm.requestNetwork(request, cb, 30_000)
    }

    private fun isEcuLink(lp: LinkProperties): Boolean = lp.linkAddresses.any { la ->
        val a = la.address
        a is java.net.Inet4Address && a.hostAddress?.startsWith("192.168.4.") == true
    }
}
