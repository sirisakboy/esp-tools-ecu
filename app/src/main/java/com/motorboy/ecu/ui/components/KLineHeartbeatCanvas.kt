package com.motorboy.ecu.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.model.HeartbeatBeat
import com.motorboy.ecu.ui.theme.MbColors
import kotlin.math.PI
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

private data class PulseShape(val tLocalMs: Double, val rttMs: Int)

/**
 * K-Line Heartbeat waveform (AI Signature #1):
 * Driven by REAL ECU response timestamps & RTT from ESP8266.
 *  - Silent ECU -> perfectly flat steel grey line
 *  - Fast ECU (<= 150ms) -> tall cyan spikes
 *  - Slow ECU (> 150ms)  -> shorter violet spikes
 */
@Composable
fun KLineHeartbeatCanvas(
    ecuNowMs: Long,
    latestBeats: List<HeartbeatBeat>,
    connected: Boolean,
    rttMs: Int,
    ageMs: Long,
    modifier: Modifier = Modifier
) {
    val shapes = remember { mutableStateListOf<PulseShape>() }
    val path = remember { Path() }
    var timeOffsetMs by remember { mutableStateOf<Double?>(null) }
    var lastBeatLocalMs by remember { mutableDoubleStateOf(0.0) }
    var lastShapeLocalMs by remember { mutableDoubleStateOf(-1e9) }
    var rttAvg by remember { mutableDoubleStateOf(0.0) }
    var frameMs by remember { mutableLongStateOf(0L) }

    val windowMs = 3200.0
    val silentMs = 1500.0
    val nowLocal = System.nanoTime() / 1_000_000.0
    val isSilent = !connected || lastBeatLocalMs == 0.0 || (nowLocal - lastBeatLocalMs) > silentMs || ageMs > 2500L

    LaunchedEffect(connected, isSilent) {
        if (!connected || isSilent) {
            shapes.clear()
            if (!connected) {
                lastBeatLocalMs = 0.0
                lastShapeLocalMs = -1e9
                timeOffsetMs = null
            }
        }
    }

    LaunchedEffect(latestBeats, ecuNowMs) {
        val recv = System.nanoTime() / 1_000_000.0
        while (shapes.isNotEmpty() && (recv - shapes.first().tLocalMs) > windowMs + 400.0) {
            shapes.removeAt(0)
        }
        if (latestBeats.isEmpty()) return@LaunchedEffect
        val o = recv - ecuNowMs.toDouble()
        val curOffset = timeOffsetMs
        timeOffsetMs = when {
            curOffset == null -> o
            o < curOffset -> o
            else -> curOffset * 0.95 + o * 0.05
        }
        val activeOffset = timeOffsetMs ?: o
        for (beat in latestBeats) {
            val t = beat.timestampMs.toDouble() + activeOffset
            lastBeatLocalMs = max(lastBeatLocalMs, t)
            rttAvg = if (rttAvg == 0.0) beat.rttMs.toDouble() else rttAvg * 0.8 + beat.rttMs * 0.2
            if (t - lastShapeLocalMs >= 200.0) {
                shapes.add(PulseShape(t, beat.rttMs))
                lastShapeLocalMs = t
            }
        }
    }

    LaunchedEffect(Unit) {
        while (true) {
            withFrameMillis { ms ->
                frameMs = ms
            }
        }
    }

    val isSlow = !isSilent && (rttAvg > 150.0 || rttMs > 150)
    val healthColor = when {
        isSilent -> MbColors.Steel
        isSlow -> MbColors.Violet
        else -> MbColors.Cyan
    }
    val statusText = when {
        isSilent -> "กล่องเงียบ"
        rttMs > 150 -> "ตอบช้า $rttMs ms"
        else -> "ตอบไว $rttMs ms"
    }

    Column(modifier = modifier.fillMaxWidth().padding(horizontal = 4.dp)) {
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(64.dp)
                .semantics { contentDescription = "K-Line Heartbeat: $statusText" }
        ) {
            // Read frameMs so Canvas redraws smoothly every vsync
            val tick = frameMs
            val renderNow = if (tick >= 0L) System.nanoTime() / 1_000_000.0 else 0.0
            val w = size.width
            val h = size.height
            val mid = h * 0.62f

            path.reset()
            val stepPx = 3f
            var x = 0f
            while (x <= w) {
                val tt = renderNow - ((w - x) / w) * windowMs
                var y = mid
                for (i in 0 until shapes.size) {
                    val s = shapes[i]
                    val dt = tt - s.tLocalMs
                    if (dt < 0.0 || dt > 170.0) continue
                    val amp = h * 0.50f * max(0.30, min(1.0, 1.15 - s.rttMs / 200.0)).toFloat()
                    val k = if (dt < 50.0) {
                        sin(dt / 50.0 * PI)
                    } else {
                        -0.3 * sin((dt - 50.0) / 120.0 * PI)
                    }
                    y -= (amp * k).toFloat()
                }
                if (x == 0f) path.moveTo(x, y) else path.lineTo(x, y)
                x += stepPx
            }

            val brush = Brush.horizontalGradient(
                0.0f to healthColor.copy(alpha = 0f),
                0.35f to healthColor.copy(alpha = 0.75f),
                1.0f to healthColor.copy(alpha = 1f)
            )
            if (!isSilent) {
                drawPath(
                    path = path,
                    brush = Brush.horizontalGradient(
                        0.0f to healthColor.copy(alpha = 0f),
                        0.35f to healthColor.copy(alpha = 0.22f),
                        1.0f to healthColor.copy(alpha = 0.35f)
                    ),
                    style = Stroke(width = 7.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round)
                )
            }
            drawPath(
                path = path,
                brush = brush,
                style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round)
            )
        }
        Row(
            modifier = Modifier.fillMaxWidth().padding(top = 2.dp),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text("K-Line", color = MbColors.Dim, fontSize = 12.sp)
            Text(
                text = statusText,
                color = healthColor,
                fontSize = 12.sp,
                fontWeight = FontWeight.Bold
            )
        }
    }
}
