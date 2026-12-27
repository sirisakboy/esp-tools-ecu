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
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button

    private lateinit var wifi: WifiConnector
    private lateinit var ota: OtaManager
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
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        wifi = WifiConnector(this)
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

    private fun startWifi() {
        wifi.connect { state, detail ->
            when (state) {
                WifiConnector.State.CONNECTING -> status.text = getString(R.string.connecting)
                WifiConnector.State.CONNECTED -> onConnected()
                WifiConnector.State.LOST -> if (!pageLoaded) showFailure(getString(R.string.failed) + " ($detail)")
                WifiConnector.State.FAILED -> showFailure(getString(R.string.failed) + " ($detail)")
            }
        }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        if (!pageLoaded) {
            web.loadUrl(Ecu.BASE + "/", mapOf(Ecu.HEADER to BuildConfig.MB_TOKEN))
        } else {
            web.reload()
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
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
        wifi.disconnect()
        web.destroy()
        super.onDestroy()
    }
}
