package com.motorboy.ecu.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CellTower
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Usb
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.material.icons.outlined.WifiTethering
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.motorboy.ecu.hardware.EcuNetwork
import com.motorboy.ecu.hardware.WifiConnector
import com.motorboy.ecu.model.ConnectivitySummary
import com.motorboy.ecu.model.HotspotStatus
import com.motorboy.ecu.ui.theme.JetBrainsMonoFamily
import com.motorboy.ecu.ui.theme.MbColors

@Composable
fun ConnectivityStatusCard(
    summary: ConnectivitySummary,
    wifiState: WifiConnector.State?,
    onRequestWifiPermission: () -> Unit,
    onToggleHotspot: () -> Unit,
    onOpenSystemHotspotSettings: () -> Unit,
    onRequestUsbOtgPermission: () -> Unit,
    onRefreshUsbOtg: () -> Unit,
    modifier: Modifier = Modifier
) {
    val ecuSocketActive = EcuNetwork.network != null || wifiState == WifiConnector.State.CONNECTED
    val hotspotActive = summary.hotspotStatus is HotspotStatus.Active ||
        summary.hotspotStatus is HotspotStatus.Starting

    Surface(
        color = MbColors.Surface,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, MbColors.Line),
        modifier = modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "ศูนย์เชื่อมต่อ · OTG · Wi-Fi · เน็ตมือถือ",
                color = MbColors.Text,
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = "แยกท่อเฉพาะ Socket กล่อง ECU เพื่อให้เน็ต 4G/5G ทำงานคู่กันได้โดยไม่หลุด",
                color = MbColors.Dim,
                fontSize = 12.sp
            )

            Spacer(Modifier.height(12.dp))

            // 1. Mobile Cellular Internet Status
            StatusRow(
                icon = Icons.Outlined.CellTower,
                title = "อินเทอร์เน็ตมือถือ (4G/5G)",
                subtitle = when {
                    summary.hasCellularInternet && ecuSocketActive ->
                        "ทำงานคู่กับ Wi-Fi กล่องได้โดยไม่ชนกัน"
                    summary.hasCellularInternet ->
                        "พร้อมใช้งาน (Cellular Keep-Alive)"
                    summary.hasInternet ->
                        "ออนไลน์ผ่านเครือข่ายหลัก"
                    else ->
                        "ยังไม่พบสัญญาณอินเทอร์เน็ต"
                },
                badgeText = if (summary.hasCellularInternet || summary.hasInternet) "ONLINE" else "OFFLINE",
                badgeColor = if (summary.hasCellularInternet || summary.hasInternet) MbColors.Success else MbColors.Dim
            )

            Spacer(Modifier.height(10.dp))

            // 2. Wi-Fi Client Permission & Coexistence
            StatusRow(
                icon = Icons.Outlined.Wifi,
                title = "สิทธิ์รับ Wi-Fi กล่อง (192.168.4.1)",
                subtitle = if (summary.wifiPermissionGranted) {
                    if (ecuSocketActive) "ผูก Socket เฉพาะกล่องแล้ว (ไม่แย่งเน็ตหลัก)"
                    else "อนุญาตสิทธิ์แล้ว · พร้อมเชื่อมกล่อง"
                } else {
                    "ยังไม่อนุญาตสิทธิ์ Wi-Fi / อุปกรณ์ใกล้เคียง"
                },
                badgeText = if (summary.wifiPermissionGranted) "GRANTED" else "NEED PERM",
                badgeColor = if (summary.wifiPermissionGranted) MbColors.Cyan else MbColors.Orange
            )

            if (!summary.wifiPermissionGranted) {
                Spacer(Modifier.height(8.dp))
                OutlinedButton(
                    onClick = onRequestWifiPermission,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MbColors.Orange),
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 48.dp)
                        .testTag("grant_wifi_permission_button")
                ) {
                    Text("อนุญาตสิทธิ์ Wi-Fi / ตำแหน่ง", color = MbColors.Orange, fontSize = 13.sp)
                }
            }

            Spacer(Modifier.height(10.dp))

            // 3. Wi-Fi Sharing (Local Hotspot / System Tethering)
            val hsSubtitle = when (val hs = summary.hotspotStatus) {
                HotspotStatus.Off -> "ปิดอยู่ · เปิดแชร์เฉพาะจุดได้ไม่ตัดเน็ตมือถือ"
                HotspotStatus.Starting -> "กำลังเปิดจุดแชร์ Wi-Fi…"
                is HotspotStatus.Active -> {
                    if (hs.passphrase.isNotBlank()) "SSID: ${hs.ssid} · Pass: ${hs.passphrase}"
                    else "SSID: ${hs.ssid}"
                }
                is HotspotStatus.Error -> hs.message
            }
            val hsBadge = when (summary.hotspotStatus) {
                is HotspotStatus.Active -> "SHARING" to MbColors.Cyan
                HotspotStatus.Starting -> "STARTING" to MbColors.Orange
                is HotspotStatus.Error -> "CONFLICT" to MbColors.Danger
                HotspotStatus.Off -> "OFF" to MbColors.Dim
            }

            StatusRow(
                icon = Icons.Outlined.WifiTethering,
                title = "แชร์ Wi-Fi (Hotspot)",
                subtitle = hsSubtitle,
                badgeText = hsBadge.first,
                badgeColor = hsBadge.second
            )

            Spacer(Modifier.height(8.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = onToggleHotspot,
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (hotspotActive) MbColors.Danger else MbColors.Surface2,
                        contentColor = if (hotspotActive) Color.White else MbColors.Cyan
                    ),
                    border = BorderStroke(1.dp, if (hotspotActive) MbColors.Danger else MbColors.Cyan),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("toggle_hotspot_button")
                ) {
                    Text(
                        text = if (hotspotActive) "หยุดแชร์ Wi-Fi" else "เปิดแชร์ Wi-Fi",
                        fontSize = 12.sp,
                        maxLines = 1
                    )
                }
                OutlinedButton(
                    onClick = onOpenSystemHotspotSettings,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MbColors.Line),
                    modifier = Modifier
                        .heightIn(min = 48.dp)
                        .testTag("open_hotspot_settings_button")
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Settings,
                        contentDescription = "ตั้งค่า Hotspot ระบบ",
                        tint = MbColors.Steel,
                        modifier = Modifier.size(18.dp)
                    )
                    Spacer(Modifier.size(6.dp))
                    Text("ตั้งค่าระบบ", color = MbColors.Text, fontSize = 12.sp, maxLines = 1)
                }
            }

            Spacer(Modifier.height(10.dp))

            // 4. USB OTG Host & Permissions
            val otgCount = summary.usbDevices.size
            val otgAllGranted = otgCount > 0 && summary.usbDevices.all { it.hasPermission }
            val otgBadge = when {
                !summary.usbHostSupported -> "UNSUPPORTED" to MbColors.Danger
                otgCount == 0 -> "NO DEVICE" to MbColors.Dim
                otgAllGranted -> "READY ($otgCount)" to MbColors.Success
                else -> "ASK PERM" to MbColors.Orange
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(modifier = Modifier.weight(1f)) {
                    StatusRow(
                        icon = Icons.Outlined.Usb,
                        title = "USB OTG Host (สายจูน / แฟลชไดรฟ์)",
                        subtitle = when {
                            !summary.usbHostSupported -> "อุปกรณ์นี้ไม่รองรับ USB OTG Host"
                            otgCount == 0 -> "ยังไม่พบอุปกรณ์ OTG เสียบอยู่"
                            else -> summary.usbDevices.joinToString("\n") { d ->
                                val perm = if (d.hasPermission) "อนุญาตแล้ว" else "รออนุญาต"
                                "• ${d.label} ($perm)"
                            }
                        },
                        badgeText = otgBadge.first,
                        badgeColor = otgBadge.second
                    )
                }
                IconButton(
                    onClick = onRefreshUsbOtg,
                    modifier = Modifier.testTag("refresh_otg_button")
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Refresh,
                        contentDescription = "สแกนอุปกรณ์ USB OTG ใหม่",
                        tint = MbColors.Cyan
                    )
                }
            }

            if (summary.usbHostSupported && summary.usbDevices.any { !it.hasPermission }) {
                Spacer(Modifier.height(8.dp))
                Button(
                    onClick = onRequestUsbOtgPermission,
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MbColors.Orange,
                        contentColor = MbColors.Bg
                    ),
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 48.dp)
                        .testTag("request_otg_permission_button")
                ) {
                    Text("ขอสิทธิ์เข้าถึง USB OTG", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                }
            }
        }
    }
}

@Composable
private fun StatusRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    badgeText: String,
    badgeColor: Color
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(MbColors.Surface2)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Icon(
            imageVector = icon,
            contentDescription = title,
            tint = badgeColor,
            modifier = Modifier.size(20.dp)
        )
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                color = MbColors.Text,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold
            )
            Spacer(Modifier.height(2.dp))
            Text(
                text = subtitle,
                color = MbColors.Dim,
                fontSize = 11.sp,
                lineHeight = 15.sp
            )
        }
        Surface(
            color = badgeColor.copy(alpha = 0.14f),
            shape = RoundedCornerShape(6.dp),
            border = BorderStroke(1.dp, badgeColor.copy(alpha = 0.45f))
        ) {
            Text(
                text = badgeText,
                color = badgeColor,
                fontFamily = JetBrainsMonoFamily,
                fontSize = 9.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(horizontal = 6.dp, vertical = 3.dp)
            )
        }
    }
}
