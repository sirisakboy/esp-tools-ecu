package com.motorboy.ecu.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil3.compose.AsyncImage
import com.motorboy.ecu.R
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.DemoConfig
import com.motorboy.ecu.model.DemoHeartbeatMode
import com.motorboy.ecu.model.UsbOtgDeviceInfo
import com.motorboy.ecu.ui.MotorBoyUiState
import com.motorboy.ecu.ui.components.ConnectivityStatusCard
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors

@Composable
fun DeviceScreen(
    state: MotorBoyUiState,
    onSwitchMode: (AppMode) -> Unit,
    onUpdateDemoConfig: ((DemoConfig) -> DemoConfig) -> Unit,
    onConnectWifiWithPermissions: () -> Unit,
    onProbeOtg: (UsbOtgDeviceInfo) -> Unit,
    onOtgScan: () -> Unit,
    onOtgProvision: (mode: String, staSsid: String, staPass: String, token: String) -> Unit,
    onOtgFactoryReset: (token: String) -> Unit,
    onOtgExit: () -> Unit,
    onOtgDownloadFirmware: () -> Unit,
    onOtgFlash: () -> Unit,
    onClearCredentials: () -> Unit,
    onSaveOtaUrl: (String) -> Unit,
    onCheckOta: () -> Unit,
    onPushOta: () -> Unit,
    onRequestWifiPermission: () -> Unit,
    onToggleHotspot: () -> Unit,
    onOpenSystemHotspotSettings: () -> Unit,
    onRequestUsbOtgPermission: () -> Unit,
    onRefreshUsbOtg: () -> Unit,
    modifier: Modifier = Modifier
) {
    val scroll = rememberScrollState()
    var otgMode by remember { mutableStateOf("auto") }
    var otgSsid by remember { mutableStateOf("") }
    var otgPass by remember { mutableStateOf("") }
    var otgToken by remember { mutableStateOf("") }
    var selectedUsb by remember { mutableStateOf<String?>(null) }
    var otaUrlInput by remember(state.otaInfo.manifestUrl) { mutableStateOf(state.otaInfo.manifestUrl) }

    val previewPainter = if (LocalInspectionMode.current) {
        painterResource(R.drawable.img_ecu_hero)
    } else {
        null
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(scroll)
            .padding(horizontal = 16.dp)
            .padding(bottom = 104.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // 1. Hardware Hero Banner + Mode Switcher
        Surface(
            color = MbColors.Surface,
            shape = RoundedCornerShape(16.dp),
            border = BorderStroke(1.dp, MbColors.Line),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column {
                AsyncImage(
                    model = R.drawable.img_ecu_hero,
                    contentDescription = stringResource(R.string.cd_hero_banner),
                    placeholder = previewPainter,
                    error = previewPainter,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .fillMaxWidth()
                        .aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp))
                )
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "โหมดการทำงาน (Demo / Hardware)",
                        color = MbColors.Text,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Spacer(Modifier.height(10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        ModeOptionChip(
                            label = "DEMO SIMULATOR",
                            selected = state.mode == AppMode.DEMO,
                            accent = MbColors.Cyan,
                            testTag = "select_demo_mode_button",
                            onClick = { onSwitchMode(AppMode.DEMO) },
                            modifier = Modifier.weight(1f)
                        )
                        ModeOptionChip(
                            label = "ESP8266 HARDWARE",
                            selected = state.mode == AppMode.HARDWARE,
                            accent = MbColors.Violet,
                            testTag = "select_hardware_mode_button",
                            onClick = { onSwitchMode(AppMode.HARDWARE) },
                            modifier = Modifier.weight(1f)
                        )
                    }
                }
            }
        }

        // 2A. Demo Simulator Controls (from Preview.tsx)
        if (state.mode == AppMode.DEMO) {
            MbCard {
                Text(
                    text = "ตัวจำลองสัญญาณ (Demo Simulator)",
                    color = MbColors.Text,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold
                )
                Spacer(Modifier.height(12.dp))

                SimSegGroup(
                    title = "K-Line Heartbeat · การตอบสนองของ ECU",
                    options = listOf(
                        "ตอบไว" to (state.demoConfig.heartbeatMode == DemoHeartbeatMode.FAST),
                        "ตอบช้า" to (state.demoConfig.heartbeatMode == DemoHeartbeatMode.SLOW),
                        "กล่องเงียบ" to (state.demoConfig.heartbeatMode == DemoHeartbeatMode.SILENT)
                    ),
                    onSelect = { idx ->
                        val hb = when (idx) {
                            0 -> DemoHeartbeatMode.FAST
                            1 -> DemoHeartbeatMode.SLOW
                            else -> DemoHeartbeatMode.SILENT
                        }
                        onUpdateDemoConfig { it.copy(heartbeatMode = hb) }
                    }
                )

                Spacer(Modifier.height(12.dp))
                SimSegGroup(
                    title = "จุดสัญญาณแบตรถ",
                    options = listOf(
                        "12.6 V · พร้อม" to (state.demoConfig.carVoltage > 12.1f),
                        "11.8 V · ต่ำ" to (state.demoConfig.carVoltage in 11.51f..12.1f),
                        "11.2 V · วิกฤต" to (state.demoConfig.carVoltage <= 11.5f)
                    ),
                    onSelect = { idx ->
                        val v = when (idx) {
                            0 -> 12.62f
                            1 -> 11.8f
                            else -> 11.2f
                        }
                        onUpdateDemoConfig { it.copy(carVoltage = v) }
                    }
                )

                Spacer(Modifier.height(12.dp))
                SimSegGroup(
                    title = "จุดสัญญาณแบตมือถือ",
                    options = listOf(
                        "จริง" to (state.demoConfig.phonePctOverride == null),
                        "80%" to (state.demoConfig.phonePctOverride == 80),
                        "30%" to (state.demoConfig.phonePctOverride == 30),
                        "10%" to (state.demoConfig.phonePctOverride == 10)
                    ),
                    onSelect = { idx ->
                        val pct = when (idx) {
                            1 -> 80
                            2 -> 30
                            3 -> 10
                            else -> null
                        }
                        onUpdateDemoConfig { it.copy(phonePctOverride = pct) }
                    }
                )

                Spacer(Modifier.height(12.dp))
                SimSegGroup(
                    title = "จุดสัญญาณเวลา",
                    options = listOf(
                        "อัตโนมัติ" to (state.demoConfig.nightOverride == null),
                        "กลางวัน" to (state.demoConfig.nightOverride == false),
                        "หลัง 23:00 น." to (state.demoConfig.nightOverride == true)
                    ),
                    onSelect = { idx ->
                        val night = when (idx) {
                            1 -> false
                            2 -> true
                            else -> null
                        }
                        onUpdateDemoConfig { it.copy(nightOverride = night) }
                    }
                )
            }
        }

        // 2B. Hardware Wi-Fi & First-Time Setup Card
        MbCard {
            Text(
                text = "การเชื่อมต่อกล่อง ESP8266",
                color = MbColors.Text,
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(8.dp))
            if (state.hasCredentials) {
                Text(
                    text = "จับคู่แล้ว · SSID: ${state.savedSsid} · สถานะ Wi-Fi: ${state.wifiState?.name ?: "รอเชื่อมต่อ"}",
                    color = MbColors.Cyan,
                    fontFamily = JetBrainsMonoFamily,
                    fontSize = 12.sp
                )
                Spacer(Modifier.height(10.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Button(
                        onClick = onConnectWifiWithPermissions,
                        shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = MbColors.Violet),
                        modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("connect_wifi_button")
                    ) {
                        Text("เชื่อม Wi-Fi กล่อง")
                    }
                    OutlinedButton(
                        onClick = onClearCredentials,
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, MbColors.Danger.copy(alpha = 0.6f)),
                        modifier = Modifier.heightIn(min = 48.dp).testTag("reset_pairing_button")
                    ) {
                        Text("ล้างการจับคู่", color = MbColors.Danger)
                    }
                }
            } else {
                Text(
                    text = state.otgMessage,
                    color = MbColors.Dim,
                    fontSize = 13.sp
                )
                Spacer(Modifier.height(10.dp))
                // 1) pick the USB serial adapter (phone = USB host, box = device)
                val devices = state.connectivity.usbDevices
                if (devices.isEmpty()) {
                    Text(
                        "ยังไม่พบอุปกรณ์ USB — เสียบสาย OTG ระหว่างโทรศัพท์กับกล่อง",
                        color = MbColors.Dim,
                        fontSize = 12.sp
                    )
                } else {
                    devices.forEach { d ->
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            RadioButton(
                                selected = selectedUsb == d.deviceName,
                                onClick = { selectedUsb = d.deviceName }
                            )
                            Text(
                                text = d.label + if (d.hasPermission) "" else " (ยังไม่ได้รับสิทธิ์ USB)",
                                color = if (selectedUsb == d.deviceName) MbColors.Cyan else MbColors.Text,
                                fontSize = 12.sp,
                                fontFamily = JetBrainsMonoFamily
                            )
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                OutlinedButton(
                    onClick = {
                        val picked = devices.firstOrNull { it.deviceName == selectedUsb } ?: devices.firstOrNull()
                        picked?.let(onProbeOtg)
                    },
                    enabled = !state.otgBusy && devices.isNotEmpty(),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("otg_probe_button")
                ) {
                    Text(if (state.otgBusy) "กำลังเชื่อมกล่อง…" else "ตรวจกล่องผ่าน OTG")
                }

                // 2) the box answered: show its state and the Wi-Fi form
                state.otgBox?.let { box ->
                    Spacer(Modifier.height(10.dp))
                    Text(
                        text = "กล่อง: ${if (box.provisioned) "ตั้งค่าแล้ว" else "ยังไม่ตั้งค่า"} · ${box.version} · โหมด ${box.mode} · AP ${box.apSsid}",
                        color = MbColors.Cyan,
                        fontSize = 12.sp,
                        fontFamily = JetBrainsMonoFamily
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf("auto", "ap", "sta").forEach { m ->
                            FilterChip(
                                selected = otgMode == m,
                                onClick = { otgMode = m },
                                label = { Text(m) }
                            )
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                    if (otgMode != "ap") {
                        OutlinedButton(
                            onClick = onOtgScan,
                            enabled = !state.otgBusy,
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp).testTag("otg_scan_button")
                        ) {
                            Text("ค้นหา Wi-Fi จากกล่อง")
                        }
                        if (state.otgNetworks.isNotEmpty()) {
                            state.otgNetworks.take(8).forEach { n ->
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            otgSsid = n.ssid
                                            if (!n.auth) otgPass = ""
                                        }
                                ) {
                                    Text(
                                        text = "📶 ${n.ssid}  ${n.rssi} dBm${if (n.auth) "  🔒" else ""}",
                                        color = MbColors.Text,
                                        fontSize = 12.sp,
                                        fontFamily = JetBrainsMonoFamily
                                    )
                                }
                            }
                        }
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = otgSsid,
                            onValueChange = { otgSsid = it },
                            label = { Text("ชื่อ Wi-Fi ที่กล่องจะเชื่อม (sta)") },
                            singleLine = true,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = MbColors.Cyan,
                                unfocusedBorderColor = MbColors.Line,
                                focusedTextColor = MbColors.Text,
                                unfocusedTextColor = MbColors.Text
                            ),
                            modifier = Modifier.fillMaxWidth().testTag("otg_ssid_input")
                        )
                        Spacer(Modifier.height(8.dp))
                        OutlinedTextField(
                            value = otgPass,
                            onValueChange = { otgPass = it },
                            label = { Text("รหัสผ่าน Wi-Fi นั้น") },
                            singleLine = true,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = MbColors.Cyan,
                                unfocusedBorderColor = MbColors.Line,
                                focusedTextColor = MbColors.Text,
                                unfocusedTextColor = MbColors.Text
                            ),
                            modifier = Modifier.fillMaxWidth().testTag("otg_pass_input")
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    Button(
                        onClick = { onOtgProvision(otgMode, otgSsid, otgPass, otgToken) },
                        enabled = !state.otgBusy && (otgMode == "ap" || otgSsid.isNotBlank()),
                        shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = MbColors.Violet),
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("otg_provision_button")
                    ) {
                        Text(if (state.otgBusy) "กำลังตั้งค่ากล่อง…" else "ตั้งค่ากล่อง (OTG)")
                    }
                    Spacer(Modifier.height(8.dp))
                    OutlinedButton(
                        onClick = onOtgExit,
                        enabled = !state.otgBusy,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp).testTag("otg_exit_button")
                    ) {
                        Text("ปล่อยกล่องบูตตามปกติ")
                    }
                    if (box.provisioned) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            "แก้ค่าใช้ token ที่เคยจับคู่ไว้อัตโนมัติ · รีเซ็ตจากโรงงาน (โทรศัพท์เครื่องใหม่) ต้องกรอก token เอง",
                            color = MbColors.Dim,
                            fontSize = 11.sp
                        )
                        OutlinedTextField(
                            value = otgToken,
                            onValueChange = { otgToken = it },
                            label = { Text("token ปัจจุบันของกล่อง (สำหรับรีเซ็ตจากโรงงาน)") },
                            singleLine = true,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = MbColors.Cyan,
                                unfocusedBorderColor = MbColors.Line,
                                focusedTextColor = MbColors.Text,
                                unfocusedTextColor = MbColors.Text
                            ),
                            modifier = Modifier.fillMaxWidth().testTag("otg_token_input")
                        )
                        Spacer(Modifier.height(8.dp))
                        OutlinedButton(
                            onClick = { onOtgFactoryReset(otgToken) },
                            enabled = !state.otgBusy,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MbColors.Danger.copy(alpha = 0.6f)),
                            modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp).testTag("otg_factory_reset_button")
                        ) {
                            Text("รีเซ็ตกล่องจากโรงงาน", color = MbColors.Danger)
                        }
                    }
                }
            }
        }

        // 2C. OTG, Wi-Fi Receive & Share + Cellular Coexistence Card
        ConnectivityStatusCard(
            summary = state.connectivity,
            wifiState = state.wifiState,
            onRequestWifiPermission = onRequestWifiPermission,
            onToggleHotspot = onToggleHotspot,
            onOpenSystemHotspotSettings = onOpenSystemHotspotSettings,
            onRequestUsbOtgPermission = onRequestUsbOtgPermission,
            onRefreshUsbOtg = onRefreshUsbOtg
        )

        // 2E. Direct ESP flash over OTG (ESP8266 ROM bootloader — works on a blank/broken box too)
        MbCard {
            Text(
                text = "แฟลช ESP ผ่าน OTG (ตรง)",
                color = MbColors.Text,
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(8.dp))
            Text(text = state.otgFlashMessage, color = MbColors.Dim, fontSize = 13.sp)
            Spacer(Modifier.height(10.dp))
            OutlinedButton(
                onClick = onOtgDownloadFirmware,
                enabled = !state.otgFlashBusy,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp).testTag("otg_download_fw_button")
            ) {
                Text("โหลดเวอร์ชันจริงจาก GitHub")
            }
            state.otgFlashImage?.let { img ->
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "${img.version} · ${img.sizeBytes / 1024} KB · sha256 ✓",
                    color = MbColors.Cyan,
                    fontSize = 12.sp,
                    fontFamily = JetBrainsMonoFamily
                )
            }
            if (state.otgFlashBusy) {
                Spacer(Modifier.height(8.dp))
                LinearProgressIndicator(
                    progress = { state.otgFlashPct / 100f },
                    modifier = Modifier.fillMaxWidth()
                )
            }
            Spacer(Modifier.height(10.dp))
            Button(
                onClick = onOtgFlash,
                enabled = !state.otgFlashBusy && state.otgFlashImage != null,
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = MbColors.Violet),
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("otg_flash_button")
            ) {
                Text(if (state.otgFlashBusy) "กำลังแฟลช ${state.otgFlashPct}%" else "แฟลชลงกล่องผ่าน OTG")
            }
            Spacer(Modifier.height(6.dp))
            Text(
                text = "บอร์ดถูกรีเซ็ตเข้าโหมดแฟลชอัตโนมัติผ่านสาย (DTR/RTS) — ไม่ต้องกดปุ่ม FLASH บนบอร์ด ใช้กับกล่องที่ยังไม่ตั้งค่าหรือไม่ตอบสนองก็ได้",
                color = MbColors.Dim,
                fontSize = 11.sp
            )
        }

        // 3. Dual-OTA Updater Card
        MbCard {
            Text(
                text = "อัปเดต Dual-OTA (ESP8266)",
                color = MbColors.Text,
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(6.dp))
            val otaSummary = buildList {
                if (!state.otaInfo.enabled) add("ยังไม่ได้ตั้งค่า URL อัปเดต")
                else if (state.otaInfo.version.isNotBlank()) add("เวอร์ชันที่โหลดไว้: ${state.otaInfo.version}")
                if (state.otaInfo.fwReady) add("Firmware พร้อม")
                if (state.otaInfo.fsReady) add("UI พร้อม")
            }.joinToString(" · ").ifBlank { "ยังไม่มีไฟล์อัปเดต" }

            Text(otaSummary, color = MbColors.Dim, fontSize = 13.sp)
            if (state.otaMessage.isNotBlank()) {
                Spacer(Modifier.height(4.dp))
                Text(state.otaMessage, color = MbColors.Cyan, fontSize = 12.sp)
            }
            Spacer(Modifier.height(10.dp))
            OutlinedTextField(
                value = otaUrlInput,
                onValueChange = { otaUrlInput = it },
                label = { Text("Manifest JSON URL (MB_OTA_URL)") },
                singleLine = true,
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = MbColors.Cyan,
                    unfocusedBorderColor = MbColors.Line,
                    focusedTextColor = MbColors.Text,
                    unfocusedTextColor = MbColors.Text
                ),
                modifier = Modifier.fillMaxWidth().testTag("ota_url_input")
            )
            Spacer(Modifier.height(8.dp))
            OutlinedButton(
                onClick = { onSaveOtaUrl(otaUrlInput) },
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, MbColors.Line),
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) {
                Text("บันทึก URL อัปเดต", color = MbColors.Text)
            }
            Spacer(Modifier.height(8.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = onCheckOta,
                    enabled = state.otaInfo.enabled && !state.otaRunning,
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = MbColors.Surface2, contentColor = MbColors.Text),
                    border = BorderStroke(1.dp, MbColors.Line),
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("ota_check_button")
                ) {
                    Text("โหลดอัปเดต (4G/5G)", fontSize = 13.sp)
                }
                OutlinedButton(
                    onClick = onPushOta,
                    enabled = (state.otaInfo.fwReady || state.otaInfo.fsReady) && !state.otaRunning && !state.isAnyJobRunning,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MbColors.Cyan),
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("ota_push_button")
                ) {
                    Text("ยิง OTA ลงกล่อง", color = MbColors.Cyan, fontSize = 13.sp)
                }
            }
        }

        // 4. Hardware Pins & Safety Reference (from HARDWARE_PINS.md & App.tsx)
        MbCard {
            Text(
                text = "แผนผังขา ESP8266 ↔ L9637D & กฎความปลอดภัย",
                color = MbColors.Orange,
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(8.dp))
            Text(
                text = "• GPIO15 (D8) → 1 kΩ → L9637D Pin 4 (TX)\n" +
                    "• GPIO13 (D7) ← L9637D Pin 1 (RX, VCC ต้องเป็น 3.3V)\n" +
                    "• L9637D Pin 6 (K) ↔ 510 Ω pull-up ไป +12V VS\n" +
                    "• K-Line 10400 bps · ปลุกกล่อง 70ms LOW / 120ms HIGH\n" +
                    "• ห้ามแฟลชเมื่อแบตรถ ≤ 11.5V และสำรองไฟล์เดิมทุกครั้ง",
                color = MbColors.Dim,
                fontSize = 13.sp,
                lineHeight = 20.sp
            )
        }
    }
}

