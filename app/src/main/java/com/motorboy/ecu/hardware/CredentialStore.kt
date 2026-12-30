package com.motorboy.ecu.hardware

import android.content.Context
import androidx.core.content.edit
import com.motorboy.ecu.BuildConfig
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.Credentials
import com.motorboy.ecu.model.TelemetryConfig
import com.motorboy.ecu.model.TelemetrySensor

/**
 * Stores per-device ESP8266 Wi-Fi & token secrets privately (never compiled into the APK).
 * android:allowBackup="false" and dataExtractionRules keep secrets out of cloud backups.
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
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString("ssid", c.ssid)
            putString("pass", c.pass)
            putString("token", c.token)
        }
    }

    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            remove("ssid")
            remove("pass")
            remove("token")
        }
    }

    fun loadOtaUrl(ctx: Context): String {
        val saved = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString("ota_url", null)
        return if (!saved.isNullOrBlank()) saved else BuildConfig.MB_OTA_URL
    }

    fun saveOtaUrl(ctx: Context, url: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString("ota_url", url.trim())
        }
    }

    fun loadPreferredMode(ctx: Context): AppMode {
        val saved = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString("app_mode", null)
        if (saved == AppMode.HARDWARE.name && load(ctx) != null) return AppMode.HARDWARE
        return AppMode.DEMO
    }

    fun savePreferredMode(ctx: Context, mode: AppMode) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString("app_mode", mode.name)
        }
    }

    fun loadTelemetryConfig(ctx: Context): TelemetryConfig {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val defaults = TelemetryConfig()
        val rawSensors = p.getString("tel_sensors", null)
        val sensors = rawSensors
            ?.split(",")
            ?.mapNotNull { TelemetrySensor.fromKey(it.trim()) }
            ?.distinct()
            ?.takeIf { it.isNotEmpty() }
            ?: defaults.visibleSensors
        return TelemetryConfig(
            rpmMax = p.getInt("tel_rpm_max", defaults.rpmMax),
            rpmWarn = p.getInt("tel_rpm_warn", defaults.rpmWarn),
            tpsMax = p.getInt("tel_tps_max", defaults.tpsMax),
            ectMax = p.getInt("tel_ect_max", defaults.ectMax),
            ectWarnC = p.getFloat("tel_ect_warn", defaults.ectWarnC),
            batMinV = p.getFloat("tel_bat_min", defaults.batMinV),
            batMaxV = p.getFloat("tel_bat_max", defaults.batMaxV),
            batWarnV = p.getFloat("tel_bat_warn", defaults.batWarnV),
            batCritV = p.getFloat("tel_bat_crit", defaults.batCritV),
            o2MaxV = p.getFloat("tel_o2_max", defaults.o2MaxV),
            injMaxMs = p.getFloat("tel_inj_max", defaults.injMaxMs),
            visibleSensors = sensors
        ).normalized()
    }

    fun saveTelemetryConfig(ctx: Context, cfg: TelemetryConfig) {
        val clean = cfg.normalized()
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putInt("tel_rpm_max", clean.rpmMax)
            putInt("tel_rpm_warn", clean.rpmWarn)
            putInt("tel_tps_max", clean.tpsMax)
            putInt("tel_ect_max", clean.ectMax)
            putFloat("tel_ect_warn", clean.ectWarnC)
            putFloat("tel_bat_min", clean.batMinV)
            putFloat("tel_bat_max", clean.batMaxV)
            putFloat("tel_bat_warn", clean.batWarnV)
            putFloat("tel_bat_crit", clean.batCritV)
            putFloat("tel_o2_max", clean.o2MaxV)
            putFloat("tel_inj_max", clean.injMaxMs)
            putString("tel_sensors", clean.visibleSensors.joinToString(",") { it.key })
        }
    }
}
