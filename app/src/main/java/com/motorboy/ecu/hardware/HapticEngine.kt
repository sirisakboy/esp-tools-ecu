package com.motorboy.ecu.hardware

import android.content.Context
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager

/**
 * Tactile micro-haptics matching L2 Adapter patterns:
 *  - hold:    [12]
 *  - ok:      [30]
 *  - warn:    [40, 60, 40]
 *  - fail:    [200, 80, 200]
 *  - tick25:  [18]
 *  - tick50:  [18, 50, 18]
 *  - tick75:  [18, 50, 18, 50, 18]
 *  - tick100: [140]
 */
class HapticEngine(context: Context) {

    enum class Pattern(val timings: LongArray) {
        HOLD(longArrayOf(12L)),
        OK(longArrayOf(30L)),
        WARN(longArrayOf(40L, 60L, 40L)),
        FAIL(longArrayOf(200L, 80L, 200L)),
        TICK_25(longArrayOf(18L)),
        TICK_50(longArrayOf(18L, 50L, 18L)),
        TICK_75(longArrayOf(18L, 50L, 18L, 50L, 18L)),
        TICK_100(longArrayOf(140L))
    }

    private val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        val vm = context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager
        vm?.defaultVibrator
    } else {
        @Suppress("DEPRECATION")
        context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
    }

    fun play(pattern: Pattern) {
        val v = vibrator ?: return
        if (!v.hasVibrator()) return
        runCatching {
            val timings = longArrayOf(0L) + pattern.timings
            v.vibrate(VibrationEffect.createWaveform(timings, -1))
        }
    }

    fun playMilestone(pct: Int) {
        when (pct) {
            25 -> play(Pattern.TICK_25)
            50 -> play(Pattern.TICK_50)
            75 -> play(Pattern.TICK_75)
            100 -> play(Pattern.TICK_100)
        }
    }
}
