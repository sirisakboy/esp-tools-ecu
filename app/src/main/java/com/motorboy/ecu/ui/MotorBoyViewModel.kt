package com.motorboy.ecu.ui

import android.app.Application
import android.net.Uri
import android.provider.OpenableColumns
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.motorboy.ecu.data.DemoEcuBackend
import com.motorboy.ecu.data.EcuBackend
import com.motorboy.ecu.data.HardwareEcuBackend
import com.motorboy.ecu.domain.ChecksumEngine
import com.motorboy.ecu.domain.HealthEvaluator
import com.motorboy.ecu.hardware.ConnectivityHub
import com.motorboy.ecu.hardware.CredentialStore
import com.motorboy.ecu.hardware.EcuApiClient
import com.motorboy.ecu.hardware.EcuHttpException
import com.motorboy.ecu.hardware.EcuNetwork
import com.motorboy.ecu.hardware.HapticEngine
import com.motorboy.ecu.hardware.OtaManager
import com.motorboy.ecu.hardware.EspOtgFlasher
import com.motorboy.ecu.hardware.OtgSerialClient
import com.motorboy.ecu.hardware.UsbOtgManager
import com.motorboy.ecu.hardware.WifiConnector
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import com.motorboy.ecu.model.ConnectivitySummary
import com.motorboy.ecu.model.CueSeverity
import com.motorboy.ecu.model.CueStripState
import com.motorboy.ecu.model.DemoConfig
import com.motorboy.ecu.model.DemoHeartbeatMode
import com.motorboy.ecu.model.DtcCode
import com.motorboy.ecu.model.EcuJobInfo
import com.motorboy.ecu.model.EcuStatus
import com.motorboy.ecu.model.HealthCheckItem
import com.motorboy.ecu.model.HotspotStatus
import com.motorboy.ecu.model.Credentials
import com.motorboy.ecu.model.LinkVisualState
import com.motorboy.ecu.model.OtgBoxStatus
import com.motorboy.ecu.model.OtgFlashImage
import com.motorboy.ecu.model.OtgNetwork
import com.motorboy.ecu.model.UsbOtgDeviceInfo
import com.motorboy.ecu.model.LiveMapChannel
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.OtaInfo
import com.motorboy.ecu.model.SavedFileKind
import com.motorboy.ecu.model.TelemetryConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlin.math.roundToInt

enum class MainTab { GARAGE, DIAGNOSTICS, DEVICE }

data class MotorBoyUiState(
    val activeTab: MainTab = MainTab.GARAGE,
    val mode: AppMode = AppMode.DEMO,
    val demoConfig: DemoConfig = DemoConfig(),
    val telemetryConfig: TelemetryConfig = TelemetryConfig(),
    val hasCredentials: Boolean = false,
    val savedSsid: String = "",
    val wifiState: WifiConnector.State? = null,
    val wifiDetail: String = "",
    val otgBusy: Boolean = false,
    val otgMessage: String = "เสียบสาย OTG จากโทรศัพท์เข้ากล่อง ECU แล้วเลือกอุปกรณ์ USB ด้านล่างเพื่อเริ่มตั้งค่า",
    val otgBox: OtgBoxStatus? = null,
    val otgNetworks: List<OtgNetwork> = emptyList(),
    val otgFlashBusy: Boolean = false,
    val otgFlashPct: Int = 0,
    val otgFlashMessage: String = "โหลดเฟิร์มแวร์เวอร์ชันจริงจาก GitHub แล้วแฟลชลงกล่องผ่าน OTG (ใช้กับบอร์ดเปล่า/เสีย/ลืมตั้งค่าได้)",
    val otgFlashImage: OtgFlashImage? = null,
    val status: EcuStatus = EcuStatus(),
    val live: LiveTelemetry = LiveTelemetry(),
    val linkVisual: LinkVisualState = LinkVisualState.IDLE,
    val cueState: CueStripState = CueStripState(),
    val fileName: String = "",
    val fileSizeBytes: Long = 0L,
    val fileOk: Boolean = false,
    val sumOk: Boolean = false,
    val checksumAlgo: ChecksumAlgo = ChecksumAlgo.AUTO,
    val checksumReport: ChecksumReport? = null,
    val checksumNote: String = "",
    val fileNote: String = "ยังไม่ได้เลือกไฟล์ (รองรับ 32–384 KB)",
    val dtcCodes: List<DtcCode> = emptyList(),
    val dtcRead: Boolean = false,
    val dtcLastRead: String = "ยังไม่ได้อ่าน",
    val healthScanning: Boolean = false,
    val healthProgressPct: Int = 0,
    val healthSampleCount: Int = 0,
    val healthResults: List<HealthCheckItem> = emptyList(),
    val liveMapChannels: List<LiveMapChannel> = emptyList(),
    val otaInfo: OtaInfo = OtaInfo(),
    val otaRunning: Boolean = false,
    val otaPct: Int = 0,
    val otaMessage: String = "",
    val showJobCard: Boolean = false,
    val busyConnect: Boolean = false,
    val busyDump: Boolean = false,
    val busyChecksum: Boolean = false,
    val busyDtc: Boolean = false,
    val connectivity: ConnectivitySummary = ConnectivitySummary(),
    val toastMessage: String? = null
) {
    val carVoltage: Float?
        get() = if (status.link.ecu && live.ecu && live.ageMs <= 2500L) live.bat else null

    val isCarBatteryCritical: Boolean
        get() = carVoltage != null && carVoltage!! <= telemetryConfig.batCritV

    val isAnyJobRunning: Boolean
        get() = status.job.isRunning || otaRunning

    val nextBeaconStep: Int
        get() = when {
            isAnyJobRunning -> 0
            !status.link.ecu -> 1
            !fileOk -> 3
            !sumOk -> 4
            !isCarBatteryCritical -> 5
            else -> 0
        }
}

class MotorBoyViewModel(application: Application) : AndroidViewModel(application) {

    private val ctx get() = getApplication<Application>().applicationContext
    private val apiClient = EcuApiClient(ctx)
    private val demoBackend = DemoEcuBackend(apiClient)
    private val hardwareBackend = HardwareEcuBackend(apiClient)
    private val otaManager = OtaManager(ctx)
    private val connectivityHub = ConnectivityHub(ctx)
    private val usbOtgManager = UsbOtgManager(ctx)
    val haptics = HapticEngine(ctx)

