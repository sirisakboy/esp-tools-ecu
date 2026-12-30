package com.motorboy.ecu.domain

import com.motorboy.ecu.model.HealthCheckItem
import com.motorboy.ecu.model.HealthStatus
import com.motorboy.ecu.model.LiveTelemetry
import kotlin.math.roundToInt

/**
 * Pure Kotlin port of evaluateHealth() from ui_v2/index.html.
 * Thresholds follow docs/ECU_SPEC_TODO.md draft sensor health rules.
 */
object HealthEvaluator {

    fun evaluate(
        samples: List<LiveTelemetry>,
        okDelta: Int,
        errDelta: Int
    ): List<HealthCheckItem> {
        val out = mutableListOf<HealthCheckItem>()

        fun col(selector: (LiveTelemetry) -> Float?): List<Float> =
            samples.mapNotNull(selector).filter { it.isFinite() }

        fun range(list: List<Float>): Float =
            if (list.isEmpty()) 0f else (list.max() - list.min())

        val rpm = col { it.rpm }
        val rpmMax = rpm.maxOrNull() ?: 0f
        val rpmRange = range(rpm)
        val running = rpmMax >= 500f

        // 1. K-Line link quality
        val tot = okDelta + errDelta
        if (tot < 5) {
            out += HealthCheckItem(
                id = "link",
                name = "การเชื่อมต่อ K-Line",
                status = HealthStatus.NO_DATA,
                detail = "ตอบกลับน้อยเกินไป ($tot) ประเมินไม่ได้"
            )
        } else {
            val rate = errDelta.toFloat() / tot.toFloat()
            val st = when {
                rate > 0.3f -> HealthStatus.FAULT
                rate > 0.1f -> HealthStatus.DEGRADED
                else -> HealthStatus.OK
            }
            out += HealthCheckItem(
                id = "link",
                name = "การเชื่อมต่อ K-Line",
                status = st,
                detail = "ผิดพลาด ${(rate * 100f).roundToInt()}% ($errDelta/$tot)"
            )
        }

        // 2. RPM
        if (rpm.isEmpty()) {
            out += HealthCheckItem("rpm", "สัญญาณ RPM", HealthStatus.FAULT, "ไม่มีค่า RPM จาก ECU")
        } else {
            out += HealthCheckItem(
                "rpm",
                "สัญญาณ RPM",
                HealthStatus.OK,
                "สูงสุด ${"%,d".format(rpmMax.roundToInt())} rpm"
            )
        }

        // 3. Battery / Charging
        val bat = col { it.bat }
        if (bat.isEmpty()) {
            out += HealthCheckItem("bat", "แบตเตอรี่", HealthStatus.FAULT, "ไม่มีค่าแรงดัน")
        } else {
            val meanBat = bat.average().toFloat()
            val vText = "%.1f".format(meanBat)
            if (!running) {
                val st = when {
                    meanBat < 11.0f -> HealthStatus.FAULT
                    meanBat < 11.8f -> HealthStatus.DEGRADED
                    else -> HealthStatus.OK
                }
                val desc = when (st) {
                    HealthStatus.OK -> "ปกติ"
                    HealthStatus.DEGRADED -> "เริ่มเสื่อม"
                    else -> "อ่อนมาก"
                }
                out += HealthCheckItem("bat", "แบตเตอรี่ (เครื่องดับ)", st, "$vText V · $desc")
            } else {
                val st = when {
                    meanBat < 13.0f -> HealthStatus.DEGRADED
                    meanBat > 15.0f -> HealthStatus.FAULT
                    else -> HealthStatus.OK
                }
                val desc = when (st) {
                    HealthStatus.OK -> "ปกติ"
                    HealthStatus.DEGRADED -> "ชาร์จต่ำ"
                    else -> "ชาร์จเกิน"
                }
                out += HealthCheckItem("bat", "ระบบชาร์จ (เครื่องติด)", st, "$vText V · $desc")
            }
        }

        // 4. TPS
        val tps = col { it.tps }
        when {
            tps.isEmpty() ->
                out += HealthCheckItem("tps", "ลิ้นเร่ง (TPS)", HealthStatus.FAULT, "ไม่มีค่า TPS")
            tps.any { it < 0f || it > 100f } ->
                out += HealthCheckItem("tps", "ลิ้นเร่ง (TPS)", HealthStatus.FAULT, "ค่าเกินช่วง 0–100 %")
            rpmRange < 800f ->
                out += HealthCheckItem(
                    "tps",
                    "ลิ้นเร่ง (TPS)",
                    HealthStatus.NO_DATA,
                    "RPM เปลี่ยนแค่ ${rpmRange.roundToInt()} (ต้อง ≥ 800) จึงตรวจการค้างไม่ได้"
                )
            range(tps) < 1f ->
                out += HealthCheckItem(
                    "tps",
                    "ลิ้นเร่ง (TPS)",
                    HealthStatus.DEGRADED,
                    "นิ่งที่ ${"%.1f".format(tps.first())}% ขณะ RPM เปลี่ยน (อาจค้าง)"
                )
            else ->
                out += HealthCheckItem(
                    "tps",
                    "ลิ้นเร่ง (TPS)",
                    HealthStatus.OK,
                    "ช่วง ${"%.1f".format(tps.min())}–${"%.1f".format(tps.max())} %"
                )
        }

        // 5. ECT
        val ect = col { it.ect }
        if (ect.isEmpty()) {
            out += HealthCheckItem("ect", "อุณหภูมิ (ECT)", HealthStatus.FAULT, "ไม่มีค่า ECT")
        } else {
            val meanEct = ect.average().toFloat()
            if (meanEct <= -39f || meanEct >= 125f) {
                out += HealthCheckItem(
                    "ect",
                    "อุณหภูมิ (ECT)",
                    HealthStatus.FAULT,
                    "${meanEct.roundToInt()} °C · ค่าสุดขอบ อาจวงจรขาดหรือลงกราวด์"
                )
            } else {
                out += HealthCheckItem("ect", "อุณหภูมิ (ECT)", HealthStatus.OK, "${meanEct.roundToInt()} °C")
            }
        }

        // 6. O2 Sensor
        val o2 = col { it.o2 }
        when {
            o2.isEmpty() ->
                out += HealthCheckItem("o2", "O2 sensor", HealthStatus.FAULT, "ไม่มีค่า O2")
            o2.any { it < 0f || it > 1.2f } ->
                out += HealthCheckItem("o2", "O2 sensor", HealthStatus.FAULT, "ค่าเกินช่วง 0–1.2 V")
            running && rpmMax >= 1200f && range(o2) < 0.05f ->
                out += HealthCheckItem(
                    "o2",
                    "O2 sensor",
                    HealthStatus.DEGRADED,
                    "ไม่สวิงขณะเครื่องติด (อาจเสีย หรือยังไม่อุ่น)"
                )
            else ->
                out += HealthCheckItem(
                    "o2",
                    "O2 sensor",
                    HealthStatus.OK,
                    "ช่วง ${"%.2f".format(o2.min())}–${"%.2f".format(o2.max())} V"
                )
        }

        // 7. IGN & INJ presence
        val ign = col { it.ign }
        out += HealthCheckItem(
            "ign",
            "มุมจุดระเบิด (IGN)",
            if (ign.isNotEmpty()) HealthStatus.OK else HealthStatus.DEGRADED,
            if (ign.isNotEmpty()) "เฉลี่ย ${"%.1f".format(ign.average())}°" else "ไม่มีค่า"
        )

        val inj = col { it.inj }
        out += HealthCheckItem(
            "inj",
            "หัวฉีด (INJ)",
            if (inj.isNotEmpty()) HealthStatus.OK else HealthStatus.DEGRADED,
            if (inj.isNotEmpty()) "เฉลี่ย ${"%.2f".format(inj.average())} ms" else "ไม่มีค่า"
        )

        // 8. Channels not yet reported by firmware
        out += HealthCheckItem("iat", "อุณหภูมิอากาศ (IAT)", HealthStatus.NO_DATA, "เฟิร์มแวร์ยังไม่ส่งค่า")
        out += HealthCheckItem("map", "ความดันท่อร่วม (MAP)", HealthStatus.NO_DATA, "เฟิร์มแวร์ยังไม่ส่งค่า")

        return out
    }
}
