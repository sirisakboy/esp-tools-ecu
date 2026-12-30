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
