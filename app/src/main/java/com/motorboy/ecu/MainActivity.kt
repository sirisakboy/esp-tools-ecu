package com.motorboy.ecu

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.FlashOn
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.FlashOn
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.motorboy.ecu.hardware.HapticEngine
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.ui.MainTab
import com.motorboy.ecu.ui.MotorBoyViewModel
import com.motorboy.ecu.ui.components.AssistantButton
import com.motorboy.ecu.ui.components.MotorBoyHeader
import com.motorboy.ecu.ui.components.SingleSentenceToast
import com.motorboy.ecu.ui.screens.DeviceScreen
import com.motorboy.ecu.ui.screens.DiagnosticsScreen
import com.motorboy.ecu.ui.screens.GarageScreen
import com.motorboy.ecu.ui.theme.MbColors
import com.motorboy.ecu.ui.theme.MotorBoyTheme

class MainActivity : ComponentActivity() {

    private val viewModel: MotorBoyViewModel by viewModels()
    private var pendingWifiAction: (() -> Unit)? = null

    private val filePicker = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) viewModel.uploadBinFromUri(uri)
    }

    private val wifiPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grants ->
        viewModel.refreshConnectivityPermissions()
        if (grants.values.all { it }) {
            pendingWifiAction?.invoke()
        } else {
            viewModel.showToast("ต้องอนุญาตสิทธิ์ Wi-Fi / ตำแหน่ง เพื่อใช้งานระบบ Wi-Fi กล่องและแชร์")
        }
        pendingWifiAction = null
    }

    private val batteryReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            pushBattery(intent)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val initialBat = ContextCompat.registerReceiver(
            this,
            batteryReceiver,
            IntentFilter(Intent.ACTION_BATTERY_CHANGED),
            ContextCompat.RECEIVER_NOT_EXPORTED
        )
        pushBattery(initialBat)

        setContent {
            MotorBoyTheme {
                val state by viewModel.uiState.collectAsStateWithLifecycle()

                Scaffold(
                    containerColor = MbColors.Bg,
                    contentWindowInsets = WindowInsets.safeDrawing,
                    bottomBar = {
                        NavigationBar(
                            containerColor = MbColors.Surface,
                            windowInsets = WindowInsets.navigationBars
                        ) {
                            NavigationBarItem(
                                selected = state.activeTab == MainTab.GARAGE,
                                onClick = { viewModel.selectTab(MainTab.GARAGE) },
                                icon = {
                                    Icon(
                                        imageVector = if (state.activeTab == MainTab.GARAGE) Icons.Filled.FlashOn else Icons.Outlined.FlashOn,
                                        contentDescription = stringResource(R.string.nav_garage)
                                    )
                                },
                                label = { Text(stringResource(R.string.nav_garage)) },
                                colors = navColors(),
                                modifier = Modifier.testTag("nav_garage")
                            )
                            NavigationBarItem(
                                selected = state.activeTab == MainTab.DIAGNOSTICS,
                                onClick = { viewModel.selectTab(MainTab.DIAGNOSTICS) },
                                icon = {
                                    Icon(
                                        imageVector = if (state.activeTab == MainTab.DIAGNOSTICS) Icons.Filled.Build else Icons.Outlined.Build,
                                        contentDescription = stringResource(R.string.nav_diag)
                                    )
                                },
                                label = { Text(stringResource(R.string.nav_diag)) },
                                colors = navColors(),
                                modifier = Modifier.testTag("nav_diagnostics")
                            )
                            NavigationBarItem(
                                selected = state.activeTab == MainTab.DEVICE,
                                onClick = { viewModel.selectTab(MainTab.DEVICE) },
                                icon = {
                                    Icon(
                                        imageVector = if (state.activeTab == MainTab.DEVICE) Icons.Filled.Memory else Icons.Outlined.Memory,
                                        contentDescription = stringResource(R.string.nav_device)
                                    )
                                },
                                label = { Text(stringResource(R.string.nav_device)) },
                                colors = navColors(),
                                modifier = Modifier.testTag("nav_device")
                            )
                        }
                    }
                ) { innerPadding ->
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(innerPadding)
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .widthIn(max = 600.dp)
                                .align(Alignment.TopCenter)
                        ) {
                            MotorBoyHeader(
                                ecuId = state.status.link.id,
                                mode = state.mode,
                                cueState = state.cueState,
                                onModePillClick = {
                                    viewModel.switchMode(
                                        if (state.mode == AppMode.DEMO) AppMode.HARDWARE else AppMode.DEMO
                                    )
                                }
                            )

                            when (state.activeTab) {
                                MainTab.GARAGE -> GarageScreen(
                                    state = state,
                                    onConnectEcu = { viewModel.connectEcu() },
                                    onStartDump = { viewModel.startDump() },
                                    onPickBinFile = {
                                        filePicker.launch(arrayOf("application/octet-stream", "*/*"))
                                    },
                                    onLoadSampleBin = { corrupted -> viewModel.loadDemoSampleBin(corrupted) },
                                    onSelectChecksumAlgo = { algo -> viewModel.setChecksumAlgo(algo) },
                                    onRunChecksum = { fix -> viewModel.runChecksum(fix) },
                                    onFlashHoldStart = { viewModel.haptics.play(HapticEngine.Pattern.HOLD) },
                                    onStartFlash = { rec -> viewModel.startFlash(rec) },
                                    onHoldEarlyRelease = { viewModel.showToast("กดค้างต่อเนื่องเพื่อยืนยัน") },
                                    onAbortJob = { viewModel.abortJob() },
                                    onSaveFile = { kind -> viewModel.saveFile(kind) },
                                    onUpdateTelemetryConfig = { cfg -> viewModel.updateTelemetryConfig(cfg) },
                                    onResetTelemetryConfig = { viewModel.resetTelemetryConfig() }
                                )

                                MainTab.DIAGNOSTICS -> DiagnosticsScreen(
                                    state = state,
                                    onReadDtc = { viewModel.readDtc() },
                                    onClearDtc = { viewModel.clearDtc() },
                                    onHoldStart = { viewModel.haptics.play(HapticEngine.Pattern.HOLD) },
                                    onHoldEarlyRelease = { viewModel.showToast("กดค้างต่อเนื่องเพื่อยืนยัน") },
                                    onStartHealthScan = { viewModel.startHealthScan() },
                                    onReloadMap = { viewModel.loadLiveMap() }
                                )

                                MainTab.DEVICE -> DeviceScreen(
                                    state = state,
                                    onSwitchMode = { mode -> viewModel.switchMode(mode) },
                                    onUpdateDemoConfig = { transform -> viewModel.updateDemoConfig(transform) },
                                    onConnectWifiWithPermissions = {
                                        withWifiPermission { viewModel.connectHardwareWifi() }
                                    },
                                    onProbeOtg = { info -> viewModel.otgProbe(info) },
                                    onOtgScan = { viewModel.otgScan() },
                                    onOtgProvision = { mode, ssid, pass, tok ->
                                        viewModel.otgProvision(mode, ssid, pass, tok)
                                    },
                                    onOtgFactoryReset = { tok -> viewModel.otgFactoryReset(tok) },
                                    onOtgExit = { viewModel.otgExit() },
                                    onOtgDownloadFirmware = { viewModel.otgDownloadRealFirmware() },
                                    onOtgFlash = { viewModel.otgFlashNow() },
                                    onClearCredentials = { viewModel.clearCredentials() },
                                    onSaveOtaUrl = { url -> viewModel.saveOtaManifestUrl(url) },
                                    onCheckOta = { viewModel.checkOta() },
                                    onPushOta = { viewModel.pushOta() },
                                    onRequestWifiPermission = {
                                        withWifiPermission {
                                            viewModel.refreshConnectivityPermissions()
                                            viewModel.showToast("สิทธิ์ Wi-Fi และอุปกรณ์ใกล้เคียงพร้อมใช้งานแล้ว")
                                        }
                                    },
                                    onToggleHotspot = {
                                        withWifiPermission { viewModel.toggleHotspot() }
                                    },
                                    onOpenSystemHotspotSettings = { openSystemHotspotSettings() },
                                    onRequestUsbOtgPermission = { viewModel.requestUsbOtgPermission() },
                                    onRefreshUsbOtg = { viewModel.refreshUsbOtg() }
                                )
                            }
                        }

                        // Single-sentence 3000ms non-blocking toast banner
                        SingleSentenceToast(
                            message = state.toastMessage,
                            modifier = Modifier
                                .align(Alignment.TopCenter)
                                .widthIn(max = 560.dp)
                                .padding(top = 6.dp)
                        )

                        // 48dp Smart Assistant Button
                        AssistantButton(
                            onClick = { viewModel.onAssistantClick() },
                            modifier = Modifier
                                .align(Alignment.BottomEnd)
                                .padding(end = 16.dp, bottom = 16.dp)
                        )
                    }
                }
            }
        }
    }

    @androidx.compose.runtime.Composable
    private fun navColors() = NavigationBarItemDefaults.colors(
        selectedIconColor = MbColors.Cyan,
        selectedTextColor = MbColors.Cyan,
        indicatorColor = MbColors.Cyan.copy(alpha = 0.14f),
        unselectedIconColor = MbColors.Steel,
        unselectedTextColor = MbColors.Steel
    )

    private fun withWifiPermission(action: () -> Unit) {
        val needed = if (Build.VERSION.SDK_INT >= 33) {
            arrayOf(Manifest.permission.NEARBY_WIFI_DEVICES)
        } else {
            arrayOf(
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION
            )
        }
        val granted = needed.all {
            ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED
        }
        if (granted) {
            action()
        } else {
            pendingWifiAction = action
            wifiPermissionLauncher.launch(needed)
        }
    }

    private fun pushBattery(intent: Intent?) {
        if (intent == null) return
        val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        if (level < 0 || scale <= 0) return
        val pct = level * 100 / scale
        val status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL
        viewModel.updatePhoneBattery(pct, charging)
    }

    private fun openSystemHotspotSettings() {
        runCatching {
            startActivity(Intent(Settings.ACTION_WIRELESS_SETTINGS))
        }.onFailure {
            runCatching {
                startActivity(Intent(Settings.ACTION_WIFI_SETTINGS))
            }.onFailure {
                viewModel.showToast("ไม่สามารถเปิดหน้าตั้งค่า Wi-Fi / Hotspot ของระบบได้")
            }
        }
    }

    override fun onResume() {
        super.onResume()
        viewModel.refreshConnectivityPermissions()
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(batteryReceiver) }
        super.onDestroy()
    }
}
