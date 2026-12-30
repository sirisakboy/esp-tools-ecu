package com.motorboy.ecu.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.ui.graphics.Color

// MotorBoy Central V4.1 Balanced — L1 CORE & L3 SKIN tokens
object MbColors {
    val Bg = Color(0xFF0A0A12)
    val BgDeep = Color(0xFF07070D)
    val Surface = Color(0xFF12121E)
    val Surface2 = Color(0xFF191929)
    val BrandRed = Color(0xFFFF0033)      // brand tag ONLY
    val Violet = Color(0xFF8B5CFF)
    val Cyan = Color(0xFF00E5FF)
    val Text = Color(0xFFECEAF4)
    val Dim = Color(0x8FECEAF4)           // ~56% opacity
    val Line = Color(0x1AECEAF4)          // ~10% opacity
    val Warn = Color(0xFFFFA21F)
    val Danger = Color(0xFFFF5468)
    val Success = Color(0xFF00E676)

    // L3 Garage Skin (max 2 workshop accents)
    val Orange = Color(0xFFFF8C00)        // workshop orange
    val Steel = Color(0xFF8E9BAE)         // steel grey
}

val MotorBoyColorScheme = darkColorScheme(
    primary = MbColors.Violet,
    onPrimary = Color.White,
    primaryContainer = Color(0xFF281D4D),
    onPrimaryContainer = MbColors.Text,
    secondary = MbColors.Cyan,
    onSecondary = Color(0xFF04141A),
    secondaryContainer = Color(0xFF0B2F38),
    onSecondaryContainer = MbColors.Cyan,
    tertiary = MbColors.Orange,
    onTertiary = Color(0xFF1D1000),
    background = MbColors.Bg,
    onBackground = MbColors.Text,
    surface = MbColors.Surface,
    onSurface = MbColors.Text,
    surfaceVariant = MbColors.Surface2,
    onSurfaceVariant = MbColors.Steel,
    outline = MbColors.Line,
    error = MbColors.Danger,
    onError = Color.White
)
