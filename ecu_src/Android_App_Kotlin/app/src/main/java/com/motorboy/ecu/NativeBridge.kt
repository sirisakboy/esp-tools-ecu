package com.motorboy.ecu

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.widget.Toast
import java.io.File
import java.io.OutputStream
import kotlin.concurrent.thread

/** JS <-> Kotlin bridge exposed to the ECU page as `window.MotorBoyNative`. */
class NativeBridge(
    private val ctx: Context,
    private val ota: OtaManager,
    private val runUi: (() -> Unit) -> Unit
) {
    private val vibrator: Vibrator? = ctx.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator

    @JavascriptInterface
    fun token(): String = Ecu.token

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME

    /** Pattern in ms, comma separated (vibrate, pause, vibrate...) - same layout as navigator.vibrate. */
    @JavascriptInterface
    fun vibrate(csv: String) {
        val v = vibrator ?: return
        if (!v.hasVibrator()) return
        val p = csv.split(',').mapNotNull { it.trim().toLongOrNull()?.coerceIn(0, 400) }
        if (p.isEmpty()) return
        v.vibrate(VibrationEffect.createWaveform(longArrayOf(0L) + p, -1))
    }

    @JavascriptInterface
    fun otaInfo(): String = ota.info().toString()

    @JavascriptInterface
    fun otaCheck() = ota.check()

    /** Download a specific release from the manifest (newer or older: downgrade / rollback). */
    @JavascriptInterface
    fun otaCheckVersion(version: String) = ota.check(version.trim())

    @JavascriptInterface
    fun otaPush() = ota.push()

    /** Best profile for an ECM ID + image size. Returns JSON {confidence, profile, candidates}. */
    @JavascriptInterface
    fun profileMatch(ecmId: String, sizeBytes: String): String = runCatching {
        EcuProfiles.match(ctx, ecmId, sizeBytes.toLongOrNull() ?: 0L).toString()
    }.getOrElse { "{\"confidence\":\"none\"}" }

    /** Record a connection (auto on each new ECM ID, and again when the user names the car). Returns the stored row. */
    @JavascriptInterface
    fun profileLearn(ecmId: String, sizeBytes: String, model: String, year: String, ecuCode: String): String = runCatching {
        EcuProfiles.learn(ctx, ecmId, sizeBytes.toLongOrNull() ?: 0L, model, year, ecuCode).toString()
    }.getOrElse { "{\"error\":\"${(it.message ?: "learn failed").replace("\"", "'")}\"}" }

    /** Which read the next dump will be: "read0" (before repair) or "read1" (after). */
    @JavascriptInterface
    fun dumpNext(ecmId: String): String = runCatching { EcuProfiles.dumpNext(ctx, ecmId) }.getOrElse { "read0" }

    /** File name for the next dump (rule in profiles/README.md). Empty string on error. */
    @JavascriptInterface
    fun dumpName(ecmId: String, ecuCode: String, csOffset: String): String =
        runCatching { EcuProfiles.dumpName(ctx, ecmId, ecuCode, csOffset) }.getOrElse { "" }

    /** Start a new car with this ECM ID (the next dump becomes read0). */
    @JavascriptInterface
    fun dumpReset(ecmId: String) {
        runCatching { EcuProfiles.dumpReset(ctx, ecmId) }
    }

    /** Save all learned profiles to Downloads/MotorBoy so they can be sent to the repository. */
    @JavascriptInterface
    fun profileExport(): String = runCatching {
        val stamp = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US).format(java.util.Date())
        val text = EcuProfiles.learnedText(ctx)
        val where = save("ecu_profiles_learned_$stamp.json") { it.write(text.toByteArray(Charsets.UTF_8)) }
        runUi { Toast.makeText(ctx, "ส่งออกแล้ว: $where", Toast.LENGTH_LONG).show() }
        where
    }.getOrElse { "error: ${it.message}" }

    /** Download a file from the ECU (with the secret header) into Downloads/MotorBoy. */
    @JavascriptInterface
    fun download(path: String, name: String) {
        if (!path.startsWith("/api/download?f=")) return
        val safe = name.replace(Regex("[^A-Za-z0-9._-]"), "_")
        thread(name = "mb-download") {
            try {
                val c = Ecu.open(path, 6000, 60_000)
                if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
                val fileName = if (safe.endsWith(".bin")) safe else "$safe.bin"  // name is set by the caller (dump naming rule)
                val where = save(fileName) { out -> c.inputStream.use { it.copyTo(out) } }
                c.disconnect()
                runUi { Toast.makeText(ctx, "บันทึกแล้ว: $where", Toast.LENGTH_LONG).show() }
            } catch (e: Exception) {
                runUi { Toast.makeText(ctx, "บันทึกไฟล์ไม่สำเร็จ: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun save(fileName: String, writer: (OutputStream) -> Unit): String {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                put(MediaStore.Downloads.MIME_TYPE, "application/octet-stream")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/MotorBoy")
            }
            val uri = ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("สร้างไฟล์ไม่ได้")
            ctx.contentResolver.openOutputStream(uri)!!.use(writer)
            return "Download/MotorBoy/$fileName"
        }
        val dir = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: ctx.filesDir
        val f = File(dir, fileName)
        f.outputStream().use(writer)
        return f.absolutePath
    }
}
