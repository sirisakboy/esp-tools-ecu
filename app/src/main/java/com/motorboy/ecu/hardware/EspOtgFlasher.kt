package com.motorboy.ecu.hardware

import android.content.Context
import android.hardware.usb.UsbDevice
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import java.io.ByteArrayOutputStream
import java.io.IOException
import kotlin.math.ceil

/**
 * Direct ESP8266 flash programmer over USB OTG. Speaks the ESP8266 ROM bootloader
 * protocol (the same one esptool.py uses with --no-stub): SLIP frames on 115200 8N1.
 *
 * The phone drives DTR/RTS through the board's auto-program circuit (NodeMCU / D1 mini)
 * to hold GPIO0 low while resetting the chip into download mode, then erases and writes
 * the image with FLASH_BEGIN / FLASH_DATA / FLASH_END. Works on a blank or unresponsive
 * box — no running firmware or boot window is needed.
 */
class EspOtgFlasher(context: Context, device: UsbDevice) : AutoCloseable {

    private val usbManager = context.getSystemService(Context.USB_SERVICE) as android.hardware.usb.UsbManager
    private val connection = usbManager.openDevice(device)
        ?: throw IOException("เปิด USB connection ไม่สำเร็จ (ยังไม่ได้รับสิทธิ์ USB?)")
    private val port: UsbSerialPort

