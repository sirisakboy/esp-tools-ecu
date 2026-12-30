package com.motorboy.ecu.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.R
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.TelemetryConfig
import com.motorboy.ecu.model.TelemetrySensor
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors
import kotlin.math.roundToInt

private enum class TileSeverity { NORMAL, WARN, CRIT }

private data class SensorDisplayData(
    val label: String,
    val value: String?,
    val unit: String,
    val fraction: Float,
    val warnMarker: Float? = null,
    val severity: TileSeverity = TileSeverity.NORMAL,
    val badgeText: String? = null
)

@Composable
fun RpmTelemetryCard(
    live: LiveTelemetry,
    ecuConnected: Boolean,
    stale: Boolean,
    config: TelemetryConfig,
    onOpenCustomize: () -> Unit
) {
    val rpmValue = if (!stale) live.rpm else null
    val isCrit = rpmValue != null && rpmValue >= config.rpmMax
    val isWarn = rpmValue != null && rpmValue >= config.rpmWarn

    val rpmColor = when {
        stale || rpmValue == null -> MbColors.Text
        isCrit -> MbColors.Danger
        isWarn -> MbColors.Warn
        else -> MbColors.Text
    }

    Surface(
        color = MbColors.Surface,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(
            1.dp,
            when {
                isCrit -> MbColors.Danger.copy(alpha = 0.7f)
                isWarn -> MbColors.Warn.copy(alpha = 0.6f)
                else -> MbColors.Line
            }
        ),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 18.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.Bottom,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = rpmValue?.roundToInt()?.toString() ?: "—",
                        color = rpmColor,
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
                    if (isWarn && !stale) {
                        Surface(
                            color = (if (isCrit) MbColors.Danger else MbColors.Warn).copy(alpha = 0.16f),
                            shape = RoundedCornerShape(6.dp),
                            border = BorderStroke(1.dp, if (isCrit) MbColors.Danger else MbColors.Warn),
                            modifier = Modifier.padding(bottom = 6.dp)
                        ) {
                            Text(
                                text = if (isCrit) "LIMIT" else "REDLINE",
                                color = if (isCrit) MbColors.Danger else MbColors.Warn,
                                fontFamily = JetBrainsMonoFamily,
                                fontWeight = FontWeight.Bold,
                                fontSize = 10.sp,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }
                }

                IconButton(
                    onClick = onOpenCustomize,
                    modifier = Modifier.testTag("telemetry_customize_button")
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Tune,
                        contentDescription = stringResource(R.string.cd_customize_telemetry),
                        tint = MbColors.Cyan
                    )
                }
            }

            Spacer(Modifier.height(10.dp))

            RpmGaugeBar(
                rpm = rpmValue,
                rpmMax = config.rpmMax,
                rpmWarn = config.rpmWarn,
                stale = stale
            )

            Spacer(Modifier.height(12.dp))

            KLineHeartbeatCanvas(
                ecuNowMs = live.nowMs,
                latestBeats = live.beats,
                connected = ecuConnected && !stale,
                rttMs = live.rttMs,
                ageMs = live.ageMs
            )
        }
    }
}

@Composable
private fun RpmGaugeBar(
    rpm: Float?,
    rpmMax: Int,
    rpmWarn: Int,
    stale: Boolean
) {
    val safeMax = rpmMax.coerceAtLeast(1000).toFloat()
    val rawFraction = if (stale || rpm == null) 0f else (rpm / safeMax).coerceIn(0f, 1f)
    val animatedFraction by animateFloatAsState(
        targetValue = rawFraction,
        animationSpec = tween(durationMillis = 160),
        label = "rpm_gauge_fill"
    )
    val warnFraction = (rpmWarn.toFloat() / safeMax).coerceIn(0.1f, 1f)
    val fillColor = when {
        stale || rpm == null -> MbColors.Dim
        rpm >= rpmMax -> MbColors.Danger
        rpm >= rpmWarn -> MbColors.Warn
        else -> MbColors.Cyan
    }

    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(10.dp)
        ) {
            val radius = CornerRadius(5.dp.toPx(), 5.dp.toPx())
            // Track
            drawRoundRect(
                color = MbColors.Surface2,
                topLeft = Offset.Zero,
                size = size,
                cornerRadius = radius
            )
            // Redline zone highlight on track
            val warnX = size.width * warnFraction
            drawRoundRect(
                color = MbColors.Danger.copy(alpha = 0.16f),
                topLeft = Offset(warnX, 0f),
                size = Size((size.width - warnX).coerceAtLeast(0f), size.height),
                cornerRadius = radius
            )
            // Active fill
            if (animatedFraction > 0.005f) {
                drawRoundRect(
                    color = fillColor,
                    topLeft = Offset.Zero,
                    size = Size(size.width * animatedFraction, size.height),
                    cornerRadius = radius
                )
            }
            // Warn threshold tick
            drawLine(
                color = MbColors.Orange,
                start = Offset(warnX, 0f),
                end = Offset(warnX, size.height),
                strokeWidth = 2.dp.toPx()
            )
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text(
                text = "0",
                color = MbColors.Dim,
                fontFamily = JetBrainsMonoFamily,
                fontSize = 10.sp
            )
            Text(
                text = "WARN ${formatRpmK(rpmWarn)}",
                color = MbColors.Orange,
                fontFamily = JetBrainsMonoFamily,
                fontSize = 10.sp
            )
            Text(
                text = "MAX ${formatRpmK(rpmMax)}",
                color = MbColors.Steel,
                fontFamily = JetBrainsMonoFamily,
                fontSize = 10.sp
            )
        }
    }
}

