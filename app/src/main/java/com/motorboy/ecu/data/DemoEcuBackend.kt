package com.motorboy.ecu.data

import com.motorboy.ecu.domain.ChecksumEngine
import com.motorboy.ecu.hardware.EcuApiClient
import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import com.motorboy.ecu.model.DemoConfig
import com.motorboy.ecu.model.DemoHeartbeatMode
import com.motorboy.ecu.model.DtcCode
import com.motorboy.ecu.model.EcuFilesInfo
import com.motorboy.ecu.model.EcuJobInfo
import com.motorboy.ecu.model.EcuLinkInfo
import com.motorboy.ecu.model.EcuStatus
import com.motorboy.ecu.model.HeartbeatBeat
import com.motorboy.ecu.model.LiveMapChannel
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.SavedFileKind
import kotlinx.coroutines.delay
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.max
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.random.Random

/**
 * Full-fidelity Kotlin simulator matching demo-mock.js + ChecksumEngine + Health/DTC.
 * Runs locally without hardware so technicians & evaluators can test every flow immediately.
 */
class DemoEcuBackend(private val apiClient: EcuApiClient) : EcuBackend {

    private data class JobStage(val stage: String, val msg: String, val durationMs: Long)

    private val lock = Any()
    private val t0 = System.currentTimeMillis()
    private var config = DemoConfig()
    private var connected = false
    private var liveOn = true
    private var seq = 0L
    private var lastBeatAt = 0L
    private var lastRtt = 22
    private var okCount = 0
    private var errCount = 0
    private val beats = ArrayDeque<Pair<Long, HeartbeatBeat>>()

    private var uploadBytes: ByteArray? = null
    private var dumpBytes: ByteArray? = null
    private var backupBytes: ByteArray? = null
    private var lastChecksumReport: ChecksumReport? = null

    private var dtcCodes = mutableListOf(
        DtcCode(code = 12, active = false),
        DtcCode(code = 21, active = true)
    )

    private var mapChannels = mutableListOf(
        LiveMapChannel("rpm", "RPM", 0x11, 2, 2, 0.25f, 0.0f),
        LiveMapChannel("tps", "TPS (%)", 0x11, 4, 1, 0.4902f, -11.76f),
        LiveMapChannel("bat", "Battery (V)", 0x11, 9, 1, 0.1f, 0.0f),
        LiveMapChannel("ect", "ECT (°C)", 0x11, 6, 1, 1.0f, -40.0f),
        LiveMapChannel("o2", "O2 Sensor (V)", 0x17, 2, 1, 0.0196f, 0.0f),
        LiveMapChannel("ign", "Ignition (°)", 0x17, 4, 1, 0.5f, -16.0f),
        LiveMapChannel("inj", "Injector (ms)", 0x17, 6, 2, 0.004f, 0.0f)
    )

    private var currentJob = EcuJobInfo()
    private var jobPlan: List<JobStage> = emptyList()
    private var jobStageIdx = 0
    private var jobStageStart = 0L

    private fun nowRel(): Long = System.currentTimeMillis() - t0

    private fun tickSimulation() = synchronized(lock) {
        val now = nowRel()
        // 1. Simulate K-Line heartbeat every ~118ms when connected & not silent
        if (connected && liveOn && config.heartbeatMode != DemoHeartbeatMode.SILENT) {
            if (lastBeatAt == 0L || now - lastBeatAt >= 118L) {
                val steps = if (lastBeatAt == 0L) 1 else ((now - lastBeatAt) / 118L).toInt().coerceIn(1, 5)
                repeat(steps) { idx ->
                    val ts = if (lastBeatAt == 0L) now else lastBeatAt + (idx + 1) * 118L
                    val rtt = when (config.heartbeatMode) {
                        DemoHeartbeatMode.FAST -> 18 + Random.nextInt(15)
                        DemoHeartbeatMode.SLOW -> 170 + Random.nextInt(60)
                        DemoHeartbeatMode.SILENT -> 0
                    }
                    seq++
                    okCount++
                    lastRtt = rtt
                    lastBeatAt = ts
                    beats.addLast(seq to HeartbeatBeat(ts, rtt))
                    while (beats.size > 32) beats.removeFirst()
                }
            }
        } else if (connected && config.heartbeatMode == DemoHeartbeatMode.SILENT) {
            errCount++
        }

        // 2. Advance active flash / dump job
        if (currentJob.state == "running" && jobStageIdx < jobPlan.size) {
            val stage = jobPlan[jobStageIdx]
            val elapsed = System.currentTimeMillis() - jobStageStart
            val f = (elapsed.toFloat() / stage.durationMs.toFloat()).coerceIn(0f, 1f)
            val total = 262_144L
            val pct = (f * 100f).roundToInt()
            currentJob = currentJob.copy(
                stage = stage.stage,
                msg = stage.msg,
                pct = pct,
                done = (f * total).toLong(),
                total = total
            )
            if (f >= 1f) {
                jobStageIdx++
                if (jobStageIdx >= jobPlan.size) {
                    val finishedKind = currentJob.kind
                    if (finishedKind == "dump") {
                        val stock = ChecksumEngine.createSampleImage(256, corrupted = false)
                        dumpBytes = stock
                        if (backupBytes == null) backupBytes = stock
                        currentJob = currentJob.copy(state = "done", pct = 100, msg = "ดูดไฟล์สำเร็จ")
                    } else {
                        if (backupBytes == null) {
                            backupBytes = ChecksumEngine.createSampleImage(256, corrupted = false)
                        }
                        connected = false
                        liveOn = false
                        val doneMsg = if (finishedKind == "recovery") "กู้ชีพกล่องสำเร็จ" else "แฟลชสำเร็จ"
                        currentJob = currentJob.copy(state = "done", pct = 100, msg = doneMsg)
                    }
                } else {
                    jobStageStart = System.currentTimeMillis()
                }
            }
        }
    }