    private var wifiConnector: WifiConnector? = null
    private var otgClient: OtgSerialClient? = null
    private var otgFlashBin: ByteArray? = null
    private var otgLastDeviceName: String? = null
    private var toastJob: Job? = null
    private var scanJob: Job? = null

    private var realPhonePct: Int? = null
    private var realPhoneCharging: Boolean = false
    private var liveSeq: Long = 0L
    private var linkFailStreak: Int = 0
    private var prevJob: EcuJobInfo? = null
    private var showJobUntilMs: Long = 0L
    private var lastMilestoneStage: String = ""
    private var lastMilestonePct: Int = 0

    private val _uiState = MutableStateFlow(initialState())
    val uiState: StateFlow<MotorBoyUiState> = _uiState.asStateFlow()

    private fun backend(): EcuBackend =
        if (_uiState.value.mode == AppMode.DEMO) demoBackend else hardwareBackend

    private fun initialState(): MotorBoyUiState {
        val creds = CredentialStore.load(ctx)
        val initialMode = CredentialStore.loadPreferredMode(ctx)
        val initialTelemetryConfig = CredentialStore.loadTelemetryConfig(ctx)
        if (creds != null) EcuNetwork.token = creds.token
        return MotorBoyUiState(
            mode = initialMode,
            telemetryConfig = initialTelemetryConfig,
            hasCredentials = creds != null,
            savedSsid = creds?.ssid.orEmpty(),
            otaInfo = otaManager.info()
        )
    }

    init {
        connectivityHub.start()
        usbOtgManager.start()
        viewModelScope.launch {
            combine(connectivityHub.state, usbOtgManager.devices) { hub, usb ->
                ConnectivitySummary(
                    hasInternet = hub.hasInternet,
                    hasCellularInternet = hub.hasCellularInternet,
                    wifiPermissionGranted = hub.wifiPermissionGranted,
                    usbHostSupported = usbOtgManager.isHostSupported,
                    usbDevices = usb,
                    hotspotStatus = hub.hotspotStatus
                )
            }.collect { summary ->
                _uiState.update { it.copy(connectivity = summary) }
            }
        }
        refreshClockCue()
        startPollingLoops()
        if (_uiState.value.mode == AppMode.HARDWARE && _uiState.value.hasCredentials) {
            connectHardwareWifi()
        }
    }

    private fun startPollingLoops() {
        // 500ms status polling
        viewModelScope.launch {
            while (isActive) {
                pollStatusOnce()
                delay(500)
            }
        }
        // 260ms live telemetry polling
        viewModelScope.launch {
            while (isActive) {
                pollLiveOnce()
                delay(260)
            }
        }
        // 30s clock cue check
        viewModelScope.launch {
            while (isActive) {
                refreshClockCue()
                delay(30_000)
            }
        }
    }

    private suspend fun pollStatusOnce() {
        val state = _uiState.value
        val modeAtStart = state.mode
        if (modeAtStart == AppMode.HARDWARE && state.wifiState != WifiConnector.State.CONNECTED) {
            return
        }
        try {
            val s = backend().getStatus()
            if (_uiState.value.mode != modeAtStart) return
            linkFailStreak = 0
            val linkVis = if (s.link.ecu && s.link.ageMs < 2500L) LinkVisualState.OK else LinkVisualState.SEEK
            val prev = prevJob
            val job = s.job
            if (prev != null && prev.isRunning && !job.isRunning) {
                onJobFinished(job)
            }
            prevJob = job
            if (job.isRunning) {
                checkMilestoneHaptics(job.pct, job.stage.ifBlank { job.kind })
            }
            val nowMs = System.currentTimeMillis()
            val showCard = job.isRunning || state.otaRunning || nowMs < showJobUntilMs

            _uiState.update { cur ->
                val updatedCue = buildCueState(cur.cueState, cur.demoConfig, cur.telemetryConfig, cur.live, s.link.ecu, linkVis)
                cur.copy(
                    status = s,
                    linkVisual = linkVis,
                    cueState = updatedCue,
                    showJobCard = showCard
                )
            }
        } catch (e: EcuHttpException) {
            if (_uiState.value.mode != modeAtStart) return
            if (e.statusCode == 403) {
                _uiState.update {
                    it.copy(
                        linkVisual = LinkVisualState.LOST,
                        cueState = buildCueState(it.cueState, it.demoConfig, it.telemetryConfig, it.live, false, LinkVisualState.LOST)
                    )
                }
                showToast("Token ไม่ถูกต้อง (403) กรุณาตั้งค่ากล่องใหม่")
            }
        } catch (_: Exception) {
            if (_uiState.value.mode != modeAtStart) return
            linkFailStreak++
            if (linkFailStreak >= 3) {
                _uiState.update {
                    it.copy(
                        linkVisual = LinkVisualState.LOST,
                        cueState = buildCueState(it.cueState, it.demoConfig, it.telemetryConfig, it.live, false, LinkVisualState.LOST)
                    )
                }
            }
        }
    }

    private suspend fun pollLiveOnce() {
        val state = _uiState.value
        val modeAtStart = state.mode
        if (modeAtStart == AppMode.HARDWARE && state.wifiState != WifiConnector.State.CONNECTED) {
            return
        }
        try {
            val l = backend().getLive(liveSeq)
            if (_uiState.value.mode != modeAtStart) return
            liveSeq = l.seq
            _uiState.update { cur ->
                val updatedCue = buildCueState(cur.cueState, cur.demoConfig, cur.telemetryConfig, l, cur.status.link.ecu, cur.linkVisual)
                cur.copy(live = l, cueState = updatedCue)
            }
        } catch (_: Exception) {
        }
    }

    private fun checkMilestoneHaptics(pct: Int, stage: String) {
        if (stage != lastMilestoneStage || pct < lastMilestonePct) {
            lastMilestonePct = 0
            lastMilestoneStage = stage
        }
        listOf(25, 50, 75, 100).forEach { threshold ->
            if (lastMilestonePct < threshold && pct >= threshold) {
                haptics.playMilestone(threshold)
            }
        }
        lastMilestonePct = pct
    }

