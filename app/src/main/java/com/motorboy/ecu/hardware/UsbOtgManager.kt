package com.motorboy.ecu.hardware

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import androidx.core.content.ContextCompat
import com.motorboy.ecu.model.UsbOtgDeviceInfo
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Monitors USB OTG host devices (CH340/CP210x/FTDI serial adapters & USB storage)
 * and handles Android runtime USB permission grants cleanly.
 */
class UsbOtgManager(context: Context) {

    private val ctx = context.applicationContext
    private val usbManager = ctx.getSystemService(Context.USB_SERVICE) as? UsbManager
    private val hostSupported = ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_USB_HOST)

    private val _devices = MutableStateFlow<List<UsbOtgDeviceInfo>>(emptyList())
    val devices: StateFlow<List<UsbOtgDeviceInfo>> = _devices.asStateFlow()

    val isHostSupported: Boolean get() = hostSupported
    private var registered = false

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_USB_PERMISSION,
                UsbManager.ACTION_USB_DEVICE_ATTACHED,
                UsbManager.ACTION_USB_DEVICE_DETACHED -> refresh()
            }
        }
    }

    fun start() {
        if (!registered) {
            val filter = IntentFilter().apply {
                addAction(ACTION_USB_PERMISSION)
                addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
                addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
            }
            ContextCompat.registerReceiver(
                ctx,
                usbReceiver,
                filter,
                ContextCompat.RECEIVER_NOT_EXPORTED
            )
            registered = true
        }
        refresh()
    }

    fun refresh() {
        val mgr = usbManager
        if (!hostSupported || mgr == null) {
            _devices.value = emptyList()
            return
        }
        _devices.value = mgr.deviceList.values
            .sortedBy { it.deviceName }
            .map { dev ->
                UsbOtgDeviceInfo(
                    deviceName = dev.deviceName,
                    vendorId = dev.vendorId,
                    productId = dev.productId,
                    label = describeUsbDevice(dev),
                    hasPermission = mgr.hasPermission(dev)
                )
            }
    }

    fun requestPermissionForFirstPending(): Boolean {
        val mgr = usbManager ?: return false
        val target = mgr.deviceList.values.firstOrNull { !mgr.hasPermission(it) } ?: return false
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(ctx.packageName)
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        } else {
            PendingIntent.FLAG_UPDATE_CURRENT
        }
        val pi = PendingIntent.getBroadcast(ctx, 0, intent, flags)
        mgr.requestPermission(target, pi)
        return true
    }

    fun deviceByName(name: String): UsbDevice? =
        usbManager?.deviceList?.values?.firstOrNull { it.deviceName == name }

    fun hasPermissionFor(device: UsbDevice): Boolean = usbManager?.hasPermission(device) == true

    /** Ask the system for permission to use one specific USB device (grants asynchronously). */
    fun requestPermissionFor(device: UsbDevice): Boolean {
        val mgr = usbManager ?: return false
        if (mgr.hasPermission(device)) return true
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(ctx.packageName)
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        } else {
            PendingIntent.FLAG_UPDATE_CURRENT
        }
        val pi = PendingIntent.getBroadcast(ctx, device.deviceName.hashCode(), intent, flags)
        mgr.requestPermission(device, pi)
        return false
    }

    fun release() {
        if (registered) {
            runCatching { ctx.unregisterReceiver(usbReceiver) }
            registered = false
        }
    }

    private fun describeUsbDevice(dev: UsbDevice): String {
        val chip = when (dev.vendorId) {
            0x1A86 -> "CH340/CH341 Serial"
            0x10C4 -> "CP210x UART"
            0x0403 -> "FTDI USB-Serial"
            0x067B -> "Prolific PL2303"
            0x303A -> "Espressif USB"
            0x2341 -> "Arduino USB"
            else -> {
                val hasMassStorage = (0 until dev.interfaceCount).any {
                    dev.getInterface(it).interfaceClass == UsbConstants.USB_CLASS_MASS_STORAGE
                }
                if (hasMassStorage) "USB Storage" else dev.productName ?: "USB OTG Device"
            }
        }
        return "%s (%04X:%04X)".format(chip, dev.vendorId, dev.productId)
    }

    companion object {
        private const val ACTION_USB_PERMISSION = "com.motorboy.ecu.USB_PERMISSION"
    }
}
