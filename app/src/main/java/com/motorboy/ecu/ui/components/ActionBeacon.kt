package com.motorboy.ecu.ui.components

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.dp
import com.motorboy.ecu.ui.theme.MbColors

/**
 * Sequential Action Beacon:
 * Draws an animated workshop-orange (#FF8C00) expanding ring around the single next action button.
 */
@Composable
fun ActionBeaconBox(
    active: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    val infinite = rememberInfiniteTransition(label = "beacon")
    val phase by infinite.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1600, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart
        ),
        label = "beaconPhase"
    )

    Box(
        modifier = modifier.drawBehind {
            if (!active) return@drawBehind
            val expand = 2.dp.toPx() + phase * 6.dp.toPx()
            val alpha = (1f - phase).coerceIn(0f, 1f) * 0.85f
            drawRoundRect(
                color = MbColors.Orange.copy(alpha = 0.9f),
                cornerRadius = CornerRadius(14.dp.toPx(), 14.dp.toPx()),
                style = Stroke(width = 1.5.dp.toPx())
            )
            drawRoundRect(
                color = MbColors.Orange.copy(alpha = alpha),
                topLeft = androidx.compose.ui.geometry.Offset(-expand, -expand),
                size = androidx.compose.ui.geometry.Size(
                    size.width + expand * 2f,
                    size.height + expand * 2f
                ),
                cornerRadius = CornerRadius(16.dp.toPx(), 16.dp.toPx()),
                style = Stroke(width = 2.dp.toPx())
            )
        }
    ) {
        content()
    }
}
