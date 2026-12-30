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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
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
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.hardware.HapticEngine
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.SavedFileKind
import com.motorboy.ecu.ui.MotorBoyUiState
import com.motorboy.ecu.ui.components.ActionBeaconBox
import com.motorboy.ecu.ui.components.HoldConfirmButton
import com.motorboy.ecu.ui.components.KLineHeartbeatCanvas
import com.motorboy.ecu.ui.components.TactileProgressCard
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors
import kotlin.math.roundToInt

@Composable
fun GarageScreen(
    state: MotorBoyUiState,
    onConnectEcu: () -> Unit,
    onStartDump: () -> Unit,
    onPickBinFile: () -> Unit,
    onLoadSampleBin: (Boolean) -> Unit,
    onSelectChecksumAlgo: (ChecksumAlgo) -> Unit,
    onRunChecksum: (Boolean) -> Unit,
    onFlashHoldStart: () -> Unit,
    onStartFlash: (Boolean) -> Unit,
    onHoldEarlyRelease: () -> Unit,
    onAbortJob: () -> Unit,
    onSaveFile: (SavedFileKind) -> Unit,
    modifier: Modifier = Modifier
) {
    val scroll = rememberScrollState()
    val live = state.live
    val stale = !state.status.link.ecu || !live.ecu || live.ageMs > 2500L
    var recoveryExpanded by remember { mutableStateOf(false) }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(scroll)
            .padding(horizontal = 16.dp)
            .padding(bottom = 104.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // 1. Hero RPM + K-Line Heartbeat Card
        MbCard {
            Row(
                verticalAlignment = Alignment.Bottom,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text(
                    text = if (!stale && live.rpm != null) live.rpm.roundToInt().toString() else "—",
                    color = MbColors.Text,
                    fontFamily = JetBrainsMonoFamily,
                    fontWeight = FontWeight.Bold,
                    fontSize = 40.sp,
                    lineHeight = 44.sp
                )
                Text(
                    text = "rpm",
                    color = MbColors.Steel,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(bottom = 4.dp)
                )
            }
            Spacer(Modifier.height(10.dp))
            KLineHeartbeatCanvas(
                ecuNowMs = live.nowMs,
                latestBeats = live.beats,
                connected = state.status.link.ecu && !stale,
                rttMs = live.rttMs,
                ageMs = live.ageMs
            )
        }

        // 2. Live 2x3 Sensor Grid
        MbCard {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SensorTile("TPS", live.tps?.let { "%.1f".format(it) }, "%", stale, Modifier.weight(1f))
                    SensorTile(
                        label = "BAT",
                        value = live.bat?.let { "%.1f".format(it) },
                        unit = "V",
                        stale = stale,
                        modifier = Modifier.weight(1f),
                        accentDanger = state.isCarBatteryCritical
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SensorTile("ECT", live.ect?.let { it.roundToInt().toString() }, "°C", stale, Modifier.weight(1f))
                    SensorTile("O2", live.o2?.let { "%.2f".format(it) }, "V", stale, Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SensorTile("IGN", live.ign?.let { "%.1f".format(it) }, "°", stale, Modifier.weight(1f))
                    SensorTile("INJ", live.inj?.let { "%.2f".format(it) }, "ms", stale, Modifier.weight(1f))
                }
            }
        }

        // 3. 5-Step Flash Workflow Card
        MbCard {
            Text(
                text = "งานแฟลช",
                color = MbColors.Text,
                fontSize = 24.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(16.dp))

            Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
                val running = state.isAnyJobRunning
                val connected = state.status.link.ecu
                val hasDumpOrBackup = state.status.files.dumpBytes > 0 || state.status.files.backupBytes > 0

                // Step 1: Connect ECU
                FlashStepRow(
                    stepNumber = 1,
                    title = "เชื่อมต่อ ECU",
                    done = connected,
                    current = state.nextBeaconStep == 1
                ) {
                    ActionBeaconBox(active = state.nextBeaconStep == 1) {
                        Button(
                            onClick = onConnectEcu,
                            enabled = !running && !state.busyConnect,
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MbColors.Violet,
                                contentColor = Color.White
                            ),
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .testTag("connect_ecu_button")
                        ) {
                            Text(
                                text = if (connected) "เชื่อมต่อแล้ว ✓" else "เชื่อมต่อกล่อง",
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 15.sp
                            )
                        }
                    }
                }

                // Step 2: Dump Flash
                FlashStepRow(
                    stepNumber = 2,
                    title = "ดูดไฟล์ Flash (สำรอง)",
                    done = hasDumpOrBackup,
                    current = false
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Button(
                            onClick = onStartDump,
                            enabled = !running && connected && !state.busyDump,
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MbColors.Surface2,
                                contentColor = MbColors.Text
                            ),
                            border = BorderStroke(1.dp, MbColors.Line),
                            modifier = Modifier
                                .weight(1f)
                                .heightIn(min = 48.dp)
                                .testTag("dump_bin_button")
                        ) {
                            Text("ดูดไฟล์ .BIN", fontWeight = FontWeight.SemiBold)
                        }
                        OutlinedButton(
                            onClick = { onSaveFile(SavedFileKind.DUMP) },
                            enabled = state.status.files.dumpBytes > 0,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MbColors.Line),
                            modifier = Modifier
                                .heightIn(min = 48.dp)
                                .testTag("save_dump_button")
                        ) {
                            Text("บันทึกไฟล์", color = MbColors.Text)
                        }
                    }
                }

                // Step 3: Pick .BIN
                FlashStepRow(
                    stepNumber = 3,
                    title = "เลือกไฟล์ที่จะแฟลช",
                    done = state.fileOk,
                    current = state.nextBeaconStep == 3
                ) {
                    ActionBeaconBox(active = state.nextBeaconStep == 3) {
                        Button(
                            onClick = onPickBinFile,
                            enabled = !running,
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MbColors.Surface2,
                                contentColor = MbColors.Text
                            ),
                            border = BorderStroke(1.dp, MbColors.Line),
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .testTag("pick_bin_button")
                        ) {
                            Text("เลือกไฟล์ .BIN", fontWeight = FontWeight.SemiBold)
                        }
                    }
                    if (state.mode == AppMode.DEMO && !running) {
                        Spacer(Modifier.height(8.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            OutlinedButton(
                                onClick = { onLoadSampleBin(false) },
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, MbColors.Cyan.copy(alpha = 0.4f)),
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("sample_good_bin_button")
                            ) {
                                Text("ไฟล์จำลอง 256KB", color = MbColors.Cyan, fontSize = 12.sp)
                            }
                            OutlinedButton(
                                onClick = { onLoadSampleBin(true) },
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, MbColors.Orange.copy(alpha = 0.5f)),
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("sample_bad_bin_button")
                            ) {
                                Text("ไฟล์ Sum เสีย", color = MbColors.Orange, fontSize = 12.sp)
                            }
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                    Text(state.fileNote, color = MbColors.Dim, fontSize = 13.sp)
                }

                // Step 4: Verify / Fix Checksum
                FlashStepRow(
                    stepNumber = 4,
                    title = "ตรวจเช็ก / ซ่อม Checksum",
                    done = state.sumOk,
                    current = state.nextBeaconStep == 4
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        ChecksumAlgo.entries.forEach { algo ->
                            val selected = state.checksumAlgo == algo
                            Surface(
                                color = if (selected) MbColors.Cyan.copy(alpha = 0.12f) else Color.Transparent,
                                shape = RoundedCornerShape(8.dp),
                                border = BorderStroke(1.dp, if (selected) MbColors.Cyan else MbColors.Line),
                                modifier = Modifier
                                    .weight(1f)
                                    .heightIn(min = 48.dp)
                                    .clickable(enabled = !running) { onSelectChecksumAlgo(algo) }
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Text(
                                        text = algo.label,
                                        color = if (selected) MbColors.Cyan else MbColors.Steel,
                                        fontFamily = JetBrainsMonoFamily,
                                        fontWeight = FontWeight.Bold,
                                        fontSize = 12.sp
                                    )
                                }
                            }
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                    ActionBeaconBox(active = state.nextBeaconStep == 4) {
                        OutlinedButton(
                            onClick = { onRunChecksum(true) },
                            enabled = !running && state.fileOk && !state.busyChecksum,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MbColors.Cyan),
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .testTag("checksum_fix_button")
                        ) {
                            Text("ตรวจเช็ก/ซ่อม Checksum", color = MbColors.Cyan, fontWeight = FontWeight.SemiBold)
                        }
                    }
                    if (state.checksumNote.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = state.checksumNote,
                            color = if (state.sumOk) MbColors.Cyan else MbColors.Warn,
                            fontSize = 13.sp
                        )
                    }
                    state.checksumReport?.let { rep ->
                        if (rep.sizeOk) {
                            val widthBytes = if (rep.algo == "SUM32") 4 else 2
                            val offsetHex = "0x%06X".format(rep.size - widthBytes)
                            val storedHex = if (widthBytes == 4) "0x%08X".format(rep.stored) else "0x%04X".format(rep.stored)
                            Spacer(Modifier.height(6.dp))
                            Text(
                                text = "Offset $offsetHex · Stored $storedHex · 16:${if (rep.valid16) "PASS" else "FAIL"} · 32:${if (rep.valid32) "PASS" else "FAIL"}",
                                color = MbColors.Steel,
                                fontFamily = JetBrainsMonoFamily,
                                fontSize = 11.sp
                            )
                        }
                    }
                }

                // Step 5: Flash to ECU (Press & Hold 900ms)
                FlashStepRow(
                    stepNumber = 5,
                    title = "แฟลชลงกล่อง",
                    done = false,
                    current = state.nextBeaconStep == 5
                ) {
                    val flashEnabled = !running && connected && state.fileOk && state.sumOk && !state.isCarBatteryCritical
                    ActionBeaconBox(active = state.nextBeaconStep == 5) {
                        HoldConfirmButton(
                            text = "กดค้างเพื่อแฟลชลงกล่อง",
                            enabled = flashEnabled,
                            holdDurationMs = 900L,
                            containerColor = MbColors.Violet,
                            contentColor = Color.White,
                            testTag = "flash_hold_button",
                            onHoldStart = onFlashHoldStart,
                            onConfirmed = { onStartFlash(false) },
                            onReleasedEarly = onHoldEarlyRelease
                        )
                    }
                    val note = when {
                        state.isCarBatteryCritical -> "แบตรถวิกฤต — ห้ามแฟลช"
                        state.sumOk -> "Checksum ผ่านแล้ว พร้อมแฟลช"
                        else -> ""
                    }
                    if (note.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = note,
                            color = if (state.isCarBatteryCritical) MbColors.Danger else MbColors.Dim,
                            fontSize = 13.sp
                        )
                    }
                }
            }

            // Active / Recent Tactile Progress Card
            AnimatedVisibility(visible = state.showJobCard) {
                val pct = if (state.otaRunning) state.otaPct else state.status.job.pct
                val msg = if (state.otaRunning) state.otaMessage else state.status.job.msg
                Column {
                    Spacer(Modifier.height(16.dp))
                    TactileProgressCard(
                        pct = pct,
                        message = msg,
                        isRunning = state.status.job.isRunning,
                        onAbort = onAbortJob
                    )
                }
            }

            // Expandable Recovery & Backup Foldout
            Spacer(Modifier.height(12.dp))
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .clickable { recoveryExpanded = !recoveryExpanded }
                    .testTag("recovery_foldout_toggle")
            ) {
                Icon(
                    imageVector = if (recoveryExpanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                    contentDescription = null,
                    tint = MbColors.Steel
                )
                Spacer(Modifier.width(6.dp))
                Text(
                    text = "โหมดกู้ชีพกล่อง & ไฟล์สำรอง",
                    color = MbColors.Steel,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium
                )
            }

            AnimatedVisibility(visible = recoveryExpanded) {
                val backupKb = (state.status.files.backupBytes / 1024L).toInt()
                val recEnabled = !state.isAnyJobRunning && state.status.link.ecu && state.status.files.backupBytes > 0L && !state.isCarBatteryCritical
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = if (backupKb > 0) {
                            "พบ /backup_orig.bin ($backupKb KB) — Recovery เขียนกลับด้วยบล็อก 64 ไบต์ (Safe-Speed)"
                        } else {
                            "ยังไม่มีไฟล์สำรอง — ดูดไฟล์จากกล่องก่อนแฟลชครั้งแรก"
                        },
                        color = MbColors.Dim,
                        fontSize = 13.sp
                    )
                    HoldConfirmButton(
                        text = "กดค้างเพื่อกู้ชีพกล่อง",
                        enabled = recEnabled,
                        holdDurationMs = 1200L,
                        containerColor = MbColors.Surface2,
                        borderColor = MbColors.Line,
                        contentColor = MbColors.Text,
                        testTag = "recovery_hold_button",
                        onHoldStart = onFlashHoldStart,
                        onConfirmed = { onStartFlash(true) },
                        onReleasedEarly = onHoldEarlyRelease
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        OutlinedButton(
                            onClick = { onSaveFile(SavedFileKind.BACKUP) },
                            enabled = state.status.files.backupBytes > 0L,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MbColors.Line),
                            modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                        ) {
                            Text("บันทึกไฟล์เดิม", color = MbColors.Text, fontSize = 13.sp)
                        }
                        OutlinedButton(
                            onClick = { onSaveFile(SavedFileKind.UPLOAD) },
                            enabled = state.status.files.uploadBytes > 0L,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MbColors.Line),
                            modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                        ) {
                            Text("บันทึกไฟล์ที่ซ่อมแล้ว", color = MbColors.Text, fontSize = 13.sp)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun MbCard(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    Surface(
        color = MbColors.Surface,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, MbColors.Line),
        modifier = modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 20.dp)) {
            content()
        }
    }
}