private fun formatRpmK(rpm: Int): String {
    return if (rpm % 1000 == 0) "${rpm / 1000}k" else "${"%.1f".format(rpm / 1000f)}k"
}

@Composable
fun TelemetrySensorsCard(
    live: LiveTelemetry,
    stale: Boolean,
    config: TelemetryConfig,
    onOpenCustomize: () -> Unit
) {
    Surface(
        color = MbColors.Surface,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, MbColors.Line),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = "เซ็นเซอร์สด",
                        color = MbColors.Text,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                    Surface(
                        color = MbColors.Surface2,
                        shape = RoundedCornerShape(999.dp),
                        border = BorderStroke(1.dp, MbColors.Line)
                    ) {
                        Text(
                            text = "${config.visibleSensors.size}/${TelemetrySensor.entries.size}",
                            color = MbColors.Steel,
                            fontFamily = JetBrainsMonoFamily,
                            fontSize = 11.sp,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp)
                        )
                    }
                }

                Surface(
                    color = MbColors.Surface2,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MbColors.Line),
                    modifier = Modifier
                        .heightIn(min = 48.dp)
                        .clickable { onOpenCustomize() }
                        .testTag("sensor_grid_customize_button")
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.padding(horizontal = 12.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Tune,
                            contentDescription = null,
                            tint = MbColors.Cyan,
                            modifier = Modifier.size(16.dp)
                        )
                        Text(
                            text = "ปรับแต่ง",
                            color = MbColors.Text,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Medium
                        )
                    }
                }
            }

            Spacer(Modifier.height(10.dp))

            val rows = config.visibleSensors.chunked(2)
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                rows.forEach { pair ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        pair.forEach { sensor ->
                            val display = evaluateSensorDisplay(sensor, live, stale, config)
                            SensorGaugeTile(
                                data = display,
                                stale = stale,
                                modifier = Modifier
                                    .weight(1f)
                                    .testTag("sensor_tile_${sensor.key}")
                            )
                        }
                        if (pair.size == 1) {
                            Spacer(Modifier.weight(1f))
                        }
                    }
                }
            }
        }
    }
}

private fun evaluateSensorDisplay(
    sensor: TelemetrySensor,
    live: LiveTelemetry,
    stale: Boolean,
    config: TelemetryConfig
): SensorDisplayData {
    return when (sensor) {
        TelemetrySensor.TPS -> {
            val v = live.tps
            val frac = if (v == null || stale) 0f else (v / config.tpsMax.toFloat()).coerceIn(0f, 1f)
            val sev = if (v != null && !stale && v > config.tpsMax) TileSeverity.WARN else TileSeverity.NORMAL
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { "%.1f".format(it) },
                unit = sensor.unit,
                fraction = frac,
                severity = sev
            )
        }
        TelemetrySensor.BAT -> {
            val v = live.bat
            val span = (config.batMaxV - config.batMinV).coerceAtLeast(1f)
            val frac = if (v == null || stale) 0f else ((v - config.batMinV) / span).coerceIn(0f, 1f)
            val warnMarker = ((config.batWarnV - config.batMinV) / span).coerceIn(0f, 1f)
            val sev = when {
                v == null || stale -> TileSeverity.NORMAL
                v <= config.batCritV -> TileSeverity.CRIT
                v <= config.batWarnV -> TileSeverity.WARN
                else -> TileSeverity.NORMAL
            }
            val badge = when (sev) {
                TileSeverity.CRIT -> "CRIT"
                TileSeverity.WARN -> "LOW"
                TileSeverity.NORMAL -> null
            }
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { "%.1f".format(it) },
                unit = sensor.unit,
                fraction = frac,
                warnMarker = warnMarker,
                severity = sev,
                badgeText = badge
            )
        }
        TelemetrySensor.ECT -> {
            val v = live.ect
            val max = config.ectMax.toFloat().coerceAtLeast(60f)
            val frac = if (v == null || stale) 0f else (v / max).coerceIn(0f, 1f)
            val warnMarker = (config.ectWarnC / max).coerceIn(0f, 1f)
            val sev = when {
                v == null || stale -> TileSeverity.NORMAL
                v >= config.ectMax -> TileSeverity.CRIT
                v >= config.ectWarnC -> TileSeverity.WARN
                else -> TileSeverity.NORMAL
            }
            val badge = when (sev) {
                TileSeverity.CRIT -> "OVER"
                TileSeverity.WARN -> "HOT"
                TileSeverity.NORMAL -> null
            }
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { it.roundToInt().toString() },
                unit = sensor.unit,
                fraction = frac,
                warnMarker = warnMarker,
                severity = sev,
                badgeText = badge
            )
        }
        TelemetrySensor.O2 -> {
            val v = live.o2
            val frac = if (v == null || stale) 0f else (v / config.o2MaxV).coerceIn(0f, 1f)
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { "%.2f".format(it) },
                unit = sensor.unit,
                fraction = frac
            )
        }
        TelemetrySensor.IGN -> {
            val v = live.ign
            val frac = if (v == null || stale) 0f else ((v + 10f) / 60f).coerceIn(0f, 1f)
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { "%.1f".format(it) },
                unit = sensor.unit,
                fraction = frac
            )
        }
        TelemetrySensor.INJ -> {
            val v = live.inj
            val frac = if (v == null || stale) 0f else (v / config.injMaxMs).coerceIn(0f, 1f)
            val sev = if (v != null && !stale && v >= config.injMaxMs * 0.9f) TileSeverity.WARN else TileSeverity.NORMAL
            SensorDisplayData(
                label = sensor.label,
                value = v?.let { "%.2f".format(it) },
                unit = sensor.unit,
                fraction = frac,
                severity = sev,
                badgeText = if (sev == TileSeverity.WARN) "HIGH" else null
            )
        }
        TelemetrySensor.RTT -> {
            val v = if (stale) null else live.rttMs
            val frac = if (v == null) 0f else (v / 200f).coerceIn(0f, 1f)
            val sev = if (v != null && v >= 120) TileSeverity.WARN else TileSeverity.NORMAL
            SensorDisplayData(
                label = sensor.label,
                value = v?.toString(),
                unit = sensor.unit,
                fraction = frac,
                severity = sev,
                badgeText = if (sev == TileSeverity.WARN) "SLOW" else null
            )
        }
    }
}