    private fun onJobFinished(job: EcuJobInfo) {
        showJobUntilMs = System.currentTimeMillis() + 8000L
        if (job.state == "done") {
            haptics.play(HapticEngine.Pattern.TICK_100)
            showToast(job.msg.ifBlank { "เสร็จสิ้น" })
            viewModelScope.launch {
                if (job.kind == "dump") {
                    runCatching { backend().setLiveMode(true) }
                } else {
                    delay(2200)
                    runCatching { backend().connectEcu() }
                }
            }
        } else {
            haptics.play(HapticEngine.Pattern.FAIL)
            showToast(job.msg.ifBlank { if (job.state == "aborted") "ยกเลิกแล้ว" else "ล้มเหลว" })
            if (job.kind == "dump") {
                viewModelScope.launch { runCatching { backend().setLiveMode(true) } }
            }
        }
    }

    private fun buildCueState(
        base: CueStripState,
        demoCfg: DemoConfig,
        telemetryCfg: TelemetryConfig,
        live: LiveTelemetry,
        ecuConnected: Boolean,
        linkVis: LinkVisualState
    ): CueStripState {
        val carV = if (ecuConnected && live.ecu && live.ageMs <= 2500L) live.bat else null
        val (carSev, carLbl) = when {
            carV == null -> CueSeverity.IDLE to "ยังไม่มีข้อมูลแบตรถ"
            carV <= telemetryCfg.batCritV -> CueSeverity.CRIT to "แบตรถวิกฤต ห้ามแฟลช (${"%.1f".format(carV)} V)"
            carV > telemetryCfg.batWarnV -> CueSeverity.OK to "แบตรถพร้อม (${"%.1f".format(carV)} V)"
            else -> CueSeverity.WARN to "แบตรถเริ่มต่ำ (${"%.1f".format(carV)} V)"
        }

        val phonePct = if (_uiState.value.mode == AppMode.DEMO && demoCfg.phonePctOverride != null) {
            demoCfg.phonePctOverride
        } else {
            realPhonePct
        }
        val (phoneSev, phoneLbl) = when {
            phonePct == null -> CueSeverity.IDLE to "ยังไม่ทราบแบตมือถือ"
            phonePct > 35 -> CueSeverity.OK to "แบตมือถือพร้อม ($phonePct%)"
            phonePct > 15 -> CueSeverity.WARN to "แบตมือถือเริ่มต่ำ ($phonePct%)"
            else -> CueSeverity.CRIT to "แบตมือถือวิกฤต ($phonePct%)"
        }

        val (linkSev, linkLbl) = when (linkVis) {
            LinkVisualState.IDLE -> CueSeverity.IDLE to "ยังไม่เชื่อมต่อ"
            LinkVisualState.SEEK -> CueSeverity.SEEK to "กำลังจับสัญญาณ"
            LinkVisualState.OK -> CueSeverity.OK to "ท่อข้อมูลเสถียร"
            LinkVisualState.LOST -> CueSeverity.WARN to "สัญญาณหลุด"
        }

        val night = if (_uiState.value.mode == AppMode.DEMO && demoCfg.nightOverride != null) {
            demoCfg.nightOverride
        } else {
            val h = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)
            h >= 23 || h < 5
        }
        val (clockSev, clockLbl) = if (night) {
            CueSeverity.NIGHT to "ดึกแล้ว ระวังความล้า"
        } else {
            CueSeverity.IDLE to "เวลาปกติ"
        }

