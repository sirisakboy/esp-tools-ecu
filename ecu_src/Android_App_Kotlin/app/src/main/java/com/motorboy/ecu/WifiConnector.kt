package com.motorboy.ecu

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.LinkProperties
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
 * The setup password is typed by the user during setup (MB-SETUP only); no stored password. An empty [pass] means an open
 * network, which is used only for the one-time setup AP ("MB-SETUP").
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
        if (Ecu.network == n) return  // already bound: avoid a second CONNECTED (second setup request)
        timeout?.let { main.removeCallbacks(it) }
        cm.bindProcessToNetwork(n)
        Ecu.network = n
        post(State.CONNECTED, ssid)
    }

    // ------------------------------------------------------------ Android 10+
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
                // Binding is handled by holdLegacyNetwork(); this only reports a drop.
                if (info.state == NetworkInfo.State.DISCONNECTED && Ecu.network != null) {
                    Ecu.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        receiver = rx
        ContextCompat.registerReceiver(ctx, rx, filter, ContextCompat.RECEIVER_NOT_EXPORTED)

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
        // configuredNetworks needs location permission on Android 8; without it the list is empty
        // and an old MB-SETUP entry stays behind, which makes addNetwork() return -1.
        if (ContextCompat.checkSelfPermission(ctx, android.Manifest.permission.ACCESS_FINE_LOCATION)
            != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            post(State.FAILED, "ต้องอนุญาตตำแหน่งก่อน (Android 8 ใช้สิทธิ์นี้อ่านรายการ Wi-Fi)")
            return
        }
        val old = wifi.configuredNetworks?.filter { it.SSID == quoted }.orEmpty()
        old.forEach { wifi.removeNetwork(it.networkId) }
        var id = wifi.addNetwork(conf)
        if (id < 0) {
            // Fallback: update the stored entry for the same SSID instead of adding a second one.
            val stored = wifi.configuredNetworks?.firstOrNull { it.SSID == quoted }
                ?: old.firstOrNull()
            android.util.Log.w("MotorBoyWifi", "addNetwork failed, stored=${stored?.networkId}")
            if (stored != null) {
                conf.networkId = stored.networkId
                id = wifi.updateNetwork(conf)
                if (id < 0) id = stored.networkId
            }
        }
        if (id < 0) {
            android.util.Log.e("MotorBoyWifi", "addNetwork and updateNetwork both failed for $quoted")
            post(State.FAILED, "addNetwork (ลองเปิด Wi-Fi ของมือถือเลือก MB-SETUP เองแล้วกดตั้งค่าอีกครั้ง)")
            return
        }
        armTimeout(35_000)
        wifi.disconnect()
        wifi.enableNetwork(id, true)
        wifi.reconnect()
        holdLegacyNetwork()
    }

    /**
     * Legacy (Android 8.x): keep the Wi-Fi network alive with a NetworkRequest (without this,
     * ConnectivityService tears down a Wi-Fi with no internet and the socket bind fails with
     * ENONET). Bind only when the network carries the ECU subnet (192.168.4.0/24). Matching on
     * the SSID or taking "any Wi-Fi" can pick the phone's home network instead.
     */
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
                if (Ecu.network == network) {
                    Ecu.network = null
                    runCatching { cm.bindProcessToNetwork(null) }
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
