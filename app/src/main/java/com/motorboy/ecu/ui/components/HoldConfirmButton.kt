package com.motorboy.ecu.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.ui.theme.MbColors
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Calm Technology press-and-hold confirmation button (replaces disruptive modal dialogs).
 */
@Composable
fun HoldConfirmButton(
    text: String,
    enabled: Boolean,
    holdDurationMs: Long,
    containerColor: Color,
    borderColor: Color = Color.Transparent,
    contentColor: Color = Color.White,
    testTag: String,
    onHoldStart: () -> Unit,
    onConfirmed: () -> Unit,
    onReleasedEarly: () -> Unit,
    modifier: Modifier = Modifier
) {
    var progress by remember { mutableFloatStateOf(0f) }
    val scope = rememberCoroutineScope()

    Surface(
        color = containerColor,
        shape = RoundedCornerShape(12.dp),
        border = if (borderColor != Color.Transparent) BorderStroke(1.dp, borderColor) else null,
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .alpha(if (enabled) 1f else 0.38f)
            .clip(RoundedCornerShape(12.dp))
            .testTag(testTag)
            .semantics { role = Role.Button }
            .pointerInput(enabled, holdDurationMs) {
                if (!enabled) return@pointerInput
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    onHoldStart()
                    val t0 = System.currentTimeMillis()
                    var completed = false
                    val job: Job = scope.launch {
                        while (isActive) {
                            val elapsed = System.currentTimeMillis() - t0
                            val p = (elapsed.toFloat() / holdDurationMs.toFloat()).coerceIn(0f, 1f)
                            progress = p
                            if (p >= 1f) {
                                completed = true
                                onConfirmed()
                                delay(220)
                                progress = 0f
                                break
                            }
                            delay(16)
                        }
                    }
                    waitForUpOrCancellation()
                    if (!completed) {
                        job.cancel()
                        progress = 0f
                        onReleasedEarly()
                    }
                }
            }
    ) {
        Box(modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
            if (progress > 0f) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(progress)
                        .matchParentSize()
                        .background(Color.White.copy(alpha = 0.24f))
                )
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .padding(horizontal = 20.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = text,
                    color = contentColor,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold
                )
            }
        }
    }
}