        return base.copy(
            clockSeverity = clockSev,
            clockLabel = clockLbl,
            carSeverity = carSev,
            carLabel = carLbl,
            phoneSeverity = phoneSev,
            phoneLabel = phoneLbl,
            linkSeverity = linkSev,
            linkLabel = linkLbl,
            carVoltage = carV,
            phonePct = phonePct,
            phoneCharging = realPhoneCharging,
            isNight = night
        )
    }

    private fun refreshClockCue() {
        _uiState.update { cur ->
            cur.copy(
                cueState = buildCueState(cur.cueState, cur.demoConfig, cur.telemetryConfig, cur.live, cur.status.link.ecu, cur.linkVisual)
            )
        }
    }

    fun updatePhoneBattery(pct: Int, charging: Boolean) {
        realPhonePct = pct
        realPhoneCharging = charging
        _uiState.update { cur ->
            cur.copy(
                cueState = buildCueState(cur.cueState, cur.demoConfig, cur.telemetryConfig, cur.live, cur.status.link.ecu, cur.linkVisual)
            )
        }
    }

    fun selectTab(tab: MainTab) {
        _uiState.update { it.copy(activeTab = tab) }
        if (tab == MainTab.DIAGNOSTICS && _uiState.value.liveMapChannels.isEmpty()) {
            loadLiveMap()
        }
    }

    fun switchMode(mode: AppMode) {
        if (_uiState.value.mode == mode) return
        CredentialStore.savePreferredMode(ctx, mode)
        liveSeq = 0L
        linkFailStreak = 0
        if (mode == AppMode.DEMO) {
            wifiConnector?.disconnect()
            _uiState.update {
                it.copy(
                    mode = AppMode.DEMO,
                    wifiState = null,
                    linkVisual = LinkVisualState.IDLE,
                    status = EcuStatus(),
                    live = LiveTelemetry(),
                    fileOk = false,
                    sumOk = false,
                    checksumReport = null,
                    checksumNote = "",
                    fileNote = "ยังไม่ได้เลือกไฟล์ (รองรับ 32–384 KB)"
                )
            }
            showToast("สลับเป็นโหมดจำลอง (Demo Simulator)")
        } else {
            _uiState.update {
                it.copy(
                    mode = AppMode.HARDWARE,
                    linkVisual = LinkVisualState.IDLE,
                    status = EcuStatus(),
                    live = LiveTelemetry(),
                    fileOk = false,
                    sumOk = false,
                    checksumReport = null,
                    checksumNote = "",
                    fileNote = "ยังไม่ได้เลือกไฟล์ (รองรับ 32–384 KB)"
                )
            }
            if (_uiState.value.hasCredentials) {
                connectHardwareWifi()
            } else {
                showToast("กรอกรหัสตั้งค่ากล่องครั้งแรกในแท็บ กล่อง & OTA")
            }
        }
    }

    fun updateDemoConfig(transform: (DemoConfig) -> DemoConfig) {
        val next = transform(_uiState.value.demoConfig)
        demoBackend.updateDemoConfig(next)
        _uiState.update { cur ->
            cur.copy(
                demoConfig = next,
                cueState = buildCueState(cur.cueState, next, cur.telemetryConfig, cur.live, cur.status.link.ecu, cur.linkVisual)
            )
        }
    }

    fun updateTelemetryConfig(config: TelemetryConfig) {
        val clean = config.normalized()
        CredentialStore.saveTelemetryConfig(ctx, clean)
        _uiState.update { cur ->
            cur.copy(
                telemetryConfig = clean,
                cueState = buildCueState(cur.cueState, cur.demoConfig, clean, cur.live, cur.status.link.ecu, cur.linkVisual)
            )
        }
    }

    fun resetTelemetryConfig() {
        val defaults = TelemetryConfig()
        CredentialStore.saveTelemetryConfig(ctx, defaults)
        _uiState.update { cur ->
            cur.copy(
                telemetryConfig = defaults,
                cueState = buildCueState(cur.cueState, cur.demoConfig, defaults, cur.live, cur.status.link.ecu, cur.linkVisual)
            )
        }
        showToast("รีเซ็ตค่าเกจและเกณฑ์เตือนเป็นค่าเริ่มต้นแล้ว")
    }

    // ------------------------------------------------------------------ Actions
    fun connectEcu() {
        if (_uiState.value.busyConnect || _uiState.value.isAnyJobRunning) return
        viewModelScope.launch {
            _uiState.update { it.copy(busyConnect = true, linkVisual = LinkVisualState.SEEK) }
            try {
                if (_uiState.value.mode == AppMode.HARDWARE && _uiState.value.wifiState != WifiConnector.State.CONNECTED) {
                    if (!_uiState.value.hasCredentials) {
                        showToast("ยังไม่ได้จับคู่กล่อง กรุณาตั้งค่าในแท็บ กล่อง & OTA")
                    } else {
                        connectHardwareWifi()
                    }
                    return@launch
                }
                backend().connectEcu()
                haptics.play(HapticEngine.Pattern.OK)
                showToast("เชื่อมต่อ ECU แล้ว")
                pollStatusOnce()
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "เชื่อมต่อ ECU ไม่สำเร็จ")
            } finally {
                _uiState.update { it.copy(busyConnect = false) }
            }
        }
    }

    fun startDump() {
        if (_uiState.value.busyDump || _uiState.value.isAnyJobRunning) return
        viewModelScope.launch {
            _uiState.update { it.copy(busyDump = true) }
            try {
                backend().startDump()
                showJobUntilMs = System.currentTimeMillis() + 8000L
                lastMilestonePct = 0
                lastMilestoneStage = ""
                showToast("เริ่มดูดไฟล์ Flash")
                pollStatusOnce()
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "เริ่มดูดไฟล์ไม่สำเร็จ")
            } finally {
                _uiState.update { it.copy(busyDump = false) }
            }
        }
    }

    fun uploadBinFromUri(uri: Uri) {
        viewModelScope.launch {
            try {
                val (name, bytes) = withContext(Dispatchers.IO) {
                    var resolvedName = "firmware.bin"
                    ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                        if (c.moveToFirst()) {
                            val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                            if (idx >= 0) resolvedName = c.getString(idx) ?: resolvedName
                        }
                    }
                    val data = ctx.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?: throw IllegalStateException("อ่านไฟล์ไม่ได้")
                    resolvedName to data
                }
                uploadBinBytes(name, bytes)
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "อัปโหลดไฟล์ไม่สำเร็จ")
            }
        }
    }

    fun loadDemoSampleBin(corrupted: Boolean) {
        val bytes = ChecksumEngine.createSampleImage(256, corrupted = corrupted)
        val name = if (corrupted) "Honda_256KB_bad_checksum.bin" else "Honda_256KB_stock.bin"
        viewModelScope.launch { uploadBinBytes(name, bytes) }
    }

    private suspend fun uploadBinBytes(name: String, bytes: ByteArray) {
        val kb = bytes.size / 1024
        if (!ChecksumEngine.isSizeSupported(bytes.size)) {
            haptics.play(HapticEngine.Pattern.WARN)
            showToast("ขนาด $kb KB ไม่รองรับ (รองรับ 32–384 KB)")
            return
        }
        _uiState.update { it.copy(fileNote = "กำลังอัปโหลด $name …") }
        try {
            val (size, sizeKb) = backend().uploadBin(name, bytes)
            haptics.play(HapticEngine.Pattern.OK)
            _uiState.update {
                it.copy(
                    fileName = name,
                    fileSizeBytes = size,
                    fileOk = true,
                    sumOk = false,
                    checksumReport = null,
                    checksumNote = "",
                    fileNote = "$name · $sizeKb KB (Auto-Detect)"
                )
            }
            showToast("รับไฟล์ $sizeKb KB แล้ว ตรวจ Checksum ต่อได้เลย")
            pollStatusOnce()
        } catch (e: Exception) {
            haptics.play(HapticEngine.Pattern.WARN)
            _uiState.update {
                it.copy(fileOk = false, sumOk = false, fileNote = "อัปโหลดไม่สำเร็จ")
            }
            showToast(e.message ?: "อัปโหลดไม่สำเร็จ")
        }
    }

    fun setChecksumAlgo(algo: ChecksumAlgo) {
        _uiState.update { it.copy(checksumAlgo = algo) }
        if (_uiState.value.fileOk) {
            runChecksum(fix = false)
        }
    }

    fun runChecksum(fix: Boolean) {
        if (_uiState.value.busyChecksum || !_uiState.value.fileOk || _uiState.value.isAnyJobRunning) return
        viewModelScope.launch {
            _uiState.update { it.copy(busyChecksum = true) }
            try {
                val r = backend().checksum(fix = fix, algo = _uiState.value.checksumAlgo)
                val algoTag = if (r.algo == "none") "" else " (${r.algo})"
                val note = when {
                    !r.sizeOk -> "ขนาดไฟล์ไม่รองรับ"
                    r.valid && r.fixed -> "ซ่อม Checksum$algoTag แล้ว ผ่านการตรวจ"
                    r.valid -> "Checksum$algoTag ผ่านอยู่แล้ว"
                    else -> "Checksum ยังไม่ผ่าน"
                }
                haptics.play(if (r.valid) HapticEngine.Pattern.OK else HapticEngine.Pattern.WARN)
                _uiState.update {
                    it.copy(sumOk = r.valid, checksumReport = r, checksumNote = note)
                }
                showToast(note)
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "ตรวจ Checksum ล้มเหลว")
            } finally {
                _uiState.update { it.copy(busyChecksum = false) }
            }
        }
    }

    fun startFlash(recovery: Boolean) {
        viewModelScope.launch {
            try {
                backend().startFlash(recovery)
                showJobUntilMs = System.currentTimeMillis() + 8000L
                lastMilestonePct = 0
                lastMilestoneStage = ""
                showToast(
                    if (recovery) "เริ่มกู้ชีพกล่อง (Safe-Speed)" else "เริ่มแฟลช ห้ามถอดไฟ"
                )
                pollStatusOnce()
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.FAIL)
                showToast(e.message ?: "เริ่มแฟลชไม่สำเร็จ")
            }
        }
    }

    fun abortJob() {
        viewModelScope.launch {
            try {
                backend().abortJob()
                showToast("ส่งคำสั่งยกเลิกแล้ว")
                pollStatusOnce()
            } catch (e: Exception) {
                showToast(e.message ?: "ยกเลิกไม่สำเร็จ")
            }
        }
    }

    fun saveFile(kind: SavedFileKind) {
        viewModelScope.launch {
            try {
                val where = backend().saveFileToDownloads(kind)
                haptics.play(HapticEngine.Pattern.OK)
                showToast("บันทึกแล้ว: $where")
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast("บันทึกไฟล์ไม่สำเร็จ: ${e.message}")
            }
        }
    }

    // ------------------------------------------------------------------ DTC
    fun readDtc() {
        if (_uiState.value.busyDtc) return
        viewModelScope.launch {
            _uiState.update { it.copy(busyDtc = true) }
            try {
                val codes = backend().readDtc()
                val stamp = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
                _uiState.update {
                    it.copy(dtcCodes = codes, dtcRead = true, dtcLastRead = "อ่านเมื่อ $stamp")
                }
                showToast(if (codes.isEmpty()) "ไม่พบรหัสข้อผิดพลาด" else "พบ ${codes.size} รหัส")
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "อ่าน DTC ไม่สำเร็จ")
            } finally {
                _uiState.update { it.copy(busyDtc = false) }
            }
        }
    }

    fun clearDtc() {
        if (_uiState.value.busyDtc) return
        viewModelScope.launch {
            _uiState.update { it.copy(busyDtc = true) }
            try {
                backend().clearDtc()
                haptics.play(HapticEngine.Pattern.OK)
                _uiState.update { it.copy(dtcCodes = emptyList()) }
                showToast("ลบ DTC แล้ว")
            } catch (e: Exception) {
                haptics.play(HapticEngine.Pattern.WARN)
                showToast(e.message ?: "ลบ DTC ไม่สำเร็จ")
            } finally {
                _uiState.update { it.copy(busyDtc = false) }
            }
        }
    }

    // ------------------------------------------------------------------ Health Scan (10s)
    fun startHealthScan() {
        if (_uiState.value.healthScanning) return
        val s = _uiState.value.status
        if (!s.link.ecu) {
            showToast("ต้องเชื่อมต่อ ECU ก่อนเริ่มสแกน")
            return
        }
        val ok0 = s.link.okCount
        val err0 = s.link.errCount
        val samples = mutableListOf<LiveTelemetry>()

        _uiState.update {
            it.copy(healthScanning = true, healthProgressPct = 0, healthSampleCount = 0)
        }
        showToast("เริ่มเก็บข้อมูลเซ็นเซอร์ 10 วินาที")

        scanJob?.cancel()
        scanJob = viewModelScope.launch {
            val t0 = System.currentTimeMillis()
            while (isActive) {
                val elapsed = System.currentTimeMillis() - t0
                val pct = (elapsed / 100L).toInt().coerceIn(0, 100)
                val live = _uiState.value.live
                if (_uiState.value.status.link.ecu && live.ecu) {
                    samples += live
                }
                _uiState.update {
                    it.copy(healthProgressPct = pct, healthSampleCount = samples.size)
                }
                if (elapsed >= 10_000L) break
                delay(300)
            }
            val endStatus = runCatching { backend().getStatus() }.getOrElse { _uiState.value.status }
            val results = HealthEvaluator.evaluate(
                samples = samples,
                okDelta = (endStatus.link.okCount - ok0).coerceAtLeast(0),
                errDelta = (endStatus.link.errCount - err0).coerceAtLeast(0)
            )
            val faultCount = results.count { it.status == com.motorboy.ecu.model.HealthStatus.FAULT }
            haptics.play(if (faultCount > 0) HapticEngine.Pattern.WARN else HapticEngine.Pattern.OK)
            _uiState.update {
                it.copy(
                    healthScanning = false,
                    healthProgressPct = 100,
                    healthResults = results
                )
            }
            showToast("สแกนเสร็จ (${samples.size} ตัวอย่าง)")
        }
    }

    // ------------------------------------------------------------------ Live Map
    fun loadLiveMap() {
        viewModelScope.launch {
            runCatching { backend().getLiveMap() }
                .onSuccess { list -> _uiState.update { it.copy(liveMapChannels = list) } }
        }
    }

    fun updateLiveMapChannel(channel: LiveMapChannel) {
        val next = _uiState.value.liveMapChannels.map { if (it.key == channel.key) channel else it }
        _uiState.update { it.copy(liveMapChannels = next) }
        viewModelScope.launch {
            runCatching { backend().saveLiveMap(next) }
                .onSuccess { showToast("บันทึก Map ช่อง ${channel.label} แล้ว") }
                .onFailure { showToast("บันทึก Map ไม่สำเร็จ: ${it.message}") }
        }
    }

    // ------------------------------------------------------------------ Hardware Wi-Fi & Setup
    fun connectHardwareWifi() {
        val creds = CredentialStore.load(ctx) ?: return
        EcuNetwork.token = creds.token
        wifiConnector?.disconnect()
        val conn = WifiConnector(ctx, creds.ssid, creds.pass, hidden = true)
        wifiConnector = conn
        conn.connect { st, detail ->
            _uiState.update { it.copy(wifiState = st, wifiDetail = detail) }
            when (st) {
                WifiConnector.State.CONNECTED -> {
                    showToast("เชื่อม Wi-Fi กล่อง $detail แล้ว")
                    viewModelScope.launch { pollStatusOnce() }
                }
                WifiConnector.State.LOST -> showToast("Wi-Fi กล่องหลุด ($detail)")
                WifiConnector.State.FAILED -> showToast("เชื่อม Wi-Fi ไม่สำเร็จ ($detail)")
                WifiConnector.State.CONNECTING -> Unit
            }
        }
    }

    // ---------------- OTG first-time setup (protocol: PROVISIONING_OTG.md, proto 1) ----------------

    fun otgProbe(info: UsbOtgDeviceInfo) {
        if (_uiState.value.otgBusy) return
        otgLastDeviceName = info.deviceName
        val dev = usbOtgManager.deviceByName(info.deviceName)
        if (dev == null) {
            usbOtgManager.refresh()
            showToast("ไม่พบอุปกรณ์ USB ที่เลือกไว้ ลองรีเฟรชอีกครั้ง")
            return
        }
        if (!usbOtgManager.hasPermissionFor(dev)) {
            usbOtgManager.requestPermissionFor(dev)
            showToast("รอสิทธิ์ USB… อนุญาตแล้วกด 'ตรวจกล่อง' อีกครั้ง")
            return
        }
        _uiState.update {
            it.copy(
                otgBusy = true,
                otgBox = null,
                otgNetworks = emptyList(),
                otgMessage = "กำลังเชื่อมกล่องผ่าน OTG… (บอร์ดส่วนใหญ่จะรีเซ็ตตัวเองเมื่อเปิดพอร์ต)"
            )
        }
        viewModelScope.launch {
            try {
                otgCloseQuiet()
                val client = OtgSerialClient(ctx, dev)
                otgClient = client
                val st = client.handshake()
                _uiState.update {
                    it.copy(
                        otgBusy = false,
                        otgBox = st,
                        otgMessage = if (st.provisioned)
                            "กล่องตั้งค่าแล้ว · เวอร์ชัน ${st.version} · โหมด ${st.mode} · AP ${st.apSsid} — แก้ค่าได้ด้านล่าง (ใช้ token ปัจจุบัน)"
                        else
                            "กล่องยังไม่ถูกตั้งค่า · เวอร์ชัน ${st.version} — เลือก Wi-Fi แล้วตั้งค่าได้เลย"
                    )
                }
            } catch (e: Exception) {
                otgCloseQuiet()
                _uiState.update { it.copy(otgBusy = false, otgMessage = "เชื่อมกล่องผ่าน OTG ไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    fun otgScan() {
        val client = otgClient ?: run { showToast("ตรวจกล่องผ่าน OTG ก่อน"); return }
        if (_uiState.value.otgBusy) return
        _uiState.update { it.copy(otgBusy = true, otgMessage = "กล่องกำลังสแกน Wi-Fi…") }
        viewModelScope.launch {
            try {
                val nets = client.scan()
                _uiState.update {
                    it.copy(
                        otgBusy = false,
                        otgNetworks = nets,
                        otgMessage = "พบ ${nets.size} เครือข่าย — แตะเลือกแล้วกรอกรหัสผ่าน"
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(otgBusy = false, otgMessage = "สแกนไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    fun otgProvision(mode: String, staSsid: String, staPass: String, tokenOverride: String = "") {
        val client = otgClient ?: run { showToast("ตรวจกล่องผ่าน OTG ก่อน"); return }
        if (_uiState.value.otgBusy) return
        if (mode == "sta" && staSsid.isBlank()) {
            showToast("โหมด sta ต้องระบุชื่อ Wi-Fi ที่กล่องจะเชื่อม")
            return
        }
        val provisioned = _uiState.value.otgBox?.provisioned == true
        _uiState.update { it.copy(otgBusy = true, otgMessage = "กำลังตั้งค่ากล่อง… (กล่องจะรีบูตเองหลังบันทึก)") }
        viewModelScope.launch {
            try {
                val tok = tokenOverride.trim().ifBlank { EcuNetwork.token }
                val resp = client.provision(mode, staSsid.trim(), staPass, if (provisioned) tok else null)
                val ap = resp.optJSONObject("ap") ?: JSONObject()
                val creds = Credentials(
                    ssid = ap.optString("ssid"),
                    pass = ap.optString("pass"),
                    token = resp.optString("token")
                )
                if (creds.ssid.isBlank() || creds.pass.isBlank() || creds.token.isBlank())
                    throw IOException("คำตอบจากกล่องไม่ครบ (ssid/pass/token)")
                CredentialStore.save(ctx, creds)
                CredentialStore.savePreferredMode(ctx, AppMode.HARDWARE)
                EcuNetwork.token = creds.token
                otgCloseQuiet()
                _uiState.update {
                    it.copy(
                        otgBusy = false,
                        otgBox = null,
                        hasCredentials = true,
                        savedSsid = creds.ssid,
                        mode = AppMode.HARDWARE,
                        otgMessage = "ตั้งค่ากล่องสำเร็จ — กล่องรีบูตแล้ว กำลังเชื่อม Wi-Fi ของกล่อง…"
                    )
                }
                showToast("ตั้งค่ากล่องสำเร็จ")
                delay(1500)
                connectHardwareWifi()
            } catch (e: Exception) {
                _uiState.update { it.copy(otgBusy = false, otgMessage = "ตั้งค่าไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    fun otgFactoryReset(token: String) {
        val client = otgClient ?: run { showToast("ตรวจกล่องผ่าน OTG ก่อน"); return }
        if (_uiState.value.otgBusy) return
        _uiState.update { it.copy(otgBusy = true, otgMessage = "กำลังรีเซ็ตกล่องกลับค่าจากโรงงาน…") }
        viewModelScope.launch {
            try {
                client.factoryReset(token.trim().ifBlank { EcuNetwork.token })
                otgCloseQuiet()
                CredentialStore.clear(ctx)
                EcuNetwork.token = ""
                _uiState.update {
                    it.copy(
                        otgBusy = false,
                        otgBox = null,
                        otgNetworks = emptyList(),
                        hasCredentials = false,
                        savedSsid = "",
                        wifiState = null,
                        otgMessage = "รีเซ็ตกล่องแล้ว กล่องกลับสู่ค่าจากโรงงาน — เสียบ OTG ค้างไว้แล้วตรวจกล่องอีกครั้งเพื่อตั้งค่าใหม่"
                    )
                }
                showToast("รีเซ็ตกล่องสำเร็จ")
            } catch (e: Exception) {
                _uiState.update { it.copy(otgBusy = false, otgMessage = "รีเซ็ตไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    fun otgExit() {
        val client = otgClient ?: return
        viewModelScope.launch {
            runCatching { client.exit() }
            otgCloseQuiet()
            _uiState.update { it.copy(otgBox = null, otgMessage = "ปล่อยกล่องบูตตามปกติแล้ว (ปิดหน้าต่าง OTG)") }
        }
    }

    // ---------------- OTG direct flash (ESP8266 ROM bootloader, esptool-compatible) ----------------

    /** Download the real firmware image from the OTA manifest (sha256 verified) into memory. */
    fun otgDownloadRealFirmware() {
        if (_uiState.value.otgFlashBusy) return
        _uiState.update { it.copy(otgFlashBusy = true, otgFlashPct = 0, otgFlashMessage = "กำลังโหลด manifest เวอร์ชันจริง…") }
        viewModelScope.launch {
            try {
                val image = withContext(Dispatchers.IO) {
                    val manifestUrl = CredentialStore.loadOtaUrl(ctx)
                    val root = JSONObject(URL(manifestUrl).readText())
                    val ver = root.optString("version", "?")
                    val fw = root.getJSONObject("firmware")
                    val bytes = downloadBytes(fw.getString("url")) { p ->
                        _uiState.update { it.copy(otgFlashPct = p, otgFlashMessage = "กำลังโหลด $ver … $p%") }
                    }
                    val sha = fw.optString("sha256", "")
                    if (sha.isBlank()) throw IOException("manifest ไม่ระบุ sha256 — ปฏิเสธภาพนี้")
                    val hex = MessageDigest.getInstance("SHA-256").digest(bytes)
                        .joinToString("") { "%02x".format(it) }
                    if (!hex.equals(sha.trim(), ignoreCase = true)) throw IOException("sha256 ไม่ตรง — ไฟล์เสียหายระหว่างโหลด")
                    ver to bytes
                }
                otgFlashBin = image.second
                _uiState.update {
                    it.copy(
                        otgFlashBusy = false,
                        otgFlashPct = 100,
                        otgFlashImage = OtgFlashImage(version = image.first, sizeBytes = image.second.size),
                        otgFlashMessage = "พร้อมแฟลช: ${image.first} · ${image.second.size / 1024} KB (sha256 ผ่าน) — เสียบ OTG แล้วกด 'แฟลชลงกล่องผ่าน OTG'"
                    )
                }
            } catch (e: Exception) {
                otgFlashBin = null
                _uiState.update { it.copy(otgFlashBusy = false, otgFlashMessage = "โหลดเวอร์ชันจริงไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    /** Write the downloaded real firmware straight to the ESP8266 flash via USB OTG. */
    fun otgFlashNow() {
        val bin = otgFlashBin ?: run { showToast("โหลดเฟิร์มแวร์เวอร์ชันจริงก่อน (ปุ่มด้านบน)"); return }
        if (_uiState.value.otgFlashBusy) return
        var dev = usbOtgManager.deviceByName(otgLastDeviceName ?: "")
        if (dev == null) {
            usbOtgManager.refresh()
            dev = usbOtgManager.deviceByName(otgLastDeviceName ?: "")
        }
        if (dev == null) {
            showToast("เสียบสาย OTG แล้วกด 'ตรวจกล่องผ่าน OTG' ก่อน เพื่อเลือกอุปกรณ์ USB")
            return
        }
        if (!usbOtgManager.hasPermissionFor(dev)) {
            usbOtgManager.requestPermissionFor(dev)
            showToast("รอสิทธิ์ USB… อนุญาตแล้วกดแฟลชอีกครั้ง")
            return
        }
        _uiState.update {
            it.copy(
                otgFlashBusy = true,
                otgFlashPct = 0,
                otgBox = null,
                otgMessage = "กล่องถูกรีเซ็ตเข้าโหมด bootloader แล้ว (หน้าต่าง OTG ไม่จำเป็น)",
                otgFlashMessage = "กำลังรีเซ็ตกล่องเข้าโหมด bootloader…"
            )
        }
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    EspOtgFlasher(ctx, dev).use { f ->
                        f.enterBootloader()
                        f.flash(0x0, bin) { p ->
                            _uiState.update { it.copy(otgFlashPct = p, otgFlashMessage = "กำลังเขียนแฟลช $p%…") }
                        }
                    }
                }
                _uiState.update {
                    it.copy(
                        otgFlashBusy = false,
                        otgFlashPct = 100,
                        otgFlashMessage = "แฟลชสำเร็จ — กล่องรีบูตเข้าเฟิร์มแวร์ใหม่แล้ว เสียบ OTG ค้างไว้และกด 'ตรวจกล่องผ่าน OTG' เพื่อดูเวอร์ชันใหม่"
                    )
                }
                showToast("แฟลช ESP ผ่าน OTG สำเร็จ")
            } catch (e: Exception) {
                _uiState.update { it.copy(otgFlashBusy = false, otgFlashMessage = "แฟลชไม่สำเร็จ: ${e.message}") }
            }
        }
    }

    private suspend fun downloadBytes(url: String, onPct: (Int) -> Unit): ByteArray = withContext(Dispatchers.IO) {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 10_000
        c.readTimeout = 30_000
        c.instanceFollowRedirects = true
        try {
            if (c.responseCode != 200) throw IOException("ดาวน์โหลด HTTP ${c.responseCode}")
            val total = c.contentLengthLong
            val out = ByteArrayOutputStream()
            val buf = ByteArray(16 * 1024)
            var got = 0L
            c.inputStream.use { input ->
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    got += n
                    if (total > 0) onPct((got * 100 / total).toInt())
                }
            }
            out.toByteArray()
        } finally {
            c.disconnect()
        }
    }

    private fun otgCloseQuiet() {
        otgClient?.let { runCatching { it.close() } }
        otgClient = null
    }

    fun clearCredentials() {
        wifiConnector?.disconnect()
        CredentialStore.clear(ctx)
        EcuNetwork.token = ""
        _uiState.update {
            it.copy(
                hasCredentials = false,
                savedSsid = "",
                wifiState = null,
                otgMessage = "ลบการจับคู่เดิมแล้ว ตั้งค่ากล่องใหม่ผ่าน OTG ได้เลย"
            )
        }
        showToast("ล้างข้อมูลจับคู่กล่องแล้ว")
    }

    // ------------------------------------------------------------------ Dual-OTA
    fun saveOtaManifestUrl(url: String) {
        val trimmed = url.trim()
        if (trimmed.isNotEmpty() && !trimmed.startsWith("https://", ignoreCase = true)) {
            showToast("URL อัปเดตต้องขึ้นต้นด้วย https:// เท่านั้น")
            return
        }
        CredentialStore.saveOtaUrl(ctx, trimmed)
        _uiState.update { it.copy(otaInfo = otaManager.info()) }
        showToast(if (trimmed.isEmpty()) "ล้าง URL อัปเดตแล้ว" else "บันทึก URL อัปเดต OTA แล้ว")
    }

    fun checkOta() {
        if (_uiState.value.otaRunning) return
        _uiState.update { it.copy(otaRunning = true, otaPct = 0, showJobCard = true) }
        viewModelScope.launch {
            otaManager.checkAndDownload { ev ->
                handleOtaEvent(ev)
            }
        }
    }

    fun pushOta() {
        if (_uiState.value.otaRunning || _uiState.value.isAnyJobRunning) return
        _uiState.update { it.copy(otaRunning = true, otaPct = 0, showJobCard = true) }
        viewModelScope.launch {
            otaManager.pushToEcu { ev ->
                handleOtaEvent(ev)
            }
        }
    }

    private fun handleOtaEvent(ev: com.motorboy.ecu.model.OtaEvent) {
        when (ev.phase) {
            "done", "error" -> {
                showJobUntilMs = System.currentTimeMillis() + 6000L
                val isDone = ev.phase == "done"
                if (isDone) haptics.play(HapticEngine.Pattern.TICK_100) else haptics.play(HapticEngine.Pattern.FAIL)
                _uiState.update {
                    it.copy(
                        otaRunning = false,
                        otaPct = if (isDone) 100 else ev.pct,
                        otaMessage = ev.msg,
                        otaInfo = otaManager.info()
                    )
                }
                showToast(ev.msg)
            }
            else -> {
                _uiState.update {
                    it.copy(
                        otaRunning = true,
                        otaPct = ev.pct,
                        otaMessage = ev.msg,
                        otaInfo = otaManager.info()
                    )
                }
            }
        }
    }

    // ------------------------------------------------------------------ Assistant & Toast
    fun onAssistantClick() {
        haptics.play(HapticEngine.Pattern.HOLD)
        val s = _uiState.value
        val hint = when {
            s.isAnyJobRunning -> "กำลังทำงาน ห้ามถอดไฟหรือปิดแอป"
            !s.status.link.ecu -> "เริ่มจากกด \"เชื่อมต่อกล่อง\""
            s.isCarBatteryCritical -> "แบตรถต่ำเกินไป ชาร์จก่อนแล้วค่อยแฟลช"
            s.status.files.backupBytes == 0L -> "แนะนำให้ดูดไฟล์เดิมเก็บไว้ก่อนแฟลช"
            !s.fileOk -> "เลือกไฟล์ .BIN ที่จะแฟลช"
            !s.sumOk -> "กด \"ตรวจเช็ก/ซ่อม Checksum\" ก่อน"
            else -> "พร้อมแล้ว กดค้างที่ \"แฟลชลงกล่อง\""
        }
        val cueParts = buildList {
            if (s.cueState.carSeverity == CueSeverity.CRIT) add("แบตรถวิกฤต ห้ามแฟลช")
            else if (s.cueState.carSeverity == CueSeverity.WARN) add("แบตรถเริ่มต่ำ")
            if (s.cueState.phoneSeverity == CueSeverity.CRIT) add("แบตมือถือวิกฤต")
            if (s.cueState.isNight) add("ดึกแล้ว พักสายตาสักครู่")
        }
        val full = if (cueParts.isEmpty()) hint else "$hint (${cueParts.joinToString(" / ")})"
        showToast(full)
    }

    fun showToast(message: String) {
        toastJob?.cancel()
        _uiState.update { it.copy(toastMessage = message.lineSequence().firstOrNull().orEmpty()) }
        toastJob = viewModelScope.launch {
            delay(3000L)
            _uiState.update { it.copy(toastMessage = null) }
        }
    }

    // ------------------------------------------------------------------ Connectivity / OTG / Hotspot
    fun refreshConnectivityPermissions() {
        connectivityHub.refreshPermissions()
        usbOtgManager.refresh()
    }

    fun toggleHotspot() {
        when (_uiState.value.connectivity.hotspotStatus) {
            is HotspotStatus.Active, HotspotStatus.Starting -> {
                connectivityHub.stopHotspot()
                showToast("หยุดแชร์ Wi-Fi ชั่วคราวแล้ว")
            }
            else -> {
                connectivityHub.startHotspot()
            }
        }
    }

    fun requestUsbOtgPermission() {
        usbOtgManager.refresh()
        val pendingRequested = usbOtgManager.requestPermissionForFirstPending()
        if (pendingRequested) {
            showToast("กรุณากดอนุญาตเชื่อมต่ออุปกรณ์ USB OTG")
        } else if (_uiState.value.connectivity.usbDevices.isEmpty()) {
            showToast("ยังไม่พบอุปกรณ์ USB OTG เสียบอยู่")
        } else {
            showToast("อุปกรณ์ USB OTG ได้รับสิทธิ์ครบแล้ว")
        }
    }

    fun refreshUsbOtg() {
        usbOtgManager.refresh()
        val count = _uiState.value.connectivity.usbDevices.size
        showToast(if (count == 0) "ไม่พบอุปกรณ์ USB OTG" else "พบอุปกรณ์ USB OTG $count รายการ")
    }

    override fun onCleared() {
        wifiConnector?.disconnect()
        otgCloseQuiet()
        connectivityHub.release()
        usbOtgManager.release()
        super.onCleared()
    }
}
