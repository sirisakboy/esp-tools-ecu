package com.motorboy.ecu

import android.content.Context

/**
 * Per-device secrets issued by the box during first-time setup over USB (OTG).
 *
 * Keys are written by [OtgProvisioner] once the box answers the provision command.
 * "ssid"/"pass" are the legacy keys of the pre-OTG app; they are still read so an
 * old install keeps working until re-provisioned.
 */
data class Credentials(
    val apSsid: String,
    val apPass: String,
    val token: String,
    val apHidden: Boolean = true,
    /** Wi-Fi role stored on the box: "auto" (AP+STA), "ap" or "sta". */
    val mode: String = "auto",
    val staSsid: String = "",
    /** IP to use for the STA-only role (empty = fall back to the box AP address). */
    val staIp: String = ""
) {
    val host: String get() = if (mode == "sta" && staIp.isNotBlank()) staIp else Ecu.AP_HOST
}

/**
 * Stores the device secrets in this app's private preferences (not in the APK, not in the repo).
 * android:allowBackup="false" in the manifest keeps the token out of cloud backups.
 */
object CredentialStore {
    private const val PREFS = "motorboy_device"

    fun load(ctx: Context): Credentials? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val ssid = p.getString("ap_ssid", null) ?: p.getString("ssid", null) ?: return null
        val pass = p.getString("ap_pass", null) ?: p.getString("pass", null) ?: return null
        val token = p.getString("token", null) ?: return null
        if (ssid.isEmpty() || pass.length < 8 || token.length < 32) return null
        return Credentials(
            apSsid = ssid,
            apPass = pass,
            token = token,
            apHidden = p.getBoolean("ap_hidden", true),
            mode = p.getString("mode", "auto") ?: "auto",
            staSsid = p.getString("sta_ssid", "") ?: "",
            staIp = p.getString("sta_ip", "") ?: ""
        )
    }

    fun save(ctx: Context, c: Credentials) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("ap_ssid", c.apSsid)
            .putString("ap_pass", c.apPass)
            .putString("token", c.token)
            .putBoolean("ap_hidden", c.apHidden)
            .putString("mode", c.mode)
            .putString("sta_ssid", c.staSsid)
            .putString("sta_ip", c.staIp)
            .commit()
    }

    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().commit()
    }
}
