package com.motorboy.ecu

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.text.InputType
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import kotlin.concurrent.thread
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button
    private lateinit var setupAgain: Button
    private var wifiCb: ConnectivityManager.NetworkCallback? = null

    private lateinit var ota: OtaManager
    private lateinit var setupView: ScrollView
    private lateinit var ssidInput: EditText
    private lateinit var wifiPassInput: EditText
    private lateinit var setupStatus: TextView
    private lateinit var codeInput: EditText
    private lateinit var setupBtn: Button
    private var setupBusy = false
    private var pageLoaded = false
    private var chooserCb: ValueCallback<Array<Uri>>? = null

    private val chooser = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        chooserCb?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(r.resultCode, r.data))
        chooserCb = null
    }

    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
        if (res.values.all { it }) startWifi() else showFailure(getString(R.string.need_permission))
    }

    private val batteryRx = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) = pushBattery(i)
    }

    @SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0A0A12")) }

        ota = OtaManager(this) { json -> emitJs("nativeEvent('ota', ${JSONObject.quote(json.toString())})") }

        web = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0A0A12"))
            overScrollMode = View.OVER_SCROLL_NEVER
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                allowFileAccess = false
                allowContentAccess = false
                cacheMode = WebSettings.LOAD_NO_CACHE
                setSupportZoom(false)
                mediaPlaybackRequiresUserGesture = true
            }
            addJavascriptInterface(NativeBridge(this@MainActivity, ota) { r -> runOnUiThread { r() } }, "MotorBoyNative")
            webViewClient = SecureWebViewClient { started ->
                if (!started) {
                    pageLoaded = true
                    pushBattery(registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)))
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    view: WebView, cb: ValueCallback<Array<Uri>>, params: FileChooserParams
                ): Boolean {
                    chooserCb?.onReceiveValue(null)
                    chooserCb = cb
                    return try {
                        chooser.launch(params.createIntent())
                        true
                    } catch (e: Exception) {
                        chooserCb = null
                        false
                    }
                }
            }
        }
        root.addView(web, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // connection overlay
        status = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 16f; gravity = Gravity.CENTER
            typeface = Typeface.DEFAULT_BOLD
        }
        spinner = ProgressBar(this).apply { isIndeterminate = true }
        retry = Button(this).apply {
            text = getString(R.string.retry); visibility = View.GONE
            setOnClickListener { begin() }
        }
        setupAgain = Button(this).apply {
            text = "ตั้งค่ากล่องใหม่"; visibility = View.GONE
            setOnClickListener {
                CredentialStore.clear(this@MainActivity)
                Ecu.token = ""
                Ecu.host = Ecu.SETUP_HOST
                showSetup()
            }
        }
        val brand = TextView(this).apply {
            text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
            setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
            typeface = Typeface.DEFAULT_BOLD
        }
        overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            addView(brand)
            addView(spinner, LinearLayout.LayoutParams(160, 160).apply { topMargin = 48; bottomMargin = 32 })
            addView(status)
            addView(retry, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 32 })
            addView(setupAgain, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 120).apply { topMargin = 16 })
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // first-time setup panel (shown only while the device has no credentials yet)
        setupStatus = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 15f; gravity = Gravity.CENTER
        }
        codeInput = EditText(this).apply {
            hint = "รหัสบนกล่อง เช่น ABCD-EFGH"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
            gravity = Gravity.CENTER; textSize = 20f
        }
        ssidInput = EditText(this).apply {
            hint = "ชื่อ Wi-Fi บ้าน (SSID)"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE); textSize = 18f
        }
        wifiPassInput = EditText(this).apply {
            hint = "รหัส Wi-Fi บ้าน (8 ตัวขึ้นไป)"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE); textSize = 18f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        setupBtn = Button(this).apply {
            text = "ตั้งค่ากล่อง"
            setOnClickListener { runSetup() }
        }
        val setupPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            addView(TextView(this@MainActivity).apply {
                text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
                setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
                typeface = Typeface.DEFAULT_BOLD
            })
            addView(setupStatus, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(codeInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 24 })
            addView(ssidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(wifiPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 8 })
            addView(setupBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 24 })
        }
        setupView = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#0A0A12"))
            visibility = View.GONE
            addView(setupPanel)
        }
        root.addView(setupView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        ContextCompat.registerReceiver(this, batteryRx, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)

        onBackPressedDispatcher.addCallback(this, object : androidx.activity.OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else finish()
            }
        })
        begin()
    }

    // ------------------------------------------------------------------ flow
    private fun begin() {
        retry.visibility = View.GONE
        spinner.visibility = View.VISIBLE
        overlay.visibility = View.VISIBLE
        status.text = getString(R.string.connecting)

        val need = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 33) need += Manifest.permission.NEARBY_WIFI_DEVICES
        else need += Manifest.permission.ACCESS_FINE_LOCATION
        val missing = need.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) startWifi() else permissions.launch(missing.toTypedArray())
    }

    /** Router mode: the box is on the home Wi-Fi, so the normal network is used (no binding). */
    private fun startWifi() {
        val c = CredentialStore.load(this)
        if (c == null) {
            showSetup()
            return
        }
        Ecu.token = c.token
        watchWifi()
        findBox()
    }

    /**
     * Keeps [Ecu.network] on the home Wi-Fi, so the box is reached over Wi-Fi even when mobile
     * data is on (Android 8.1 may otherwise send LAN traffic over 4G). The MB-SETUP AP
     * (192.168.4.x) is ignored here; setup binds it separately.
     */
    private fun watchWifi() {
        if (wifiCb != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val req = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(n: Network) {
                val addrs = cm.getLinkProperties(n)?.linkAddresses ?: emptyList()
                if (addrs.any { it.address.hostAddress?.startsWith("192.168.4.") == true }) return
                Ecu.network = n
                runOnUiThread {
                    if (Ecu.token.isNotEmpty() && !setupBusy && setupView.visibility != View.VISIBLE) refreshHost()
                }
            }
            override fun onLost(n: Network) {
                if (Ecu.network == n) Ecu.network = null
            }
        }
        runCatching { cm.registerNetworkCallback(req, cb) }
        wifiCb = cb
    }

    private fun stopWatchWifi() {
        val cb = wifiCb ?: return
        wifiCb = null
        getSystemService(ConnectivityManager::class.java)?.let { runCatching { it.unregisterNetworkCallback(cb) } }
        Ecu.network = null
    }

    /** Silent re-check after the Wi-Fi comes back. Reloads the page only if the box IP changed. */
    private fun refreshHost() {
        thread(name = "mb-rediscover") {
            val found = runCatching { Discovery.find(3000, Ecu.network) }.getOrNull()
            if (found != null && found.provisioned && found.ip != Ecu.host) {
                runOnUiThread {
                    Ecu.host = found.ip
                    onConnected()
                }
            }
        }
    }

    /**
     * Looks for the box on the home LAN (UDP discovery). Retries until [untilMs], so the user
     * has time to switch the phone back to the home Wi-Fi after setup.
     */
    private fun findBox(untilMs: Long = System.currentTimeMillis() + 30_000L) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.VISIBLE
        retry.visibility = View.GONE
        setupAgain.visibility = View.GONE
        status.text = getString(R.string.connecting)
        thread(name = "mb-discover") {
            val found = runCatching { Discovery.find(3000, Ecu.network) }.getOrNull()
            runOnUiThread {
                when {
                    found != null && !found.provisioned -> showSetup()
                    found != null -> {
                        Ecu.host = found.ip
                        onConnected()
                    }
                    System.currentTimeMillis() < untilMs -> findBox(untilMs)
                    else -> showFailure(getString(R.string.failed) +
                        "\nไม่พบกล่องในเครือข่าย Wi-Fi นี้\nตรวจว่ามือถือเชื่อม Wi-Fi บ้านเดียวกับกล่องและกล่องเปิดอยู่\n" +
                        "ถ้าเปลี่ยนรหัส Wi-Fi บ้านหรือกล่องถูกรีเซ็ต ให้กด \"ตั้งค่ากล่องใหม่\"")
                }
            }
        }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        // Always load from the current Ecu.host, so a new box IP after a DHCP change is used.
        web.loadUrl(Ecu.base + "/", mapOf(Ecu.HEADER to Ecu.token))
    }

    // ------------------------------------------------------------------ first-time setup
    private fun showSetup() {
        overlay.visibility = View.GONE
        setupView.visibility = View.VISIBLE
        setupBtn.isEnabled = true
        setupStatus.text = "ตั้งค่ากล่องครั้งแรก\n" +
            "1) เปิดข้อมูลมือถือ ปิดไว้ แล้วให้ Wi-Fi เชื่อม MB-SETUP\n" +
            "2) กรอกรหัสที่พิมพ์ไว้บนกล่อง ECU\n" +
            "3) กรอกชื่อและรหัส Wi-Fi บ้าน (กล่องจะไปเชื่อมเราเตอร์นี้)\n" +
            "4) กดตั้งค่า แล้วเปลี่ยนมือถือกลับไป Wi-Fi บ้าน\n\n" +
            "ถ้าเปลี่ยน Wi-Fi บ้าน: กดค้างปุ่ม FLASH บนกล่อง 5 วินาที กล่องจะกลับไปโหมด MB-SETUP ใช้รหัสเดิมบนกล่องได้\n\n" +
            "ถ้าเชื่อม MB-SETUP ไม่ได้อัตโนมัติ: เลือก MB-SETUP ในการตั้งค่า Wi-Fi ของมือถือ แล้วกลับมากดตั้งค่า"
    }

    private fun setupFailed(msg: String) {
        setupBusy = false
        setupBtn.isEnabled = true
        setupStatus.text = "ตั้งค่าไม่สำเร็จ: $msg"
    }

    /** Joins the open MB-SETUP AP, sends the one-time code and the home Wi-Fi name/password. */
    private fun runSetup() {
        if (setupBusy) return
        stopWatchWifi()  // setup binds the MB-SETUP AP itself
        val code = codeInput.text.toString().trim()
        val ssid = ssidInput.text.toString().trim()
        val wpass = wifiPassInput.text.toString()
        if (code.length < 6) { setupStatus.text = "รหัสสั้นเกินไป"; return }
        if (ssid.isEmpty() || ssid.length > 32) { setupStatus.text = "กรอกชื่อ Wi-Fi บ้านให้ถูกต้อง"; return }
        if (wpass.length < 8 || wpass.length > 63) { setupStatus.text = "รหัส Wi-Fi บ้านต้องมี 8-63 ตัวอักษร"; return }
        setupBusy = true
        setupBtn.isEnabled = false
        setupStatus.text = "กำลังเชื่อมต่อ MB-SETUP..."
        val setupNet = WifiConnector(this, "MB-SETUP", "", hidden = false)
        setupNet.connect { state, detail ->
            when (state) {
                WifiConnector.State.CONNECTING -> Unit
                WifiConnector.State.CONNECTED -> if (setupBusy) thread(name = "mb-setup") { postSetup(code, ssid, wpass, setupNet) }
                WifiConnector.State.LOST, WifiConnector.State.FAILED -> if (setupBusy) setupFailed("เชื่อมต่อ MB-SETUP ไม่ได้ ($detail)")
            }
        }
    }

    private fun postSetup(code: String, ssid: String, wpass: String, net: WifiConnector) {
        try {
            Ecu.host = Ecu.SETUP_HOST
            val c = Ecu.open("/api/setup", 6000, 15000)
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            val body = JSONObject().put("code", code).put("wifiSsid", ssid).put("wifiPass", wpass)
            c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val http = c.responseCode
            val resp = (if (http in 200..299) c.inputStream else c.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            c.disconnect()
            val j = JSONObject(resp)
            if (http != 200 || !j.optBoolean("ok", false)) {
                runOnUiThread { net.disconnect(); setupFailed(j.optString("error", "HTTP $http")) }
                return
            }
            val token = j.getString("token")
            CredentialStore.save(this, Credentials(token))
            Ecu.token = token
            runOnUiThread {
                setupBusy = false
                net.disconnect()
                setupView.visibility = View.GONE
                codeInput.setText("")
                wifiPassInput.setText("")
                // The box restarts and joins the home router. The phone must go back to the home Wi-Fi.
                overlay.visibility = View.VISIBLE
                spinner.visibility = View.VISIBLE
                retry.visibility = View.GONE
                status.text = "ตั้งค่าเสร็จแล้ว กล่องกำลังเชื่อม Wi-Fi บ้าน\nเปลี่ยนมือถือกลับไป Wi-Fi บ้าน แล้วรอสักครู่"
                watchWifi()
                findBox(System.currentTimeMillis() + 90_000L)
            }
        } catch (e: Exception) {
            runOnUiThread { net.disconnect(); setupFailed(e.message ?: "ผิดพลาด") }
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
        setupAgain.visibility = View.VISIBLE
        status.text = msg
    }

    // ------------------------------------------------------------------ JS helpers
    private fun emitJs(call: String) {
        runOnUiThread {
            web.evaluateJavascript(
                "(function(){var g=window.MOTORBOY&&MOTORBOY.PROJECT&&MOTORBOY.PROJECT.GARAGE;if(g){g.$call;}})();", null
            )
        }
    }

    private fun pushBattery(i: Intent?) {
        if (i == null || !pageLoaded) return
        val level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        if (level < 0 || scale <= 0) return
        val pct = level * 100 / scale
        val status = i.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
        emitJs("setPhoneBattery($pct, $charging)")
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(batteryRx) }
        stopWatchWifi()
        web.destroy()
        super.onDestroy()
    }
}