@Composable
private fun SensorTile(
    label: String,
    value: String?,
    unit: String,
    stale: Boolean,
    modifier: Modifier = Modifier,
    accentDanger: Boolean = false
) {
    Surface(
        color = MbColors.Surface2,
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, if (accentDanger && !stale) MbColors.Danger.copy(alpha = 0.6f) else Color.Transparent),
        modifier = modifier
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Text(
                text = label,
                color = MbColors.Steel,
                fontSize = 12.sp,
                letterSpacing = 0.8.sp
            )
            Spacer(Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    text = if (stale || value == null) "—" else value,
                    color = if (accentDanger && !stale) MbColors.Danger else MbColors.Text,
                    fontFamily = JetBrainsMonoFamily,
                    fontWeight = FontWeight.Bold,
                    fontSize = 24.sp,
                    modifier = Modifier.alpha(if (stale || value == null) 0.35f else 1f)
                )
                Spacer(Modifier.width(4.dp))
                Text(
                    text = unit,
                    color = MbColors.Dim,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(bottom = 3.dp)
                )
            }
        }
    }
}

@Composable
private fun FlashStepRow(
    stepNumber: Int,
    title: String,
    done: Boolean,
    current: Boolean,
    content: @Composable () -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.Top
    ) {
        val badgeBg = if (done) MbColors.Cyan else Color.Transparent
        val badgeBorder = when {
            done -> MbColors.Cyan
            current -> MbColors.Orange
            else -> MbColors.Line
        }
        val badgeText = when {
            done -> Color(0xFF04141A)
            current -> MbColors.Orange
            else -> MbColors.Steel
        }

        Surface(
            color = badgeBg,
            shape = CircleShape,
            border = BorderStroke(1.dp, badgeBorder),
            modifier = Modifier.size(32.dp)
        ) {
            Box(contentAlignment = Alignment.Center) {
                Text(
                    text = stepNumber.toString(),
                    color = badgeText,
                    fontFamily = JetBrainsMonoFamily,
                    fontWeight = FontWeight.Bold,
                    fontSize = 13.sp
                )
            }
        }

        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                color = MbColors.Text,
                fontWeight = FontWeight.SemiBold,
                fontSize = 16.sp
            )
            Spacer(Modifier.height(8.dp))
            content()
        }
    }
}