    override fun updateDemoConfig(config: DemoConfig) = synchronized(lock) {
        this.config = config
    }

    override fun resetDemo() = synchronized(lock) {
        connected = false
        liveOn = true
        lastBeatAt = 0L
        uploadBytes = null
        dumpBytes = null
        backupBytes = null
        lastChecksumReport = null
        currentJob = EcuJobInfo()
    }

    override suspend fun getStatus(): EcuStatus = synchronized(lock) {
        tickSimulation()
        val now = nowRel()
        val age = if (lastBeatAt > 0L) now - lastBeatAt else 99_999L
        EcuStatus(
            version = "4.1.0-demo",
            isDemoFirmware = true,
            uptimeSec = now / 1000L,
            heapBytes = 31_000L,
            nowMs = now,
            link = EcuLinkInfo(
                ecu = connected,
                rttMs = lastRtt,
                ageMs = age,
                okCount = okCount,
                errCount = errCount,
                live = liveOn,
                id = if (connected) "4D4F544F52424F59" else ""
            ),
            job = currentJob,
            files = EcuFilesInfo(
                uploadBytes = uploadBytes?.size?.toLong() ?: 0L,
                dumpBytes = dumpBytes?.size?.toLong() ?: 0L,
                backupBytes = backupBytes?.size?.toLong() ?: 0L,
                freeBytes = 1_200_000L
            )
        )
    }

    override suspend fun getLive(sinceSeq: Long): LiveTelemetry = synchronized(lock) {
        tickSimulation()
        val now = nowRel()
        val age = if (lastBeatAt > 0L) now - lastBeatAt else 99_999L
        val tt = now / 1000.0
        val alive = connected && config.heartbeatMode != DemoHeartbeatMode.SILENT
        val newBeats = beats.filter { it.first > sinceSeq }.map { it.second }

        LiveTelemetry(
            nowMs = now,
            seq = seq,
            rttMs = lastRtt,
            ageMs = age,
            ecu = connected,
            rpm = if (connected) {
                if (alive) (1380.0 + sin(tt * 0.8) * 140.0 + sin(tt * 3.1) * 25.0).toFloat() else 0f
            } else null,
            tps = if (connected) (2.4 + max(0.0, sin(tt * 0.4)) * 3.0).toFloat() else null,
            bat = if (connected) config.carVoltage else null,
            ect = if (connected) (84.0 + sin(tt * 0.1) * 2.0).toFloat() else null,
            o2 = if (connected) (0.45 + sin(tt * 2.3) * 0.35).toFloat() else null,
            ign = if (connected) (12.0 + sin(tt) * 1.2).toFloat() else null,
            inj = if (connected) (2.1 + sin(tt * 0.8) * 0.15).toFloat() else null,
            beats = newBeats
        )
    }

    override suspend fun connectEcu() {
        delay(550)
        synchronized(lock) {
            connected = true
            liveOn = true
            lastBeatAt = nowRel()
        }
    }

    override suspend fun setLiveMode(on: Boolean) = synchronized(lock) {
        liveOn = on && connected
    }

