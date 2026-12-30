package com.motorboy.ecu.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp

private val MotorBoyShapes = Shapes(
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(12.dp),
    large = RoundedCornerShape(16.dp),
    extraLarge = RoundedCornerShape(24.dp)
)

@Composable
fun MotorBoyTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = MotorBoyColorScheme,
        typography = MotorBoyTypography,
        shapes = MotorBoyShapes,
        content = content
    )
}
