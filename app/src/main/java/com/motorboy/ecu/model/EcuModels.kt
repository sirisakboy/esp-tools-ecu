package com.motorboy.ecu.model

enum class AppMode { DEMO, HARDWARE }

enum class DemoHeartbeatMode { FAST, SLOW, SILENT }

enum class LinkVisualState { IDLE, SEEK, OK, LOST }

enum class CueSeverity { IDLE, OK, WARN, CRIT, SEEK, NIGHT }

enum class ChecksumAlgo(val apiValue: String, val label: String) {
    AUTO("auto", "AUTO"),
    SUM16("16", "SUM16"),
    SUM32("32", "SUM32")
}

enum class SavedFileKind(val apiParam: String, val baseName: String) {
    DUMP("dump", "motorboy_dump.bin"),
    BACKUP("backup", "motorboy_backup.bin"),
    UPLOAD("upload", "motorboy_upload.bin")
}

enum class HealthStatus { OK, DEGRADED, FAULT, NO_DATA }

data class CueStripState(
    val clockSeverity: CueSeverity = CueSeverity.IDLE,
    val clockLabel: String = "เวลาปกติ",
    val carSeverity: CueSeverity = CueSeverity.IDLE,
    val carLabel: String = "ยังไม่มีข้อมูลแบตรถ",
    val phoneSeverity: CueSeverity = CueSeverity.IDLE,
    val phoneLabel: String = "ยังไม่ทราบแบตมือถือ",
    val linkSeverity: CueSeverity = CueSeverity.IDLE,
    val linkLabel: String = "ยังไม่เชื่อมต่อ",
    val carVoltage: Float? = null,
    val phonePct: Int? = null,
    val phoneCharging: Boolean = false,
    val isNight: Boolean = false
)

data class EcuLinkInfo(
    val ecu: Boolean = false,
    val rttMs: Int = 0,
    val ageMs: Long = 99_999L,
    val okCount: Int = 0,
    val errCount: Int = 0,
    val live: Boolean = false,
    val id: String = ""
)

data class EcuJobInfo(
    val kind: String = "none",
    val state: String = "idle",
    val stage: String = "",
    val pct: Int = 0,
    val done: Long = 0L,
    val total: Long = 0L,
    val msg: String = ""
) {
    val isRunning: Boolean get() = state == "running"
}

data class EcuFilesInfo(
    val uploadBytes: Long = 0L,
    val dumpBytes: Long = 0L,
    val backupBytes: Long = 0L,
    val freeBytes: Long = 0L
)

data class EcuStatus(
    val version: String = "",
    val isDemoFirmware: Boolean = false,
    val uptimeSec: Long = 0L,
    val heapBytes: Long = 0L,
    val nowMs: Long = 0L,
    val link: EcuLinkInfo = EcuLinkInfo(),
    val job: EcuJobInfo = EcuJobInfo(),
    val files: EcuFilesInfo = EcuFilesInfo()
)

data class HeartbeatBeat(
    val timestampMs: Long,
    val rttMs: Int
)

data class LiveTelemetry(
    val nowMs: Long = 0L,
    val seq: Long = 0L,
    val rttMs: Int = 0,
    val ageMs: Long = 99_999L,
    val ecu: Boolean = false,
    val rpm: Float? = null,
    val tps: Float? = null,
    val bat: Float? = null,
    val ect: Float? = null,
    val o2: Float? = null,
    val ign: Float? = null,
    val inj: Float? = null,
    val beats: List<HeartbeatBeat> = emptyList()
)

data class DtcCode(
    val code: Int,
    val active: Boolean
)

data class ChecksumReport(
    val size: Long = 0L,
    val sizeKb: Int = 0,
    val sizeOk: Boolean = false,
    val valid: Boolean = false,
    val valid16: Boolean = false,
    val valid32: Boolean = false,
    val algo: String = "none",
    val fixed: Boolean = false,
    val stored: Long = 0L,
    val expected: Long = 0L
)

data class OtaInfo(
    val enabled: Boolean = false,
    val manifestUrl: String = "",
    val version: String = "",
    val fwReady: Boolean = false,
    val fsReady: Boolean = false,
    val busy: Boolean = false
)

data class OtaEvent(
    val phase: String,
    val pct: Int,
    val msg: String
)

data class HealthCheckItem(
    val id: String,
    val name: String,
    val status: HealthStatus,
    val detail: String
)

data class LiveMapChannel(
    val key: String,
    val label: String,
    val table: Int,
    val offset: Int,
    val length: Int,
    val scale: Float,
    val bias: Float
)

data class DemoConfig(
    val heartbeatMode: DemoHeartbeatMode = DemoHeartbeatMode.FAST,
    val carVoltage: Float = 12.62f,
    val phonePctOverride: Int? = null,
    val nightOverride: Boolean? = null
)

