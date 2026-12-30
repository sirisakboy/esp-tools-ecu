package com.motorboy.ecu.domain

import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import kotlin.random.Random

/**
 * Pure Kotlin port of ESP8266_Firmware/include/checksum.h:
 * Complement checksum scheme: the sum of ALL big-endian words in the image
 * (including the stored checksum word located at the end of the image) must be
 * 0 modulo 2^16 (SUM16) or 2^32 (SUM32).
 */
object ChecksumEngine {

    val SUPPORTED_KB = listOf(32, 48, 64, 96, 128, 192, 256, 384)

    fun isSizeSupported(sizeBytes: Int): Boolean {
        if (sizeBytes <= 0 || sizeBytes % 1024 != 0) return false
        return (sizeBytes / 1024) in SUPPORTED_KB
    }

    private fun sumWords(data: ByteArray, wordBytes: Int, skipLast: Boolean): Long {
        val end = if (skipLast) data.size - wordBytes else data.size
        var sum = 0L
        var i = 0
        if (wordBytes == 2) {
            while (i + 1 < end) {
                val w = ((data[i].toInt() and 0xFF) shl 8) or (data[i + 1].toInt() and 0xFF)
                sum += w
                i += 2
            }
            return sum and 0xFFFFL
        } else {
            while (i + 3 < end) {
                val w = ((data[i].toLong() and 0xFFL) shl 24) or
                    ((data[i + 1].toLong() and 0xFFL) shl 16) or
                    ((data[i + 2].toLong() and 0xFFL) shl 8) or
                    (data[i + 3].toLong() and 0xFFL)
                sum += w
                i += 4
            }
            return sum and 0xFFFFFFFFL
        }
    }

    private fun readStored(data: ByteArray, wordBytes: Int): Long {
        val p = data.size - wordBytes
        return if (wordBytes == 2) {
            (((data[p].toInt() and 0xFF) shl 8) or (data[p + 1].toInt() and 0xFF)).toLong()
        } else {
            ((data[p].toLong() and 0xFFL) shl 24) or
                ((data[p + 1].toLong() and 0xFFL) shl 16) or
                ((data[p + 2].toLong() and 0xFFL) shl 8) or
                (data[p + 3].toLong() and 0xFFL)
        }
    }

    fun analyze(data: ByteArray): ChecksumReport {
        val sizeOk = isSizeSupported(data.size)
        val kb = data.size / 1024
        if (!sizeOk) {
            return ChecksumReport(
                size = data.size.toLong(),
                sizeKb = kb,
                sizeOk = false
            )
        }
        val valid16 = sumWords(data, 2, skipLast = false) == 0L
        val valid32 = sumWords(data, 4, skipLast = false) == 0L
        val valid = valid16 || valid32
        val algo = when {
            valid16 -> "SUM16"
            valid32 -> "SUM32"
            else -> "none"
        }
        val wb = if (algo == "SUM32") 4 else 2
        val stored = readStored(data, wb)
        return ChecksumReport(
            size = data.size.toLong(),
            sizeKb = kb,
            sizeOk = true,
            valid = valid,
            valid16 = valid16,
            valid32 = valid32,
            algo = algo,
            fixed = false,
            stored = stored,
            expected = stored
        )
    }

    fun fix(data: ByteArray, want: ChecksumAlgo, backupImage: ByteArray? = null): Pair<ByteArray, ChecksumReport> {
        val initial = analyze(data)
        if (!initial.sizeOk) return data to initial

        val resolvedAlgo = when (want) {
            ChecksumAlgo.SUM16 -> ChecksumAlgo.SUM16
            ChecksumAlgo.SUM32 -> ChecksumAlgo.SUM32
            ChecksumAlgo.AUTO -> {
                val bk = backupImage?.let { analyze(it) }
                when {
                    bk != null && bk.sizeOk && bk.size == initial.size && bk.valid ->
                        if (bk.algo == "SUM32") ChecksumAlgo.SUM32 else ChecksumAlgo.SUM16
                    initial.valid && initial.algo == "SUM32" -> ChecksumAlgo.SUM32
                    else -> ChecksumAlgo.SUM16
                }
            }
        }

        val wb = if (resolvedAlgo == ChecksumAlgo.SUM32) 4 else 2
        val out = data.copyOf()
        val partial = sumWords(out, wb, skipLast = true)
        val comp = if (wb == 2) {
            (0x10000L - partial) and 0xFFFFL
        } else {
            (0x100000000L - partial) and 0xFFFFFFFFL
        }

        val p = out.size - wb
        if (wb == 2) {
            out[p] = ((comp shr 8) and 0xFF).toByte()
            out[p + 1] = (comp and 0xFF).toByte()
        } else {
            out[p] = ((comp shr 24) and 0xFF).toByte()
            out[p + 1] = ((comp shr 16) and 0xFF).toByte()
            out[p + 2] = ((comp shr 8) and 0xFF).toByte()
            out[p + 3] = (comp and 0xFF).toByte()
        }

        val after = analyze(out)
        val changed = initial.stored != comp || !initial.valid
        return out to after.copy(
            fixed = changed && after.valid,
            expected = comp
        )
    }

    /** Generates a deterministic 256 KB sample Honda ECU image (valid or with broken checksum). */
    fun createSampleImage(sizeKb: Int = 256, corrupted: Boolean = false): ByteArray {
        val bytes = ByteArray(sizeKb * 1024)
        val rng = Random(if (corrupted) 4102 else 4101)
        rng.nextBytes(bytes)
        // Header magic marker
        val header = "HONDA-KEIHIN-V41".encodeToByteArray()
        header.copyInto(bytes, destinationOffset = 0)
        val (fixedBytes, _) = fix(bytes, ChecksumAlgo.SUM16)
        if (corrupted) {
            fixedBytes[fixedBytes.size - 1] = (fixedBytes[fixedBytes.size - 1].toInt() xor 0x5A).toByte()
        }
        return fixedBytes
    }
}