    override suspend fun readDtc(): List<DtcCode> {
        delay(320)
        return synchronized(lock) {
            if (!connected) throw IllegalStateException("ยังไม่ได้เชื่อมต่อ ECU")
            dtcCodes.toList()
        }
    }

    override suspend fun clearDtc() {
        delay(300)
        synchronized(lock) {
            if (!connected) throw IllegalStateException("ยังไม่ได้เชื่อมต่อ ECU")
            dtcCodes.clear()
        }
    }

    override suspend fun uploadBin(fileName: String, bytes: ByteArray): Pair<Long, Int> {
        delay(350)
        if (!ChecksumEngine.isSizeSupported(bytes.size)) {
            throw IllegalArgumentException("ขนาด ${bytes.size / 1024} KB ไม่รองรับ (รองรับ 32–384 KB)")
        }
        synchronized(lock) {
            uploadBytes = bytes
            lastChecksumReport = null
        }
        return bytes.size.toLong() to (bytes.size / 1024)
    }

    override suspend fun checksum(fix: Boolean, algo: ChecksumAlgo): ChecksumReport {
        delay(380)
        val (data, backup) = synchronized(lock) {
            val d = uploadBytes ?: throw IllegalStateException("ยังไม่ได้เลือกไฟล์")
            d to backupBytes
        }
        val report = if (fix) {
            val (fixedData, rep) = ChecksumEngine.fix(data, algo, backup)
            synchronized(lock) { uploadBytes = fixedData }
            rep
        } else {
            ChecksumEngine.analyze(data)
        }
        synchronized(lock) { lastChecksumReport = report }
        return report
    }

    override suspend fun startDump() = synchronized(lock) {
        if (!connected) throw IllegalStateException("ยังไม่ได้เชื่อมต่อ ECU")
        if (currentJob.isRunning) throw IllegalStateException("กำลังทำงานอยู่")
        jobPlan = listOf(JobStage("dump", "กำลังดูดไฟล์ Flash", 6500L))
        jobStageIdx = 0
        jobStageStart = System.currentTimeMillis()
        currentJob = EcuJobInfo(kind = "dump", state = "running", stage = "dump", pct = 0, msg = "กำลังดูดไฟล์ Flash")
    }

    override suspend fun startFlash(recovery: Boolean) = synchronized(lock) {
        if (config.carVoltage <= 11.5f) throw IllegalStateException("แบตเตอรี่วิกฤต ห้ามแฟลช")
        if (!connected) throw IllegalStateException("ยังไม่ได้เชื่อมต่อ ECU")
        if (currentJob.isRunning) throw IllegalStateException("กำลังทำงานอยู่")
        val plan = mutableListOf<JobStage>()
        if (!recovery && backupBytes == null) {
            plan += JobStage("backup", "สำรองไฟล์เดิม /backup_orig.bin", 3200L)
        }
        plan += JobStage("erase", "กำลังลบแฟลช (รอสักครู่ ห้ามถอดไฟ)", 1600L)
        plan += JobStage(
            "write",
            if (recovery) "Recovery: เขียนบล็อก 64 ไบต์ (Safe-Speed)" else "กำลังแฟลชลงกล่อง",
            6500L
        )
        jobPlan = plan
        jobStageIdx = 0
        jobStageStart = System.currentTimeMillis()
        val kind = if (recovery) "recovery" else "flash"
        currentJob = EcuJobInfo(kind = kind, state = "running", stage = plan.first().stage, pct = 0, msg = plan.first().msg)
    }

    override suspend fun abortJob() = synchronized(lock) {
        if (currentJob.isRunning) {
            currentJob = currentJob.copy(state = "aborted", msg = "ยกเลิกแล้ว")
        }
    }

    override suspend fun saveFileToDownloads(kind: SavedFileKind): String {
        val data = synchronized(lock) {
            when (kind) {
                SavedFileKind.DUMP -> dumpBytes
                SavedFileKind.BACKUP -> backupBytes
                SavedFileKind.UPLOAD -> uploadBytes
            }
        } ?: throw IllegalStateException("ไม่พบไฟล์ ${kind.baseName}")
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val name = kind.baseName.removeSuffix(".bin") + "_$stamp.bin"
        return apiClient.saveBytesToDownloads(name) { it.write(data) }
    }

    override suspend fun getLiveMap(): List<LiveMapChannel> {
        delay(120)
        return mapChannels.toList()
    }

    override suspend fun saveLiveMap(channels: List<LiveMapChannel>) {
        delay(180)
        mapChannels = channels.toMutableList()
    }
}
