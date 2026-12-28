package com.motorboy.ecu

import android.content.Context

/** App token issued by the box during first-time setup. The Wi-Fi password stays on the box. */
data class Credentials(val token: String)

/**
 * Stores the token in this app's private preferences (not in the APK, not in the repo).
 * android:allowBackup="false" in the manifest keeps the token out of cloud backups.
 */
object CredentialStore {
    private const val PREFS = "motorboy_device"

    fun load(ctx: Context): Credentials? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val token = p.getString("token", null) ?: return null
        if (token.length < 32) return null
        return Credentials(token)
    }

    /** Forgets the token so the setup screen opens again (e.g. after a factory reset). */
    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove("token").commit()
    }

    fun save(ctx: Context, c: Credentials) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("token", c.token)
            .commit()
    }
}