@Composable
private fun SensorGaugeTile(
    data: SensorDisplayData,
    stale: Boolean,
    modifier: Modifier = Modifier
) {
    val accent = when (data.severity) {
        TileSeverity.CRIT -> MbColors.Danger
        TileSeverity.WARN -> MbColors.Warn
        TileSeverity.NORMAL -> MbColors.Cyan
    }
    val borderColor = when (data.severity) {
        TileSeverity.CRIT -> MbColors.Danger.copy(alpha = 0.65f)
        TileSeverity.WARN -> MbColors.Warn.copy(alpha = 0.55f)
        TileSeverity.NORMAL -> Color.Transparent
    }
    val valueColor = when (data.severity) {
        TileSeverity.CRIT -> MbColors.Danger
        TileSeverity.WARN -> MbColors.Warn
        TileSeverity.NORMAL -> MbColors.Text
    }
    val animFrac by animateFloatAsState(
        targetValue = data.fraction,
        animationSpec = tween(durationMillis = 160),
        label = "sensor_bar_${data.label}"
    )

    Surface(
        color = MbColors.Surface2,
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, borderColor),
        modifier = modifier
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = data.label,
                    color = MbColors.Steel,
                    fontSize = 12.sp,
                    letterSpacing = 0.8.sp
                )
                if (data.badgeText != null && !stale) {
                    Text(
                        text = data.badgeText,
                        color = accent,
                        fontFamily = JetBrainsMonoFamily,
                        fontWeight = FontWeight.Bold,
                        fontSize = 10.sp
                    )
                }
            }
            Spacer(Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    text = if (stale || data.value == null) "—" else data.value,
                    color = if (stale || data.value == null) MbColors.Text else valueColor,
                    fontFamily = JetBrainsMonoFamily,
                    fontWeight = FontWeight.Bold,
                    fontSize = 24.sp,
                    modifier = Modifier.alpha(if (stale || data.value == null) 0.35f else 1f)
                )
                Spacer(Modifier.width(4.dp))
                Text(
                    text = data.unit,
                    color = MbColors.Dim,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(bottom = 3.dp)
                )
            }
            Spacer(Modifier.height(8.dp))
            Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(4.dp)
            ) {
                val r = CornerRadius(2.dp.toPx(), 2.dp.toPx())
                drawRoundRect(
                    color = MbColors.Bg,
                    topLeft = Offset.Zero,
                    size = size,
                    cornerRadius = r
                )
                if (animFrac > 0.005f) {
                    drawRoundRect(
                        color = accent.copy(alpha = 0.85f),
                        topLeft = Offset.Zero,
                        size = Size(size.width * animFrac, size.height),
                        cornerRadius = r
                    )
                }
                data.warnMarker?.let { m ->
                    val x = size.width * m.coerceIn(0f, 1f)
                    drawLine(
                        color = MbColors.Orange,
                        start = Offset(x, -1.dp.toPx()),
                        end = Offset(x, size.height + 1.dp.toPx()),
                        strokeWidth = 1.5.dp.toPx()
                    )
                }
            }
        }
    }
}
