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
import android.net.Uri
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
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
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button
    private lateinit var otgBtn: Button

    private lateinit var wifi: WifiConnector
    private lateinit var ota: OtaManager
    private var otg: OtgProvisioner? = null

    // OTG setup panel (first-time setup and reset - USB only, there is no MB-SETUP AP)
    private lateinit var setupPanel: LinearLayout
    private lateinit var setupStatus: TextView
    private lateinit var staSsidInput: EditText
    private lateinit var staPassInput: EditText
    private lateinit var apSsidInput: EditText
    private lateinit var apPassInput: EditText
    private val modeButtons = mutableListOf<Button>()
    private var otgMode = "auto"
    private var otgApHidden = true
    private var otgBusy = false
    private var otgDeviceState: JSONObject? = null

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
        otgBtn = Button(this).apply {
            text = "ตั้งค่า / รีเซ็ตผ่าน OTG (USB)"; visibility = View.GONE
            setOnClickListener { showOtgSetup() }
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
            addView(otgBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 16 })
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        root.addView(buildSetupPanel(), FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        ContextCompat.registerReceiver(this, batteryRx, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)

        onBackPressedDispatcher.addCallback(this, object : androidx.activity.OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (setupPanel.visibility == View.VISIBLE && CredentialStore.load(this@MainActivity) != null) {
                    setupPanel.visibility = View.GONE
                    begin()
                } else if (web.canGoBack()) web.goBack() else finish()
            }
        })
        begin()
    }

    // ------------------------------------------------------------------ OTG setup panel
    private fun brandLabel(): TextView = TextView(this).apply {
        text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
        setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
        typeface = Typeface.DEFAULT_BOLD
    }

    private fun field(hint: String, secret: Boolean = false): EditText = EditText(this).apply {
        this.hint = hint
        setHintTextColor(Color.GRAY); setTextColor(Color.WHITE)
        gravity = Gravity.CENTER; textSize = 15f
        if (secret) {
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
    }

    private fun buildSetupPanel(): LinearLayout {
        setupStatus = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 14f; gravity = Gravity.CENTER
        }
        staSsidInput = field("ชื่อ Wi-Fi ที่จะให้กล่องเชื่อม (ค้นหาได้)")
        staPassInput = field("รหัส Wi-Fi นั้น", secret = true)
        apSsidInput = field("ชื่อ Wi-Fi ของกล่อง (ว่าง = สุ่มให้)")
        apPassInput = field("รหัส Wi-Fi ของกล่อง (ว่าง = สุ่มให้)", secret = true)

        fun modeBtn(label: String, value: String): Button = Button(this).apply {
            text = label
            setOnClickListener { otgMode = value; styleModeButtons() }
            modeButtons.add(this)
        }
        val modeRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER
            addView(modeBtn("อัตโนมัติ", "auto"))
            addView(modeBtn("กล่องปล่อย Wi-Fi", "ap"))
            addView(modeBtn("เข้า Wi-Fi เดิม", "sta"))
        }
        val hiddenBtn = Button(this).apply {
            text = "ซ่อนชื่อ Wi-Fi กล่อง: เปิด"
            setOnClickListener { otgApHidden = !otgApHidden; text = if (otgApHidden) "ซ่อนชื่อ Wi-Fi กล่อง: เปิด" else "ซ่อนชื่อ Wi-Fi กล่อง: ปิด" }
        }
        val scanBtn = Button(this).apply {
            text = "ค้นหา Wi-Fi จากกล่อง"
            setOnClickListener { otgScan() }
        }
        val provisionBtn = Button(this).apply {
            text = "ตั้งค่ากล่อง (บันทึกและรีสตาร์ท)"
            setOnClickListener { otgProvision() }
        }
        val resetBtn = Button(this).apply {
            text = "รีเซ็ตกล่องใหม่จากโรงงาน"
            setOnClickListener { otgResetConfirm() }
        }

        setupPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            visibility = View.GONE
            addView(brandLabel())
            addView(setupStatus, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(modeRow, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(hiddenBtn)
            addView(staSsidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 24 })
            addView(scanBtn)
            addView(staPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(apSsidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(apPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(provisionBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 32 })
            addView(resetBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 120).apply { topMargin = 16 })
        }
        styleModeButtons()
        return setupPanel
    }

    private fun styleModeButtons() {
        modeButtons.forEach { b ->
            val active = when (b.text.toString()) {
                "อัตโนมัติ" -> otgMode == "auto"
                "กล่องปล่อย Wi-Fi" -> otgMode == "ap"
                else -> otgMode == "sta"
            }
            b.setBackgroundColor(if (active) Color.parseColor("#00E5FF") else Color.parseColor("#222838"))
            b.setTextColor(if (active) Color.BLACK else Color.WHITE)
        }
        val wantSta = otgMode != "ap"
        val wantAp = otgMode != "sta"
        staSsidInput.isEnabled = wantSta
        staPassInput.isEnabled = wantSta
        apSsidInput.isEnabled = wantAp
        apPassInput.isEnabled = wantAp
    }

    private fun setupMsg(msg: String) {
        setupStatus.text = msg
    }

    private fun otgFail(msg: String) {
        otgBusy = false
        setupMsg("ตั้งค่าไม่สำเร็จ: $msg")
    }

    /** Shows the OTG wizard and starts the USB handshake. */
    private fun showOtgSetup() {
        overlay.visibility = View.GONE
        setupPanel.visibility = View.VISIBLE
        otgBusy = false
        setupMsg("เสียบกล่องเข้ากับมือถือด้วยสาย OTG แล้วเปิดกล่อง\nแอปจะเชื่อมผ่าน OTG ให้อัตโนมัติ (การตั้งค่าครั้งแรกและการรีเซ็ต ทำได้ทาง USB เท่านั้น)")
        val p = otg ?: OtgProvisioner(this).also { otg = it }
        if (otgDeviceState != null) { setupMsg(readyMessage(otgDeviceState!!)); return }
        p.requestPermission { granted ->
            runOnUiThread {
                if (!granted) { otgFail("ไม่ได้รับอนุญาตให้ใช้ USB"); return@runOnUiThread }
                otgConnect()
            }
        }
    }

    private fun readyMessage(j: JSONObject): String {
        val provisioned = j.optString("state") == "provisioned"
        val haveToken = CredentialStore.load(this) != null
        return when {
            !provisioned -> "กล่องพร้อมตั้งค่า (ยังไม่เคยตั้ง) — เลือกโหมด Wi-Fi แล้วกด “ตั้งค่ากล่อง”"
            haveToken -> "กล่องถูกตั้งค่าไว้แล้ว (มี token ในเครื่องนี้) — แก้ค่า Wi-Fi ได้เลย หรือรีเซ็ตใหม่"
            else -> "กล่องถูกตั้งค่าไว้กับ token อื่น — แก้ค่า/รีเซ็ตต้องใช้ token เดิม (ถ้าลืม ต้องกู้ค่าจากเครื่องที่ตั้งค่าไว้)"
        }
    }

    private fun otgConnect() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("กำลังเชื่อม OTG... (ถ้าไม่ตอบ ให้ถอด-เสียบสาย USB ใหม่)")
        otg?.connect { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "ติดต่อกล่องผ่าน USB ไม่ได้") ?: "ติดต่อกล่องผ่าน USB ไม่ได้")
                    return@runOnUiThread
                }
                otgDeviceState = j
                if (j.optString("state") == "provisioned") {
                    val c = CredentialStore.load(this)
                    if (c != null) Ecu.token = c.token
                }
                setupMsg(readyMessage(j))
            }
        }
    }

    private fun otgScan() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("สั่งกล่องค้นหา Wi-Fi รอบตัว...")
        otg?.scan { nets ->
            runOnUiThread {
                otgBusy = false
                if (nets.isEmpty()) { otgFail("ไม่พบเครือข่าย (ลองกดเชื่อม OTG ใหม่ก่อนค้นหา)"); return@runOnUiThread }
                val names = nets.map { n -> "${n.ssid}  (${n.rssi} dBm${if (n.auth) "" else ", เปิด"})" }.toTypedArray()
                AlertDialog.Builder(this)
                    .setTitle("เลือก Wi-Fi ที่กล่องเห็น")
                    .setItems(names) { _, which -> staSsidInput.setText(nets[which].ssid) }
                    .setNegativeButton("ยกเลิก", null)
                    .show()
                setupMsg("เลือก Wi-Fi แล้วกรอกรหัส แล้วกด “ตั้งค่ากล่อง”")
            }
        }
    }

    private fun otgProvision() {
        if (otgBusy) return
        val apSsid = apSsidInput.text.toString().trim()
        val apPass = apPassInput.text.toString()
        val staSsid = staSsidInput.text.toString().trim()
        val staPass = staPassInput.text.toString()
        if (otgMode != "ap" && (staSsid.isEmpty() || staPass.length < 8)) {
            setupMsg("ต้องระบุชื่อ Wi-Fi และรหัส (อย่างน้อย 8 ตัว) ที่จะให้กล่องเชื่อม"); return
        }
        if (otgMode != "sta" && apPass.isNotEmpty() && apPass.length < 8) {
            setupMsg("รหัส Wi-Fi ของกล่องต้องยาวอย่างน้อย 8 ตัว (หรือเว้นว่างให้กล่องสุ่มให้)"); return
        }
        otgBusy = true
        setupMsg("กำลังบันทึกค่าลงกล่อง... (กล่องจะรีสตาร์ทเอง)")
        val c = CredentialStore.load(this)
        otg?.provision(otgMode, apSsid, apPass, staSsid, staPass, otgApHidden, c?.token) { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "กล่องไม่ยอมรับค่า") ?: "กล่องไม่ยอมรับค่า")
                    return@runOnUiThread
                }
                val ap = j.optJSONObject("ap") ?: JSONObject()
                val saved = Credentials(
                    apSsid = ap.optString("ssid", apSsid),
                    apPass = ap.optString("pass", apPass).ifBlank { apPass },
                    token = j.optString("token", ""),
                    apHidden = ap.optBoolean("hidden", otgApHidden),
                    mode = j.optString("mode", otgMode),
                    staSsid = staSsid,
                    staIp = ""
                )
                CredentialStore.save(this, saved)
                otgDeviceState = null
                setupPanel.visibility = View.GONE
                otg?.close()
                begin()  // the box reboots with the new Wi-Fi; the normal connect flow takes over
            }
        }
    }

    private fun otgResetConfirm() {
        AlertDialog.Builder(this)
            .setTitle("รีเซ็ตกล่อง?")
            .setMessage("ลบชื่อ Wi-Fi, รหัส และ token ทั้งหมด แล้วตั้งค่าใหม่จากโรงงาน (กล่องจะรีสตาร์ท)\nกล่องที่ตั้งค่าแล้วต้องใช้ token ของเครื่องนี้ถึงจะรีเซ็ตได้")
            .setPositiveButton("รีเซ็ต") { _, _ -> otgReset() }
            .setNegativeButton("ยกเลิก", null)
            .show()
    }

    private fun otgReset() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("กำลังรีเซ็ตกล่อง...")
        val c = CredentialStore.load(this)
        otg?.factoryReset(c?.token) { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "รีเซ็ตไม่สำเร็จ") ?: "รีเซ็ตไม่สำเร็จ")
                    return@runOnUiThread
                }
                CredentialStore.clear(this)
                Ecu.token = ""
                otgDeviceState = null
                setupMsg("รีเซ็ตแล้ว — กล่องกลับเป็นของใหม่ ตั้งค่าใหม่ได้เลย")
            }
        }
    }

    // ------------------------------------------------------------------ flow
    private fun begin() {
        retry.visibility = View.GONE
        otgBtn.visibility = View.GONE
        spinner.visibility = View.VISIBLE
        overlay.visibility = View.VISIBLE
        status.text = getString(R.string.connecting)

        val need = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 33) need += Manifest.permission.NEARBY_WIFI_DEVICES
        else need += Manifest.permission.ACCESS_FINE_LOCATION
        val missing = need.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) startWifi() else permissions.launch(missing.toTypedArray())
    }

    /**
     * Auto-detect connect: in "auto"/"ap" the box always broadcasts its own AP, so the phone
     * joins it first. In "sta" (no AP) the box lives on the user's Wi-Fi and is found there
     * through mDNS ("motorboy-<id>.local"). If the AP join fails we also try mDNS before
     * giving up (the box may be reachable on the home network even in auto mode).
     */
    private fun startWifi() {
        val c = CredentialStore.load(this)
        if (c == null) {
            showOtgSetup()
            return
        }
        Ecu.token = c.token
        Ecu.host = c.host
        if (c.mode != "sta" && c.apSsid.isNotEmpty()) {
            wifi = WifiConnector(this, c.apSsid, c.apPass, hidden = c.apHidden)
            wifi.connect { state, detail ->
                when (state) {
                    WifiConnector.State.CONNECTING -> status.text = getString(R.string.connecting)
                    WifiConnector.State.CONNECTED -> onConnected()
                    WifiConnector.State.LOST -> if (!pageLoaded) { if (!discoverBox()) showFailure(getString(R.string.failed) + " ($detail)") }
                    WifiConnector.State.FAILED -> if (!discoverBox()) showFailure(getString(R.string.failed) + " ($detail)")
                }
            }
        } else {
            // STA-only: the phone must already be on the same Wi-Fi; find the box with mDNS.
            if (!discoverBox()) showFailure("ค้นหากล่องบนเครือข่ายไม่สำเร็จ (มือถือต้องอยู่ Wi-Fi เดียวกับกล่อง)")
        }
    }

    // ------------------------------------------------------------------ mDNS discovery (STA / fallback)
    private var nsd: NsdManager? = null
    private var nsdListener: NsdManager.DiscoveryListener? = null
    private var nsdBusy = false

    /**
     * Finds "motorboy-*.local" (HTTP) on the current network and opens the page on it.
     * Returns false when discovery cannot even start. A 20 s timeout reports failure.
     */
    private fun discoverBox(): Boolean {
        if (pageLoaded) return false
        if (nsdBusy) return true
        val manager = try {
            (getSystemService(Context.NSD_SERVICE) as NsdManager)
        } catch (e: Exception) {
            return false
        }
        nsdBusy = true
        nsd = manager
        status.text = getString(R.string.connecting) + " · ค้นหากล่องบนเครือข่าย..."
        val timeout = android.os.Handler(android.os.Looper.getMainLooper())
        val fail = Runnable {
            if (!nsdBusy || pageLoaded) return@Runnable
            nsdBusy = false
            stopDiscovery()
            showFailure("ไม่พบกล่องบนเครือข่ายนี้ (โหมดเข้า Wi-Fi เดิม: มือถือต้องอยู่ Wi-Fi เดียวกับกล่อง)")
        }
        timeout.postDelayed(fail, 20_000)
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(service: NsdServiceInfo) {
                if (!service.serviceName.startsWith("motorboy")) return
                manager.resolveService(service, object : NsdManager.ResolveListener {
                    override fun onServiceResolved(info: NsdServiceInfo) {
                        val ip = info.host?.hostAddress ?: return
                        timeout.removeCallbacks(fail)
                        nsdBusy = false
                        stopDiscovery()
                        Ecu.host = ip
                        onConnected()
                    }

                    override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                        // keep scanning; the discovery timeout is the safety net
                    }
                })
            }

            override fun onServiceLost(service: NsdServiceInfo) {}
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                timeout.removeCallbacks(fail)
                nsdBusy = false
                showFailure("ค้นหากล่องบนเครือข่ายไม่สำเร็จ (รหัส $errorCode)")
            }

            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        try {
            manager.discoverServices("_http._tcp.", NsdManager.PROTOCOL_DNS_SD, listener)
            nsdListener = listener
            return true
        } catch (e: Exception) {
            timeout.removeCallbacks(fail)
            nsdBusy = false
            return false
        }
    }

    private fun stopDiscovery() {
        val manager = nsd ?: return
        val listener = nsdListener
        nsd = null
        nsdListener = null
        if (listener != null) runCatching { manager.stopServiceDiscovery(listener) }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        if (!pageLoaded) {
            web.loadUrl(Ecu.base + "/", mapOf(Ecu.HEADER to Ecu.token))
        } else {
            web.reload()
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
        otgBtn.visibility = View.VISIBLE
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
        if (::wifi.isInitialized) wifi.disconnect()
        stopDiscovery()
        otg?.dispose()
        web.destroy()
        super.onDestroy()
    }
}
