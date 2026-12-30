package com.motorboy.ecu.hardware

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.motorboy.ecu.model.HotspotStatus
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

data class NetworkHubState(
    val hasInternet: Boolean = false,
    val hasCellularInternet: Boolean = false,
    val wifiPermissionGranted: Boolean = false,
    val hotspotStatus: HotspotStatus = HotspotStatus.Off
)

/**
 * Coordinates simultaneous Mobile Cellular Internet (4G/5G), ECU Wi-Fi routing,
 * and Local-Only Wi-Fi Hotspot without colliding or dropping internet connectivity.
 */
class ConnectivityHub(context: Context) {

    private val ctx = context.applicationContext
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val wifi = ctx.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val mainHandler = Handler(Looper.getMainLooper())

    private val _state = MutableStateFlow(NetworkHubState(wifiPermissionGranted = hasWifiPermission(ctx)))
    val state: StateFlow<NetworkHubState> = _state.asStateFlow()

    private val validatedInternetNets = linkedSetOf<Network>()
    private val cellularInternetNets = linkedSetOf<Network>()
    private var hotspotReservation: WifiManager.LocalOnlyHotspotReservation? = null
    private var callbacksRegistered = false

    private val internetCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            if (network == EcuNetwork.network) return
            updateInternetTrackers(network, added = true)
        }

        override fun onCapabilitiesChanged(network: Network, nc: NetworkCapabilities) {
            if (network == EcuNetwork.network) return
            val validInet = nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            updateInternetTrackers(network, added = validInet, caps = nc)
        }

        override fun onLost(network: Network) {
            updateInternetTrackers(network, added = false)
        }
    }

    private val cellularCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            synchronized(cellularInternetNets) {
                cellularInternetNets += network
                syncInternetState()
            }
        }

        override fun onLost(network: Network) {
            synchronized(cellularInternetNets) {
                cellularInternetNets -= network
                syncInternetState()
            }
        }
    }

    fun start() {
        if (callbacksRegistered) return
        callbacksRegistered = true
        refreshPermissions()
        runCatching {
            val inetReq = NetworkRequest.Builder()
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .build()
            cm.registerNetworkCallback(inetReq, internetCallback)
        }
        runCatching {
            val cellReq = NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR)
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .build()
            cm.registerNetworkCallback(cellReq, cellularCallback)
        }
        seedActiveNetwork()
    }

    fun refreshPermissions() {
        _state.update { it.copy(wifiPermissionGranted = hasWifiPermission(ctx)) }
    }

    private fun seedActiveNetwork() {
        val active = cm.activeNetwork
        if (active != null && active != EcuNetwork.network) {
            val nc = cm.getNetworkCapabilities(active)
            val valid = nc != null &&
                nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            if (valid) {
                updateInternetTrackers(active, added = true, caps = nc)
            }
        }
    }

    private fun updateInternetTrackers(
        network: Network,
        added: Boolean,
        caps: NetworkCapabilities? = cm.getNetworkCapabilities(network)
    ) {
        synchronized(validatedInternetNets) {
            if (added) {
                validatedInternetNets += network
                if (caps?.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) == true) {
                    synchronized(cellularInternetNets) { cellularInternetNets += network }
                }
            } else {
                validatedInternetNets -= network
                synchronized(cellularInternetNets) { cellularInternetNets -= network }
            }
            syncInternetState()
        }
    }

    private fun syncInternetState() {
        val preferred = synchronized(cellularInternetNets) {
            cellularInternetNets.lastOrNull()
        } ?: synchronized(validatedInternetNets) {
            validatedInternetNets.lastOrNull { it != EcuNetwork.network }
        }
        EcuNetwork.internetNetwork = preferred
        val hasCell = synchronized(cellularInternetNets) { cellularInternetNets.isNotEmpty() }
        val hasAny = preferred != null || synchronized(validatedInternetNets) {
            validatedInternetNets.any { it != EcuNetwork.network }
        }
        _state.update { it.copy(hasInternet = hasAny, hasCellularInternet = hasCell) }
    }

    fun startHotspot() {
        refreshPermissions()
        if (!hasWifiPermission(ctx)) {
            _state.update {
                it.copy(hotspotStatus = HotspotStatus.Error("ต้องอนุญาตสิทธิ์ Wi-Fi / อุปกรณ์ใกล้เคียงก่อน"))
            }
            return
        }
        if (hotspotReservation != null) return
        _state.update { it.copy(hotspotStatus = HotspotStatus.Starting) }

        val callback = object : WifiManager.LocalOnlyHotspotCallback() {
            override fun onStarted(reservation: WifiManager.LocalOnlyHotspotReservation?) {
                if (reservation == null) {
                    _state.update { it.copy(hotspotStatus = HotspotStatus.Error("เปิด Hotspot ไม่สำเร็จ")) }
                    return
                }
                hotspotReservation = reservation
                val (ssid, pass) = extractCredentials(reservation)
                _state.update { it.copy(hotspotStatus = HotspotStatus.Active(ssid, pass)) }
            }

            override fun onStopped() {
                hotspotReservation = null
                _state.update { it.copy(hotspotStatus = HotspotStatus.Off) }
            }

            override fun onFailed(reason: Int) {
                hotspotReservation = null
                val msg = when (reason) {
                    ERROR_INCOMPATIBLE_MODE -> "วิทยุ Wi-Fi กำลังเชื่อมต่อกล่อง ECU (โหมดแชร์อาจชนกันบนชิป Wi-Fi เดียว)"
                    ERROR_TETHERING_DISALLOWED -> "ระบบไม่อนุญาตให้เปิด Hotspot"
                    ERROR_NO_CHANNEL -> "ไม่พบช่องสัญญาณ Wi-Fi ว่าง"
                    else -> "เปิด Local Hotspot ไม่สำเร็จ (รหัส $reason)"
                }
                _state.update { it.copy(hotspotStatus = HotspotStatus.Error(msg)) }
            }
        }

        try {
            if (!wifi.isWifiEnabled && Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
                @Suppress("DEPRECATION")
                wifi.isWifiEnabled = true
            }
            wifi.startLocalOnlyHotspot(callback, mainHandler)
        } catch (_: SecurityException) {
            _state.update {
                it.copy(hotspotStatus = HotspotStatus.Error("ขาดสิทธิ์ Wi-Fi / ตำแหน่งสำหรับ Local Hotspot"))
            }
        } catch (e: Exception) {
            _state.update {
                it.copy(hotspotStatus = HotspotStatus.Error(e.message ?: "เปิด Hotspot ไม่สำเร็จ"))
            }
        }
    }

    fun stopHotspot() {
        runCatching { hotspotReservation?.close() }
        hotspotReservation = null
        _state.update { it.copy(hotspotStatus = HotspotStatus.Off) }
    }

    fun release() {
        stopHotspot()
        if (callbacksRegistered) {
            runCatching { cm.unregisterNetworkCallback(internetCallback) }
            runCatching { cm.unregisterNetworkCallback(cellularCallback) }
            callbacksRegistered = false
        }
        EcuNetwork.internetNetwork = null
    }

    private fun extractCredentials(res: WifiManager.LocalOnlyHotspotReservation): Pair<String, String> {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val softAp = res.softApConfiguration
            val ssid = softAp.ssid?.trim('"').orEmpty().ifBlank { "AlianECU-AP" }
            val pass = softAp.passphrase.orEmpty()
            return ssid to pass
        }
        @Suppress("DEPRECATION")
        val cfg = res.wifiConfiguration
        @Suppress("DEPRECATION")
        val ssid = cfg?.SSID?.trim('"').orEmpty().ifBlank { "AlianECU-AP" }
        @Suppress("DEPRECATION")
        val pass = cfg?.preSharedKey?.trim('"').orEmpty()
        return ssid to pass
    }

    companion object {
        fun hasWifiPermission(ctx: Context): Boolean {
            return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                ContextCompat.checkSelfPermission(
                    ctx,
                    Manifest.permission.NEARBY_WIFI_DEVICES
                ) == PackageManager.PERMISSION_GRANTED
            } else {
                ContextCompat.checkSelfPermission(
                    ctx,
                    Manifest.permission.ACCESS_FINE_LOCATION
                ) == PackageManager.PERMISSION_GRANTED
            }
        }
    }
}
