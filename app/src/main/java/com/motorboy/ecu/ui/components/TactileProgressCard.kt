package com.motorboy.ecu.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors

/**
 * Tactile Progress bar (AI Signature #2):
 * 25 / 50 / 75 / 100% milestone markers that ignite orange alongside micro-haptics.
 */
@Composable
fun TactileProgressCard(
    pct: Int,
    message: String,
    isRunning: Boolean,
    onAbort: () -> Unit,
    modifier: Modifier = Modifier
) {
    val animatedPct by animateFloatAsState(
        targetValue = (pct.coerceIn(0, 100) / 100f),
        animationSpec = spring(stiffness = 280f),
        label = "tactilePct"
    )

    Column(modifier = modifier.fillMaxWidth()) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(12.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(MbColors.Surface2)
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(animatedPct)
                    .fillMaxHeight()
                    .background(Brush.horizontalGradient(listOf(MbColors.Violet, MbColors.Cyan)))
            )
            // 25 / 50 / 75% tick dividers
            Row(
                modifier = Modifier.fillMaxWidth().fillMaxHeight(),
                horizontalArrangement = Arrangement.SpaceEvenly
            ) {
                repeat(3) {
                    Box(
                        modifier = Modifier
                            .width(2.dp)
                            .fillMaxHeight()
                            .background(MbColors.Bg.copy(alpha = 0.85f))
                    )
                }
            }
        }

        Spacer(Modifier.height(8.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = message.ifBlank { "—" },
                color = MbColors.Dim,
                fontSize = 13.sp,
                modifier = Modifier.weight(1f)
            )
            Text(
                text = "$pct%",
                color = MbColors.Text,
                fontFamily = JetBrainsMonoFamily,
                fontWeight = FontWeight.Bold,
                fontSize = 14.sp
            )
        }

        Spacer(Modifier.height(6.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(25, 50, 75, 100).forEach { threshold ->
                val hit = pct >= threshold
                val scale by animateFloatAsState(
                    targetValue = if (hit) 1.3f else 1f,
                    animationSpec = spring(),
                    label = "mark$threshold"
                )
                Box(
                    modifier = Modifier
                        .scale(scale)
                        .size(7.dp)
                        .clip(CircleShape)
                        .background(if (hit) MbColors.Orange else MbColors.Line)
                )
            }
        }

        if (isRunning) {
            Spacer(Modifier.height(10.dp))
            OutlinedButton(
                onClick = onAbort,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier
                    .heightIn(min = 48.dp)
                    .testTag("abort_job_button")
            ) {
                Text("ยกเลิก", color = MbColors.Text)
            }
        }
    }
}