data class Credentials(
    val ssid: String,
    val pass: String,
    val token: String
)

enum class TelemetrySensor(
    val key: String,
    val label: String,
    val fullName: String,
    val unit: String
) {
    TPS("tps", "TPS", "คันเร่ง (Throttle)", "%"),
    BAT("bat", "BAT", "แรงดันแบตเตอรี่", "V"),
    ECT("ect", "ECT", "อุณหภูมิหม้อน้ำ", "°C"),
    O2("o2", "O2", "เซ็นเซอร์ออกซิเจน", "V"),
    IGN("ign", "IGN", "องศาจุดระเบิด", "°"),
    INJ("inj", "INJ", "เวลาเปิดหัวฉีด", "ms"),
    RTT("rtt", "RTT", "ความหน่วง K-Line", "ms");

    companion object {
        val defaultVisible: List<TelemetrySensor> = listOf(TPS, BAT, ECT, O2, IGN, INJ)
        fun fromKey(key: String): TelemetrySensor? = entries.firstOrNull { it.key == key }
    }
}

data class TelemetryConfig(
    val rpmMax: Int = 12000,
    val rpmWarn: Int = 10000,
    val tpsMax: Int = 100,
    val ectMax: Int = 120,
    val ectWarnC: Float = 102f,
    val batMinV: Float = 10.0f,
    val batMaxV: Float = 16.0f,
    val batWarnV: Float = 12.1f,
    val batCritV: Float = 11.5f,
    val o2MaxV: Float = 1.2f,
    val injMaxMs: Float = 20.0f,
    val visibleSensors: List<TelemetrySensor> = TelemetrySensor.defaultVisible
) {
    fun normalized(): TelemetryConfig {
        val cleanRpmMax = rpmMax.coerceIn(6000, 18000)
        val cleanRpmWarn = rpmWarn.coerceIn(3000, cleanRpmMax)
        val cleanTpsMax = tpsMax.coerceIn(50, 100)
        val cleanEctMax = ectMax.coerceIn(100, 150)
        val cleanEctWarn = ectWarnC.coerceIn(75f, cleanEctMax.toFloat())
        val cleanBatMin = batMinV.coerceIn(8.0f, 11.5f)
        val cleanBatMax = batMaxV.coerceIn(14.0f, 18.0f)
        val cleanBatCrit = batCritV.coerceIn(11.5f, 12.8f)
        val cleanBatWarn = batWarnV.coerceIn((cleanBatCrit + 0.1f).coerceAtMost(13.5f), 13.5f)
        val cleanO2Max = o2MaxV.coerceIn(1.0f, 5.0f)
        val cleanInjMax = injMaxMs.coerceIn(10.0f, 30.0f)
        val cleanSensors = visibleSensors.distinct().ifEmpty { TelemetrySensor.defaultVisible }
        return copy(
            rpmMax = cleanRpmMax,
            rpmWarn = cleanRpmWarn,
            tpsMax = cleanTpsMax,
            ectMax = cleanEctMax,
            ectWarnC = cleanEctWarn,
            batMinV = cleanBatMin,
            batMaxV = cleanBatMax,
            batWarnV = cleanBatWarn,
            batCritV = cleanBatCrit,
            o2MaxV = cleanO2Max,
            injMaxMs = cleanInjMax,
            visibleSensors = cleanSensors
        )
    }
}

data class UsbOtgDeviceInfo(
    val deviceName: String,
    val vendorId: Int,
    val productId: Int,
    val label: String,
    val hasPermission: Boolean
)

/** What the box says about itself over OTG (cmd "otg"/"status"). */
data class OtgBoxStatus(
    val provisioned: Boolean,
    val mode: String,
    val apSsid: String,
    val apHidden: Boolean,
    val staSsid: String,
    val version: String,
    val proto: Int
)

/** One Wi-Fi network found by the box (OTG cmd "scan"). */
data class OtgNetwork(
    val ssid: String,
    val rssi: Int,
    val channel: Int,
    val auth: Boolean
)

/** A real firmware image downloaded from the OTA manifest, ready to be written over OTG. */
data class OtgFlashImage(
    val version: String,
    val sizeBytes: Int
)

sealed class HotspotStatus {
    data object Off : HotspotStatus()
    data object Starting : HotspotStatus()
    data class Active(val ssid: String, val passphrase: String) : HotspotStatus()
    data class Error(val message: String) : HotspotStatus()
}

data class ConnectivitySummary(
    val hasInternet: Boolean = false,
    val hasCellularInternet: Boolean = false,
    val wifiPermissionGranted: Boolean = false,
    val usbHostSupported: Boolean = true,
    val usbDevices: List<UsbOtgDeviceInfo> = emptyList(),
    val hotspotStatus: HotspotStatus = HotspotStatus.Off
)


