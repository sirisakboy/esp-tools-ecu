package com.motorboy.ecu.hardware

import android.content.Context
import com.motorboy.ecu.BuildConfig
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.Credentials

/**
 * Stores per-device ESP8266 Wi-Fi & token secrets privately (never compiled into the APK).
 * android:allowBackup="false" in AndroidManifest keeps secrets out of cloud backups.
 */
object CredentialStore {
    private const val PREFS = "motorboy_device"

    fun load(ctx: Context): Credentials? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val ssid = p.getString("ssid", null) ?: return null
        val pass = p.getString("pass", null) ?: return null
        val token = p.getString("token", null) ?: return null
        if (ssid.isEmpty() || pass.length < 8 || token.length < 32) return null
        return Credentials(ssid, pass, token)
    }

    fun save(ctx: Context, c: Credentials) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("ssid", c.ssid)
            .putString("pass", c.pass)
            .putString("token", c.token)
            .apply()
    }

    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .remove("ssid")
            .remove("pass")
            .remove("token")
            .apply()
    }

    fun loadOtaUrl(ctx: Context): String {
        val saved = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString("ota_url", null)
        return if (!saved.isNullOrBlank()) saved else BuildConfig.MB_OTA_URL
    }

    fun saveOtaUrl(ctx: Context, url: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("ota_url", url.trim())
            .apply()
    }

    fun loadPreferredMode(ctx: Context): AppMode {
        val saved = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString("app_mode", null)
        if (saved == AppMode.HARDWARE.name && load(ctx) != null) return AppMode.HARDWARE
        return AppMode.DEMO
    }

    fun savePreferredMode(ctx: Context, mode: AppMode) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("app_mode", mode.name)
            .apply()
    }
}
