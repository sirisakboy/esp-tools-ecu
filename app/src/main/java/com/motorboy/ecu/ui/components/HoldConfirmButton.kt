package com.motorboy.ecu.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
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
    testTag: String,
    onHoldStart: () -> Unit,
    onConfirmed: () -> Unit,
    onReleasedEarly: () -> Unit,
    modifier: Modifier = Modifier,
    borderColor: Color = Color.Transparent,
    contentColor: Color = Color.White
) {
    var progress by remember { mutableFloatStateOf(0f) }
    var activeJob by remember { mutableStateOf<Job?>(null) }
    val scope = rememberCoroutineScope()

    val currentEnabled by rememberUpdatedState(enabled)
    val currentOnHoldStart by rememberUpdatedState(onHoldStart)
    val currentOnConfirmed by rememberUpdatedState(onConfirmed)
    val currentOnReleasedEarly by rememberUpdatedState(onReleasedEarly)

    LaunchedEffect(enabled) {
        if (!enabled) {
            activeJob?.cancel()
            activeJob = null
            progress = 0f
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            activeJob?.cancel()
            activeJob = null
        }
    }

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
                    currentOnHoldStart()
                    val t0 = System.currentTimeMillis()
                    var completed = false
                    activeJob?.cancel()
                    val job: Job = scope.launch {
                        while (isActive && currentEnabled) {
                            val elapsed = System.currentTimeMillis() - t0
                            val p = (elapsed.toFloat() / holdDurationMs.toFloat()).coerceIn(0f, 1f)
                            progress = p
                            if (p >= 1f) {
                                completed = true
                                if (currentEnabled) {
                                    currentOnConfirmed()
                                }
                                delay(220)
                                progress = 0f
                                break
                            }
                            delay(16)
                        }
                    }
                    activeJob = job
                    try {
                        waitForUpOrCancellation()
                        if (!completed) {
                            job.cancel()
                            progress = 0f
                            if (currentEnabled) {
                                currentOnReleasedEarly()
                            }
                        }
                    } finally {
                        if (!completed) {
                            job.cancel()
                            progress = 0f
                        }
                        if (activeJob === job) {
                            activeJob = null
                        }
                    }
                }
            }
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 48.dp)
                .drawBehind {
                    if (progress > 0f) {
                        drawRect(
                            color = Color.White.copy(alpha = 0.24f),
                            size = Size(size.width * progress.coerceIn(0f, 1f), size.height)
                        )
                    }
                }
        ) {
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
