package com.motorboy.ecu

import android.content.Context

/** Per-device secrets issued by the ECU during first-time setup. */
data class Credentials(val ssid: String, val pass: String, val token: String)

/**
 * Stores the device secrets in this app's private preferences (not in the APK, not in the repo).
 * android:allowBackup="false" in the manifest keeps the token out of cloud backups.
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
            .commit()
    }
}