@Composable
private fun ModeOptionChip(
    label: String,
    selected: Boolean,
    accent: Color,
    testTag: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    Surface(
        color = if (selected) accent.copy(alpha = 0.14f) else MbColors.Surface2,
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, if (selected) accent else MbColors.Line),
        modifier = modifier
            .heightIn(min = 48.dp)
            .testTag(testTag)
            .clickable(onClick = onClick)
    ) {
        Box(contentAlignment = Alignment.Center, modifier = Modifier.padding(horizontal = 8.dp)) {
            Text(
                text = label,
                color = if (selected) accent else MbColors.Dim,
                fontFamily = JetBrainsMonoFamily,
                fontWeight = FontWeight.Bold,
                fontSize = 11.sp
            )
        }
    }
}

@Composable
private fun SimSegGroup(
    title: String,
    options: List<Pair<String, Boolean>>,
    onSelect: (Int) -> Unit
) {
    Text(title, color = MbColors.Steel, fontSize = 12.sp, fontWeight = FontWeight.Medium)
    Spacer(Modifier.height(6.dp))
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        options.forEachIndexed { idx, (label, selected) ->
            Surface(
                color = if (selected) MbColors.Cyan.copy(alpha = 0.12f) else MbColors.Surface2,
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, if (selected) MbColors.Cyan else MbColors.Line),
                modifier = Modifier
                    .weight(1f)
                    .heightIn(min = 48.dp)
                    .clickable { onSelect(idx) }
            ) {
                Box(contentAlignment = Alignment.Center, modifier = Modifier.padding(horizontal = 4.dp)) {
                    Text(
                        text = label,
                        color = if (selected) MbColors.Cyan else MbColors.Text.copy(alpha = 0.8f),
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1
                    )
                }
            }
        }
    }
}