    init {
        val driver = UsbSerialProber.getDefaultProber().probeDevice(device)
            ?: throw IOException("ไม่พบไดรเวอร์ USB-Serial สำหรับอุปกรณ์นี้ (รองรับ CH340/CP210x/FTDI/PL2303)")
        if (driver.ports.isEmpty()) throw IOException("อุปกรณ์นี้ไม่มีพอร์ต serial")
        port = driver.ports[0]
        port.open(connection)
        port.setParameters(BAUD, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
    }

    /** Reset the chip into download mode (GPIO0 low) and sync with the ROM loader. */
    fun enterBootloader() {
        setLines(dtr = false, rts = false)
        setLines(dtr = false, rts = true)   // EN asserted: chip held in reset
        Thread.sleep(120)
        setLines(dtr = true, rts = false)   // GPIO0 low, release EN: boots into download mode
        Thread.sleep(60)
        setLines(dtr = false, rts = false)  // release GPIO0
        Thread.sleep(60)
        runCatching { port.read(ByteArray(512), 100) }  // drain boot noise
        var last: IOException? = null
        repeat(SYNC_RETRIES) {
            try {
                sync()
                return
            } catch (e: IOException) {
                last = e
                Thread.sleep(120)
            }
        }
        throw last ?: IOException("เข้าโหมด bootloader ไม่สำเร็จ (ตรวจว่าเป็นบอร์ด ESP8266 และสายรองรับ DTR/RTS)")
    }

    /**
     * Erase and write [image] at [offset] (firmware = 0x0). [progress] reports 0-100.
     * Returns after FLASH_END with reboot=1 — the chip reboots into the new image.
     */
    fun flash(offset: Int, image: ByteArray, progress: (Int) -> Unit) {
        val blocks = ceil(image.size / BLOCK_SIZE.toDouble()).toInt().coerceAtLeast(1)
        val total = blocks * BLOCK_SIZE
        // the whole-image erase happens inside FLASH_BEGIN and can take tens of seconds
        checkCommand("ลบแฟลช/เริ่มเขียน", frame(CMD_FLASH_BEGIN, pack4(total, blocks, BLOCK_SIZE, offset), CHECKSUM_MAGIC), ERASE_TIMEOUT_MS)
        for (seq in 0 until blocks) {
            val block = ByteArray(BLOCK_SIZE) { 0xFF.toByte() }
            val from = seq * BLOCK_SIZE
            System.arraycopy(image, from, block, 0, minOf(BLOCK_SIZE, image.size - from))
            var xor = CHECKSUM_MAGIC
            for (b in block) xor = xor xor (b.toInt() and 0xFF)
            checkCommand("เขียนบล็อก $seq", frame(CMD_FLASH_DATA, pack4(seq, 0) + block, xor), BLOCK_TIMEOUT_MS)
            progress((seq + 1) * 100 / blocks)
        }
        checkCommand("จบการเขียน", frame(CMD_FLASH_END, pack4(1), CHECKSUM_MAGIC), BLOCK_TIMEOUT_MS)
    }

    override fun close() {
        runCatching { setLines(dtr = false, rts = false) }
        runCatching { port.close() }
        runCatching { connection.close() }
    }

    // ---------------- ESP8266 ROM bootloader protocol ----------------

    private fun setLines(dtr: Boolean, rts: Boolean) {
        runCatching { port.setDTR(dtr) }
        runCatching { port.setRTS(rts) }
    }

    private fun sync() {
        val data = byteArrayOf(0x07, 0x07, 0x12, 0x20) + ByteArray(32) { 0x55 }
        val f = frame(CMD_SYNC, data, CHECKSUM_MAGIC)
        for (attempt in 0 until 3) {
            val payload = readFrame(SYNC_TIMEOUT_MS) ?: continue
            if (payload.size >= 12 && payload[0] == DIR_RESPONSE.toByte() && payload[1] == CMD_SYNC.toByte()) {
                val status = payload[payload.size - 2].toInt() and 0xFF
                if (status == 0) return
            }
        }
        throw IOException("โหลดเดอร์ของกล่องไม่ตอบ SYNC")
    }

    private fun checkCommand(what: String, f: ByteArray, timeoutMs: Long) {
        port.write(f, 1_000)
        val payload = readFrame(timeoutMs) ?: throw IOException("$what: กล่องไม่ตอบกลับ")
        if (payload.size < 12 || payload[0] != DIR_RESPONSE.toByte())
            throw IOException("$what: คำตอบไม่ถูกต้อง")
        if (payload[1] != f[2]) throw IOException("$what: กล่องตอบด้วยคำสั่งอื่น")
        val status = payload[payload.size - 2].toInt() and 0xFF
        if (status != 0) {
            val errLen = payload[payload.size - 1].toInt() and 0xFF
            val errStart = payload.size - 2 - errLen
            val err = if (errLen > 0 && errStart >= 8) String(payload, errStart, errLen, Charsets.UTF_8) else ""
            throw IOException("$what ไม่สำเร็จ" + if (err.isNotEmpty()) ": $err" else " (สถานะ $status)")
        }
    }

    /** Wrap a command into a SLIP frame: C0 dir cmd size(2LE) checksum(4LE) data C0. */
    private fun frame(cmd: Int, data: ByteArray, checksum: Int): ByteArray {
        val out = ByteArrayOutputStream()
        out.write(SLIP_END)
        out.write(DIR_REQUEST)
        out.write(cmd)
        out.write(data.size and 0xFF)
        out.write((data.size shr 8) and 0xFF)
        out.write(checksum and 0xFF)
        out.write((checksum shr 8) and 0xFF)
        out.write((checksum shr 16) and 0xFF)
        out.write((checksum shr 24) and 0xFF)
        for (b in data) {
            when (b.toInt() and 0xFF) {
                SLIP_END -> { out.write(SLIP_ESC); out.write(SLIP_ESC_END) }
                SLIP_ESC -> { out.write(SLIP_ESC); out.write(SLIP_ESC_ESC) }
                else -> out.write(b.toInt())
            }
        }
        out.write(SLIP_END)
        return out.toByteArray()
    }

    /** Read one SLIP frame (skipping boot noise); null = nothing arrived in time. */
    private fun readFrame(timeoutMs: Long): ByteArray? {
        val deadline = System.currentTimeMillis() + timeoutMs
        val buf = ByteArray(64)
        val acc = ByteArrayOutputStream()
        var started = false
        var escaped = false
        while (System.currentTimeMillis() < deadline) {
            val n = try {
                port.read(buf, 50)
            } catch (e: Exception) {
                throw IOException("อ่าน USB serial ไม่สำเร็จ: ${e.message}", e)
            }
            for (i in 0 until n) {
                val b = buf[i].toInt() and 0xFF
                when {
                    b == SLIP_END && !started -> { started = true; acc.reset(); escaped = false }
                    b == SLIP_END && started -> return acc.toByteArray()
                    escaped -> { acc.write(if (b == SLIP_ESC_END) SLIP_END else SLIP_ESC); escaped = false }
                    b == SLIP_ESC -> escaped = true
                    started -> acc.write(b)
                }
            }
        }
        return null
    }

    private fun pack4(vararg v: Int): ByteArray {
        val out = ByteArray(v.size * 4)
        v.forEachIndexed { i, x ->
            out[i * 4] = (x and 0xFF).toByte()
            out[i * 4 + 1] = ((x shr 8) and 0xFF).toByte()
            out[i * 4 + 2] = ((x shr 16) and 0xFF).toByte()
            out[i * 4 + 3] = ((x shr 24) and 0xFF).toByte()
        }
        return out
    }

    private companion object {
        const val BAUD = 115200
        const val SYNC_RETRIES = 8
        const val BLOCK_SIZE = 0x1000
        const val CHECKSUM_MAGIC = 0xEF
        const val DIR_REQUEST = 0x00
        const val DIR_RESPONSE = 0x01
        const val CMD_FLASH_BEGIN = 0x02
        const val CMD_FLASH_DATA = 0x03
        const val CMD_FLASH_END = 0x04
        const val CMD_SYNC = 0x08
        const val SLIP_END = 0xC0
        const val SLIP_ESC = 0xDB
        const val SLIP_ESC_END = 0xDC
        const val SLIP_ESC_ESC = 0xDD
        const val SYNC_TIMEOUT_MS = 1_200L
        const val ERASE_TIMEOUT_MS = 90_000L
        const val BLOCK_TIMEOUT_MS = 30_000L
    }
}
