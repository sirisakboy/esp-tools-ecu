package com.motorboy.ecu.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.model.HealthStatus
import com.motorboy.ecu.ui.MotorBoyUiState
import com.motorboy.ecu.ui.components.HoldConfirmButton
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors

@Composable
fun DiagnosticsScreen(
    state: MotorBoyUiState,
    onReadDtc: () -> Unit,
    onClearDtc: () -> Unit,
    onHoldStart: () -> Unit,
    onHoldEarlyRelease: () -> Unit,
    onStartHealthScan: () -> Unit,
    onReloadMap: () -> Unit,
    modifier: Modifier = Modifier
) {
    val scroll = rememberScrollState()
    var mapExpanded by remember { mutableStateOf(false) }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(scroll)
            .padding(horizontal = 16.dp)
            .padding(bottom = 104.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // 1. DTC Fault Reader
        MbCard {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text(
                        text = "รหัสข้อผิดพลาด (DTC)",
                        color = MbColors.Text,
                        fontSize = 20.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = state.dtcLastRead,
                        color = MbColors.Dim,
                        fontSize = 12.sp
                    )
                }
                val activeCount = state.dtcCodes.count { it.active }
                Surface(
                    color = if (activeCount > 0) MbColors.Danger.copy(alpha = 0.14f) else MbColors.Surface2,
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, if (activeCount > 0) MbColors.Danger else MbColors.Line)
                ) {
                    Text(
                        text = if (state.dtcRead) "ACTIVE $activeCount" else "READY",
                        color = if (activeCount > 0) MbColors.Danger else MbColors.Steel,
                        fontFamily = JetBrainsMonoFamily,
                        fontWeight = FontWeight.Bold,
                        fontSize = 11.sp,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                    )
                }
            }

            Spacer(Modifier.height(14.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = onReadDtc,
                    enabled = !state.isAnyJobRunning && state.status.link.ecu && !state.busyDtc,
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MbColors.Surface2,
                        contentColor = MbColors.Text
                    ),
                    border = BorderStroke(1.dp, MbColors.Line),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("read_dtc_button")
                ) {
                    Text("อ่าน DTC", fontWeight = FontWeight.SemiBold)
                }
                Box(modifier = Modifier.weight(1f)) {
                    HoldConfirmButton(
                        text = "กดค้างลบ DTC",
                        enabled = !state.isAnyJobRunning && state.status.link.ecu && !state.busyDtc,
                        holdDurationMs = 750L,
                        containerColor = Color.Transparent,
                        borderColor = MbColors.Danger.copy(alpha = 0.7f),
                        contentColor = MbColors.Danger,
                        testTag = "clear_dtc_button",
                        onHoldStart = onHoldStart,
                        onConfirmed = onClearDtc,
                        onReleasedEarly = onHoldEarlyRelease
                    )
                }
            }

            Spacer(Modifier.height(12.dp))
            if (!state.dtcRead) {
                Text(
                    text = if (state.status.link.ecu) "แตะ \"อ่าน DTC\" เพื่อดึงรหัส MIL จากกล่อง ECU"
                    else "เชื่อมต่อกล่อง ECU ในแท็บ โรงรถ ก่อนอ่านรหัสข้อผิดพลาด",
                    color = MbColors.Dim,
                    fontSize = 13.sp
                )
            } else if (state.dtcCodes.isEmpty()) {
                Surface(
                    color = MbColors.Surface2,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MbColors.Success.copy(alpha = 0.45f)),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Icon(Icons.Rounded.CheckCircle, contentDescription = null, tint = MbColors.Success)
                        Column {
                            Text("NO FAULTS", color = MbColors.Success, fontFamily = JetBrainsMonoFamily, fontWeight = FontWeight.Bold)
                            Text("ไม่พบรหัสปัญหาในกล่อง ECU", color = MbColors.Dim, fontSize = 13.sp)
                        }
                    }
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    state.dtcCodes.forEach { item ->
                        Surface(
                            color = MbColors.Surface2,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(
                                1.dp,
                                if (item.active) MbColors.Danger.copy(alpha = 0.5f) else MbColors.Warn.copy(alpha = 0.4f)
                            ),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column {
                                    Text(
                                        text = "MIL %02d".format(item.code),
                                        color = MbColors.Text,
                                        fontFamily = JetBrainsMonoFamily,
                                        fontWeight = FontWeight.Bold,
                                        fontSize = 16.sp
                                    )
                                    Text(
                                        text = "รหัส ${item.code} (ตารางคำอธิบายขึ้นกับรุ่น ECU)",
                                        color = MbColors.Dim,
                                        fontSize = 12.sp
                                    )
                                }
                                Surface(
                                    color = (if (item.active) MbColors.Danger else MbColors.Warn).copy(alpha = 0.14f),
                                    shape = RoundedCornerShape(6.dp)
                                ) {
                                    Text(
                                        text = if (item.active) "CURRENT" else "STORED",
                                        color = if (item.active) MbColors.Danger else MbColors.Warn,
                                        fontFamily = JetBrainsMonoFamily,
                                        fontWeight = FontWeight.Bold,
                                        fontSize = 11.sp,
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        // 2. 10-Second Sensor Health Scan
        MbCard {
            Text(
                text = "ตรวจสุขภาพเซ็นเซอร์ (10 วินาที)",
                color = MbColors.Text,
                fontSize = 20.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(6.dp))
            Surface(
                color = MbColors.Warn.copy(alpha = 0.08f),
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, MbColors.Warn.copy(alpha = 0.35f)),
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier.padding(10.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.Top
                ) {
                    Icon(Icons.Rounded.Warning, contentDescription = null, tint = MbColors.Warn)
                    Text(
                        text = "ประเมินจากค่า live ที่ ECU ส่งมา (เกณฑ์ร่าง) แนะนำให้สแกนขณะเครื่องติดและลองบิดคันเร่งเพื่อให้ TPS และ O2 มีช่วงการเปลี่ยนค่า",
                        color = MbColors.Warn,
                        fontSize = 12.sp
                    )
                }
            }

            Spacer(Modifier.height(12.dp))
            OutlinedButton(
                onClick = onStartHealthScan,
                enabled = !state.healthScanning && state.status.link.ecu,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MbColors.Cyan),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .testTag("health_scan_button")
            ) {
                Text(
                    text = if (state.healthScanning) "กำลังสแกน… ${state.healthSampleCount} ตัวอย่าง" else "RUN HEALTH SCAN (10 s)",
                    color = MbColors.Cyan,
                    fontFamily = JetBrainsMonoFamily,
                    fontWeight = FontWeight.Bold
                )
            }

            if (state.healthScanning) {
                Spacer(Modifier.height(10.dp))
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(8.dp)
                        .clip(RoundedCornerShape(999.dp))
                        .background(MbColors.Surface2)
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth(state.healthProgressPct / 100f)
                            .fillMaxHeight()
                            .background(MbColors.Cyan)
                    )
                }
            }

            if (state.healthResults.isNotEmpty()) {
                Spacer(Modifier.height(14.dp))
                val okN = state.healthResults.count { it.status == HealthStatus.OK }
                val degN = state.healthResults.count { it.status == HealthStatus.DEGRADED }
                val fltN = state.healthResults.count { it.status == HealthStatus.FAULT }
                val noN = state.healthResults.count { it.status == HealthStatus.NO_DATA }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    HealthSummaryBox("OK", okN, MbColors.Success, Modifier.weight(1f))
                    HealthSummaryBox("DEGRADED", degN, MbColors.Warn, Modifier.weight(1f))
                    HealthSummaryBox("FAULT", fltN, MbColors.Danger, Modifier.weight(1f))
                    HealthSummaryBox("NO DATA", noN, MbColors.Cyan, Modifier.weight(1f))
                }

                Spacer(Modifier.height(12.dp))
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    state.healthResults.forEach { r ->
                        val (badgeColor, badgeText) = when (r.status) {
                            HealthStatus.OK -> MbColors.Success to "OK"
                            HealthStatus.DEGRADED -> MbColors.Warn to "DEGRADED"
                            HealthStatus.FAULT -> MbColors.Danger to "FAULT"
                            HealthStatus.NO_DATA -> MbColors.Cyan to "NO DATA"
                        }
                        Surface(
                            color = MbColors.Surface2,
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(12.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(r.name, color = MbColors.Text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                                    Text(r.detail, color = MbColors.Dim, fontSize = 12.sp)
                                }
                                Spacer(Modifier.width(8.dp))
                                Surface(
                                    color = badgeColor.copy(alpha = 0.14f),
                                    shape = RoundedCornerShape(6.dp)
                                ) {
                                    Text(
                                        text = badgeText,
                                        color = badgeColor,
                                        fontFamily = JetBrainsMonoFamily,
                                        fontWeight = FontWeight.Bold,
                                        fontSize = 10.sp,
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        // 3. Live Channel Calibration Map (/api/map)
        MbCard {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .clickable {
                        mapExpanded = !mapExpanded
                        if (mapExpanded && state.liveMapChannels.isEmpty()) onReloadMap()
                    }
                    .testTag("livemap_toggle")
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("ตารางถอดรหัสค่าสด (/api/map)", color = MbColors.Text, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    Text("Table 0x11 & 0x17 · Offset / Scale / Bias", color = MbColors.Dim, fontSize = 12.sp)
                }
                Icon(
                    imageVector = if (mapExpanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                    contentDescription = null,
                    tint = MbColors.Steel
                )
            }
            AnimatedVisibility(visible = mapExpanded) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Spacer(Modifier.height(8.dp))
                    state.liveMapChannels.forEach { ch ->
                        Surface(
                            color = MbColors.Surface2,
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                modifier = Modifier.padding(10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(ch.label, color = MbColors.Text, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                                Text(
                                    text = "T:0x%02X · off:%d · len:%d · ×%.4f + %.2f".format(
                                        ch.table, ch.offset, ch.length, ch.scale, ch.bias
                                    ),
                                    color = MbColors.Cyan,
                                    fontFamily = JetBrainsMonoFamily,
                                    fontSize = 11.sp
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HealthSummaryBox(label: String, count: Int, color: Color, modifier: Modifier = Modifier) {
    Surface(
        color = MbColors.Surface2,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, MbColors.Line),
        modifier = modifier
    ) {
        Column(
            modifier = Modifier.padding(vertical = 8.dp, horizontal = 4.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = count.toString(),
                color = color,
                fontFamily = JetBrainsMonoFamily,
                fontWeight = FontWeight.Bold,
                fontSize = 18.sp
            )
            Text(
                text = label,
                color = MbColors.Dim,
                fontFamily = JetBrainsMonoFamily,
                fontSize = 9.sp
            )
        }
    }
}
