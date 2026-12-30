package com.motorboy.ecu.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.RadioButtonUnchecked
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.model.TelemetryConfig
import com.motorboy.ecu.model.TelemetrySensor
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors
import kotlin.math.roundToInt

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TelemetryCustomizeSheet(
    config: TelemetryConfig,
    onUpdateConfig: (TelemetryConfig) -> Unit,
    onResetDefaults: () -> Unit,
    onDismiss: () -> Unit
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scroll = rememberScrollState()
    var lastSensorWarning by remember { mutableStateOf(false) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = MbColors.Surface,
        contentColor = MbColors.Text
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .widthIn(max = 600.dp)
                .align(Alignment.CenterHorizontally)
                .navigationBarsPadding()
                .padding(horizontal = 16.dp)
                .padding(bottom = 20.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "ปรับแต่งเกจและเซ็นเซอร์",
                        color = MbColors.Text,
                        fontSize = 20.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = "ตั้งขีดจำกัดเกจ เกณฑ์แจ้งเตือน และพารามิเตอร์ที่แสดง",
                        color = MbColors.Steel,
                        fontSize = 12.sp
                    )
                }
                IconButton(
                    onClick = onDismiss,
                    modifier = Modifier.testTag("telemetry_sheet_close")
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "ปิดหน้าต่างปรับแต่ง",
                        tint = MbColors.Steel
                    )
                }
            }

            Spacer(Modifier.height(10.dp))
            HorizontalDivider(color = MbColors.Line)

            Column(
                modifier = Modifier
                    .weight(1f, fill = false)
                    .verticalScroll(scroll)
                    .padding(vertical = 14.dp),
                verticalArrangement = Arrangement.spacedBy(18.dp)
            ) {
                // 1. Gauge Limits
                SectionHeader(
                    icon = Icons.Rounded.Speed,
                    title = "ขีดจำกัดเกจวัด (Gauge Limits)",
                    tint = MbColors.Cyan
                )

                Surface(
                    color = MbColors.Surface2,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MbColors.Line)
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp)
                    ) {
                        SliderControl(
                            label = "RPM สูงสุดบนเกจ",
                            valueText = "${config.rpmMax} RPM",
                            value = config.rpmMax.toFloat(),
                            range = 6000f..18000f,
                            steps = 23,
                            accent = MbColors.Cyan,
                            testTag = "slider_rpm_max",
                            onValueChange = { raw ->
                                val snapped = ((raw / 500f).roundToInt() * 500).coerceIn(6000, 18000)
                                onUpdateConfig(config.copy(rpmMax = snapped))
                            }
                        )

                        SliderControl(
                            label = "TPS คันเร่งสูงสุด",
                            valueText = "${config.tpsMax} %",
                            value = config.tpsMax.toFloat(),
                            range = 50f..100f,
                            steps = 9,
                            accent = MbColors.Cyan,
                            testTag = "slider_tps_max",
                            onValueChange = { raw ->
                                val snapped = ((raw / 5f).roundToInt() * 5).coerceIn(50, 100)
                                onUpdateConfig(config.copy(tpsMax = snapped))
                            }
                        )

                        SliderControl(
                            label = "ECT อุณหภูมิสูงสุด",
                            valueText = "${config.ectMax} °C",
                            value = config.ectMax.toFloat(),
                            range = 100f..150f,
                            steps = 9,
                            accent = MbColors.Cyan,
                            testTag = "slider_ect_max",
                            onValueChange = { raw ->
                                val snapped = ((raw / 5f).roundToInt() * 5).coerceIn(100, 150)
                                onUpdateConfig(config.copy(ectMax = snapped))
                            }
                        )

                        HorizontalDivider(color = MbColors.Line.copy(alpha = 0.6f))

                        StepperRow(
                            label = "ช่วงแบตต่ำสุด (BAT Min)",
                            valueText = "${"%.1f".format(config.batMinV)} V",
                            accent = MbColors.Cyan,
                            decTag = "btn_bat_min_dec",
                            incTag = "btn_bat_min_inc",
                            onDec = { onUpdateConfig(config.copy(batMinV = ((config.batMinV - 0.5f) * 10f).roundToInt() / 10f)) },
                            onInc = { onUpdateConfig(config.copy(batMinV = ((config.batMinV + 0.5f) * 10f).roundToInt() / 10f)) }
                        )

                        StepperRow(
                            label = "ช่วงแบตสูงสุด (BAT Max)",
                            valueText = "${"%.1f".format(config.batMaxV)} V",
                            accent = MbColors.Cyan,
                            decTag = "btn_bat_max_dec",
                            incTag = "btn_bat_max_inc",
                            onDec = { onUpdateConfig(config.copy(batMaxV = ((config.batMaxV - 0.5f) * 10f).roundToInt() / 10f)) },
                            onInc = { onUpdateConfig(config.copy(batMaxV = ((config.batMaxV + 0.5f) * 10f).roundToInt() / 10f)) }
                        )

                        StepperRow(
                            label = "หัวฉีดสูงสุด (INJ Max)",
                            valueText = "${"%.0f".format(config.injMaxMs)} ms",
                            accent = MbColors.Cyan,
                            decTag = "btn_inj_max_dec",
                            incTag = "btn_inj_max_inc",
                            onDec = { onUpdateConfig(config.copy(injMaxMs = (config.injMaxMs - 2f).coerceAtLeast(10f))) },
                            onInc = { onUpdateConfig(config.copy(injMaxMs = (config.injMaxMs + 2f).coerceAtMost(30f))) }
                        )

                        // O2 scale preset (Narrowband 1.2V vs Wideband 5.0V)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(
                                text = "สเกล O2 Sensor",
                                color = MbColors.Text,
                                fontSize = 13.sp,
                                modifier = Modifier.weight(1f)
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                listOf(1.2f to "1.2V", 5.0f to "5.0V").forEach { (limit, lbl) ->
                                    val selected = kotlin.math.abs(config.o2MaxV - limit) < 0.2f
                                    Surface(
                                        color = if (selected) MbColors.Cyan.copy(alpha = 0.14f) else MbColors.Surface,
                                        shape = RoundedCornerShape(8.dp),
                                        border = BorderStroke(1.dp, if (selected) MbColors.Cyan else MbColors.Line),
                                        modifier = Modifier
                                            .heightIn(min = 48.dp)
                                            .clickable { onUpdateConfig(config.copy(o2MaxV = limit)) }
                                            .testTag("o2_scale_${lbl.lowercase()}")
                                    ) {
                                        Box(
                                            contentAlignment = Alignment.Center,
                                            modifier = Modifier.padding(horizontal = 14.dp)
                                        ) {
                                            Text(
                                                text = lbl,
                                                color = if (selected) MbColors.Cyan else MbColors.Steel,
                                                fontFamily = JetBrainsMonoFamily,
                                                fontWeight = FontWeight.Bold,
                                                fontSize = 12.sp
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // 2. Warning Thresholds
                SectionHeader(
                    icon = Icons.Rounded.WarningAmber,
                    title = "เกณฑ์แจ้งเตือน (Warning Thresholds)",
                    tint = MbColors.Orange
                )

                Surface(
                    color = MbColors.Surface2,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MbColors.Line)
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp)
                    ) {
                        val rpmWarnSteps = ((config.rpmMax - 3000) / 250 - 1).coerceAtLeast(0)
                        SliderControl(
                            label = "เตือนรอบเครื่อง (Redline)",
                            valueText = "${config.rpmWarn} RPM",
                            value = config.rpmWarn.toFloat().coerceAtMost(config.rpmMax.toFloat()),
                            range = 3000f..config.rpmMax.toFloat(),
                            steps = rpmWarnSteps,
                            accent = MbColors.Orange,
                            testTag = "slider_rpm_warn",
                            onValueChange = { raw ->
                                val snapped = ((raw / 250f).roundToInt() * 250).coerceIn(3000, config.rpmMax)
                                onUpdateConfig(config.copy(rpmWarn = snapped))
                            }
                        )

                        val ectWarnSteps = ((config.ectMax - 75) - 1).coerceAtLeast(0)
                        SliderControl(
                            label = "เตือนความร้อน (ECT Warn)",
                            valueText = "${config.ectWarnC.roundToInt()} °C",
                            value = config.ectWarnC.coerceIn(75f, config.ectMax.toFloat()),
                            range = 75f..config.ectMax.toFloat(),
                            steps = ectWarnSteps,
                            accent = MbColors.Warn,
                            testTag = "slider_ect_warn",
                            onValueChange = { raw ->
                                onUpdateConfig(config.copy(ectWarnC = raw.roundToInt().toFloat()))
                            }
                        )

                        HorizontalDivider(color = MbColors.Line.copy(alpha = 0.6f))

                        StepperRow(
                            label = "เตือนแบตเริ่มต่ำ (BAT Warn ≤)",
                            valueText = "${"%.1f".format(config.batWarnV)} V",
                            accent = MbColors.Warn,
                            decTag = "btn_bat_warn_dec",
                            incTag = "btn_bat_warn_inc",
                            onDec = { onUpdateConfig(config.copy(batWarnV = ((config.batWarnV - 0.1f) * 10f).roundToInt() / 10f)) },
                            onInc = { onUpdateConfig(config.copy(batWarnV = ((config.batWarnV + 0.1f) * 10f).roundToInt() / 10f)) }
                        )

                        StepperRow(
                            label = "แบตวิกฤตล็อกแฟลช (Crit ≤)",
                            valueText = "${"%.1f".format(config.batCritV)} V",
                            accent = MbColors.Danger,
                            decTag = "btn_bat_crit_dec",
                            incTag = "btn_bat_crit_inc",
                            onDec = { onUpdateConfig(config.copy(batCritV = (((config.batCritV - 0.1f) * 10f).roundToInt() / 10f).coerceAtLeast(11.5f))) },
                            onInc = { onUpdateConfig(config.copy(batCritV = ((config.batCritV + 0.1f) * 10f).roundToInt() / 10f)) }
                        )
                    }
                }

                // 3. Sensor Parameters Selection & Ordering
                SectionHeader(
                    icon = Icons.Rounded.Tune,
                    title = "พารามิเตอร์ที่แสดง (${config.visibleSensors.size}/${TelemetrySensor.entries.size})",
                    tint = MbColors.Violet
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedButton(
                        onClick = {
                            lastSensorWarning = false
                            onUpdateConfig(config.copy(visibleSensors = TelemetrySensor.entries))
                        },
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, MbColors.Line),
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = 48.dp)
                            .testTag("sensors_select_all_button")
                    ) {
                        Text("แสดงทั้งหมด (7)", color = MbColors.Text, fontSize = 12.sp)
                    }
                    OutlinedButton(
                        onClick = {
                            lastSensorWarning = false
                            onUpdateConfig(config.copy(visibleSensors = TelemetrySensor.defaultVisible))
                        },
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, MbColors.Line),
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = 48.dp)
                            .testTag("sensors_default_button")
                    ) {
                        Text("ชุดมาตรฐาน (6)", color = MbColors.Steel, fontSize = 12.sp)
                    }
                }

                if (lastSensorWarning) {
                    Text(
                        text = "ต้องเลือกแสดงพารามิเตอร์อย่างน้อย 1 รายการ",
                        color = MbColors.Warn,
                        fontSize = 12.sp
                    )
                }

                val orderedSensors = remember(config.visibleSensors) {
                    config.visibleSensors + TelemetrySensor.entries.filter { it !in config.visibleSensors }
                }

                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    orderedSensors.forEach { sensor ->
                        val selectedIndex = config.visibleSensors.indexOf(sensor)
                        val selected = selectedIndex >= 0
                        Surface(
                            color = if (selected) MbColors.Surface2 else MbColors.Bg,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(
                                1.dp,
                                if (selected) MbColors.Violet.copy(alpha = 0.65f) else MbColors.Line
                            ),
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .clickable {
                                    if (selected) {
                                        if (config.visibleSensors.size <= 1) {
                                            lastSensorWarning = true
                                        } else {
                                            lastSensorWarning = false
                                            onUpdateConfig(
                                                config.copy(visibleSensors = config.visibleSensors - sensor)
                                            )
                                        }
                                    } else {
                                        lastSensorWarning = false
                                        onUpdateConfig(
                                            config.copy(visibleSensors = config.visibleSensors + sensor)
                                        )
                                    }
                                }
                                .testTag("sensor_toggle_${sensor.key}")
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Icon(
                                    imageVector = if (selected) Icons.Rounded.CheckCircle else Icons.Rounded.RadioButtonUnchecked,
                                    contentDescription = if (selected) "แสดง ${sensor.label}" else "ซ่อน ${sensor.label}",
                                    tint = if (selected) MbColors.Violet else MbColors.Dim,
                                    modifier = Modifier.size(20.dp)
                                )
                                Spacer(Modifier.width(10.dp))
                                Column(modifier = Modifier.weight(1f)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                                    ) {
                                        Text(
                                            text = sensor.label,
                                            color = if (selected) MbColors.Text else MbColors.Steel,
                                            fontFamily = JetBrainsMonoFamily,
                                            fontWeight = FontWeight.Bold,
                                            fontSize = 14.sp
                                        )
                                        Text(
                                            text = sensor.unit,
                                            color = MbColors.Dim,
                                            fontFamily = JetBrainsMonoFamily,
                                            fontSize = 11.sp
                                        )
                                    }
                                    Text(
                                        text = sensor.fullName,
                                        color = if (selected) MbColors.Steel else MbColors.Dim,
                                        fontSize = 12.sp
                                    )
                                }

                                if (selected && config.visibleSensors.size > 1) {
                                    IconButton(
                                        onClick = {
                                            if (selectedIndex > 0) {
                                                val mutable = config.visibleSensors.toMutableList()
                                                val item = mutable.removeAt(selectedIndex)
                                                mutable.add(selectedIndex - 1, item)
                                                onUpdateConfig(config.copy(visibleSensors = mutable))
                                            }
                                        },
                                        enabled = selectedIndex > 0,
                                        modifier = Modifier.testTag("sensor_up_${sensor.key}")
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.ArrowUpward,
                                            contentDescription = "เลื่อน ${sensor.label} ขึ้น",
                                            tint = if (selectedIndex > 0) MbColors.Steel else MbColors.Line,
                                            modifier = Modifier.size(18.dp)
                                        )
                                    }
                                    IconButton(
                                        onClick = {
                                            if (selectedIndex < config.visibleSensors.lastIndex) {
                                                val mutable = config.visibleSensors.toMutableList()
                                                val item = mutable.removeAt(selectedIndex)
                                                mutable.add(selectedIndex + 1, item)
                                                onUpdateConfig(config.copy(visibleSensors = mutable))
                                            }
                                        },
                                        enabled = selectedIndex < config.visibleSensors.lastIndex,
                                        modifier = Modifier.testTag("sensor_down_${sensor.key}")
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.ArrowDownward,
                                            contentDescription = "เลื่อน ${sensor.label} ลง",
                                            tint = if (selectedIndex < config.visibleSensors.lastIndex) MbColors.Steel else MbColors.Line,
                                            modifier = Modifier.size(18.dp)
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            HorizontalDivider(color = MbColors.Line)
            Spacer(Modifier.height(12.dp))

            // Footer Buttons
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                OutlinedButton(
                    onClick = {
                        lastSensorWarning = false
                        onResetDefaults()
                    },
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MbColors.Line),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("telemetry_reset_button")
                ) {
                    Icon(
                        imageVector = Icons.Rounded.RestartAlt,
                        contentDescription = null,
                        tint = MbColors.Steel,
                        modifier = Modifier.size(18.dp)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text("รีเซ็ตค่าเริ่มต้น", color = MbColors.Text, fontSize = 13.sp)
                }

                Button(
                    onClick = onDismiss,
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MbColors.Violet,
                        contentColor = Color.White
                    ),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("telemetry_done_button")
                ) {
                    Text("เสร็จสิ้น", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(
    icon: ImageVector,
    title: String,
    tint: Color
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = tint,
            modifier = Modifier.size(18.dp)
        )
        Text(
            text = title,
            color = MbColors.Text,
            fontSize = 14.sp,
            fontWeight = FontWeight.SemiBold
        )
    }
}

@Composable
private fun SliderControl(
    label: String,
    valueText: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    steps: Int,
    accent: Color,
    testTag: String,
    onValueChange: (Float) -> Unit
) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(text = label, color = MbColors.Text, fontSize = 13.sp)
            Text(
                text = valueText,
                color = accent,
                fontFamily = JetBrainsMonoFamily,
                fontWeight = FontWeight.Bold,
                fontSize = 13.sp
            )
        }
        Slider(
            value = value.coerceIn(range.start, range.endInclusive),
            onValueChange = onValueChange,
            valueRange = range,
            steps = steps,
            colors = SliderDefaults.colors(
                thumbColor = accent,
                activeTrackColor = accent,
                inactiveTrackColor = MbColors.Line
            ),
            modifier = Modifier
                .fillMaxWidth()
                .testTag(testTag)
        )
    }
}

@Composable
private fun StepperRow(
    label: String,
    valueText: String,
    accent: Color,
    decTag: String,
    incTag: String,
    onDec: () -> Unit,
    onInc: () -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(
            text = label,
            color = MbColors.Text,
            fontSize = 13.sp,
            modifier = Modifier.weight(1f)
        )
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            IconButton(
                onClick = onDec,
                modifier = Modifier.testTag(decTag)
            ) {
                Icon(
                    imageVector = Icons.Rounded.Remove,
                    contentDescription = "ลด $label",
                    tint = MbColors.Steel
                )
            }
            Text(
                text = valueText,
                color = accent,
                fontFamily = JetBrainsMonoFamily,
                fontWeight = FontWeight.Bold,
                fontSize = 13.sp
            )
            IconButton(
                onClick = onInc,
                modifier = Modifier.testTag(incTag)
            ) {
                Icon(
                    imageVector = Icons.Rounded.Add,
                    contentDescription = "เพิ่ม $label",
                    tint = accent
                )
            }
        }
    }
}
