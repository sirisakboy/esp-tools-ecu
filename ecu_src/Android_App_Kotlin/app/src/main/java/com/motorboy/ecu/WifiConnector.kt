package com.motorboy.ecu

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkInfo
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
 * Dual-version automatic Wi-Fi join for the hidden MotorBoy SSID.
 *  - Android 8-9  (API 26-28): WifiConfiguration + BroadcastReceiver
 *  - Android 10+  (API 29+)  : WifiNetworkSpecifier + bindProcessToNetwork
 * The user never types the password; it is baked into BuildConfig.
 */
class WifiConnector(
    context: Context,
    private val ssid: String = BuildConfig.MB_SSID,
    private val pass: String = BuildConfig.MB_PASS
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
    private var receiver: BroadcastReceiver? = null
    private var timeout: Runnable? = null
    private var listener: Listener? = null

    fun connect(l: Listener) {
        disconnect()
        listener = l
        post(State.CONNECTING, ssid)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) connectModern() else connectLegacy()
    }

    fun disconnect() {
        timeout?.let { main.removeCallbacks(it) }
        timeout = null
        specCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        specCallback = null
        receiver?.let { runCatching { ctx.unregisterReceiver(it) } }
        receiver = null
        runCatching { cm.bindProcessToNetwork(null) }
        Ecu.network = null
    }

    private fun post(s: State, d: String) {
        main.post { listener?.onState(s, d) }
    }

    private fun armTimeout(ms: Long) {
        timeout?.let { main.removeCallbacks(it) }
        val r = Runnable {
            post(State.FAILED, "timeout")
        }
        timeout = r
        main.postDelayed(r, ms)
    }

    private fun bound(n: Network) {
        timeout?.let { main.removeCallbacks(it) }
        cm.bindProcessToNetwork(n)
        Ecu.network = n
        post(State.CONNECTED, ssid)
    }

    // ------------------------------------------------------------ Android 10+
    @RequiresApi(Build.VERSION_CODES.Q)
    private fun connectModern() {
        val specifier = WifiNetworkSpecifier.Builder()
            .setSsid(ssid)
            .setWpa2Passphrase(pass)
            .setIsHiddenSsid(true)
            .build()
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
                if (Ecu.network == network) {
                    Ecu.network = null
                    runCatching { cm.bindProcessToNetwork(null) }
                    post(State.LOST, ssid)
                }
            }
        }
        specCallback = cb
        // 30 s search window; the system shows no dialog for a known specifier after first approval.
        cm.requestNetwork(request, cb, 30_000)
    }

    // ----------------------------------------------------------- Android 8-9
    @Suppress("DEPRECATION")
    private fun connectLegacy() {
        if (!wifi.isWifiEnabled) wifi.isWifiEnabled = true
        val quoted = "\"$ssid\""

        val filter = IntentFilter().apply {
            addAction(WifiManager.NETWORK_STATE_CHANGED_ACTION)
        }
        val rx = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                val info = intent.getParcelableExtra<NetworkInfo>(WifiManager.EXTRA_NETWORK_INFO)
                if (info == null) return
                if (info.isConnected) {
                    if (wifi.connectionInfo?.ssid == quoted) tryBind(0)
                } else if (info.state == NetworkInfo.State.DISCONNECTED && Ecu.network != null) {
                    Ecu.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        receiver = rx
        ContextCompat.registerReceiver(ctx, rx, filter, ContextCompat.RECEIVER_NOT_EXPORTED)

        val conf = WifiConfiguration().apply {
            SSID = quoted
            preSharedKey = "\"$pass\""
            hiddenSSID = true
            status = WifiConfiguration.Status.ENABLED
            allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK)
            allowedProtocols.set(WifiConfiguration.Protocol.RSN)
            allowedPairwiseCiphers.set(WifiConfiguration.PairwiseCipher.CCMP)
            allowedGroupCiphers.set(WifiConfiguration.GroupCipher.CCMP)
        }
        wifi.configuredNetworks?.filter { it.SSID == quoted }?.forEach { wifi.removeNetwork(it.networkId) }
        val id = wifi.addNetwork(conf)
        if (id < 0) {
            post(State.FAILED, "addNetwork")
            return
        }
        armTimeout(35_000)
        wifi.disconnect()
        wifi.enableNetwork(id, true)
        wifi.reconnect()
        // Already attached? (receiver only fires on changes)
        if (wifi.connectionInfo?.ssid == quoted) tryBind(0)
    }

    @Suppress("DEPRECATION")
    private fun tryBind(attempt: Int) {
        val n = cm.allNetworks.firstOrNull {
            cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        }
        if (n != null) {
            bound(n)
        } else if (attempt < 8) {
            main.postDelayed({ tryBind(attempt + 1) }, 400)
        }
    }
}
