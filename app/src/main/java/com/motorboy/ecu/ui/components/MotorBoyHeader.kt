package com.motorboy.ecu.ui.components

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.R
import com.motorboy.ecu.model.AppMode
import com.motorboy.ecu.model.CueSeverity
import com.motorboy.ecu.model.CueStripState
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors

@Composable
fun MotorBoyHeader(
    ecuId: String,
    mode: AppMode,
    cueState: CueStripState,
    onModePillClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    var showCueDialog by remember { mutableStateOf(false) }

    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(modifier = Modifier.width(IntrinsicSize.Max)) {
                    Text(
                        text = stringResource(R.string.brand_tag),
                        color = Color.White,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 0.8.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Spacer(Modifier.height(2.dp))
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(1.5.dp)
                            .clip(RoundedCornerShape(1.dp))
                            .background(
                                Brush.horizontalGradient(
                                    colors = listOf(MbColors.BrandRed, MbColors.Cyan)
                                )
                            )
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = stringResource(R.string.brand_studio),
                        color = MbColors.Text,
                        fontFamily = JetBrainsMonoFamily,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.SemiBold,
                        letterSpacing = 0.25.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                Surface(
                    color = MbColors.Surface2,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(
                        1.dp,
                        if (mode == AppMode.DEMO) MbColors.Cyan.copy(alpha = 0.45f)
                        else MbColors.Violet.copy(alpha = 0.55f)
                    ),
                    modifier = Modifier
                        .minimumInteractiveComponentSize()
                        .testTag("mode_pill_button")
                        .clickable(onClick = onModePillClick)
                ) {
                    Text(
                        text = if (mode == AppMode.DEMO) "DEMO SIM" else "HARDWARE",
                        color = if (mode == AppMode.DEMO) MbColors.Cyan else MbColors.Violet,
                        fontFamily = JetBrainsMonoFamily,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp)
                    )
                }
            }
            if (ecuId.isNotBlank()) {
                Spacer(Modifier.height(3.dp))
                Text(
                    text = "${stringResource(R.string.garage_subtitle)} · ECU $ecuId",
                    color = MbColors.Dim,
                    fontFamily = JetBrainsMonoFamily,
                    fontSize = 10.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            } else {
                Spacer(Modifier.height(3.dp))
                Text(
                    text = stringResource(R.string.garage_subtitle),
                    color = MbColors.Steel,
                    fontFamily = JetBrainsMonoFamily,
                    fontSize = 10.sp,
                    maxLines = 1
                )
            }
        }

        // Peripheral 7dp Cue Strip (Calm Technology: clock / car battery / phone battery / link)
        Surface(
            color = MbColors.Bg.copy(alpha = 0.72f),
            shape = RoundedCornerShape(999.dp),
            border = BorderStroke(1.dp, MbColors.Line),
            modifier = Modifier
                .minimumInteractiveComponentSize()
                .testTag("cue_strip_button")
                .clickable { showCueDialog = true }
                .semantics {
                    contentDescription =
                        "${cueState.clockLabel}, ${cueState.carLabel}, ${cueState.phoneLabel}, ${cueState.linkLabel}"
                }
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                CueDot(cueState.clockSeverity, cueState.clockLabel)
                CueDot(cueState.carSeverity, cueState.carLabel)
                CueDot(cueState.phoneSeverity, cueState.phoneLabel)
                CueDot(cueState.linkSeverity, cueState.linkLabel)
            }
        }
    }

    if (showCueDialog) {
        AlertDialog(
            onDismissRequest = { showCueDialog = false },
            containerColor = MbColors.Surface,
            titleContentColor = MbColors.Text,
            textContentColor = MbColors.Text,
            title = { Text("จุดสัญญาณ 7px (Calm Cues)", fontWeight = FontWeight.Bold, fontSize = 18.sp) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    CueLegendRow("1. เวลา", cueState.clockSeverity, cueState.clockLabel)
                    CueLegendRow("2. แบตรถ", cueState.carSeverity, cueState.carLabel)
                    CueLegendRow("3. แบตมือถือ", cueState.phoneSeverity, cueState.phoneLabel)
                    CueLegendRow("4. การเชื่อมต่อ", cueState.linkSeverity, cueState.linkLabel)
                }
            },
            confirmButton = {
                TextButton(onClick = { showCueDialog = false }) {
                    Text("ปิด", color = MbColors.Cyan)
                }
            }
        )
    }
}

@Composable
private fun CueLegendRow(title: String, severity: CueSeverity, label: String) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        CueDot(severity = severity, description = label)
        Column {
            Text(title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = MbColors.Text)
            Text(label, fontSize = 12.sp, color = MbColors.Dim)
        }
    }
}

@Composable
fun CueDot(severity: CueSeverity, description: String) {
    val infinite = rememberInfiniteTransition(label = "cue")
    val periodMs = when (severity) {
        CueSeverity.CRIT -> 400
        CueSeverity.SEEK -> 600
        CueSeverity.WARN -> 900
        CueSeverity.NIGHT -> 1300
        else -> 1000
    }
    val blinkAlpha by infinite.animateFloat(
        initialValue = 1f,
        targetValue = 0.2f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = periodMs, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "cueAlpha"
    )

    val (color, alpha, glow) = when (severity) {
        CueSeverity.IDLE -> Triple(MbColors.Steel, 0.35f, false)
        CueSeverity.OK -> Triple(MbColors.Cyan, 1f, true)
        CueSeverity.WARN -> Triple(MbColors.Orange, blinkAlpha, false)
        CueSeverity.CRIT -> Triple(MbColors.Danger, blinkAlpha, false)
        CueSeverity.SEEK -> Triple(MbColors.Cyan, blinkAlpha, false)
        CueSeverity.NIGHT -> Triple(MbColors.Orange, blinkAlpha, false)
    }

    Box(
        modifier = Modifier
            .size(7.dp)
            .alpha(alpha)
            .then(
                if (glow) Modifier.shadow(6.dp, CircleShape, ambientColor = MbColors.Cyan, spotColor = MbColors.Cyan)
                else Modifier
            )
            .clip(CircleShape)
            .background(color)
            .semantics { contentDescription = description }
    )
}
