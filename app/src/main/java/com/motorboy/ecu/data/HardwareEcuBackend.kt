package com.motorboy.ecu.data

import com.motorboy.ecu.hardware.EcuApiClient
import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import com.motorboy.ecu.model.DtcCode
import com.motorboy.ecu.model.EcuStatus
import com.motorboy.ecu.model.LiveMapChannel
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.SavedFileKind

/**
 * Real ESP8266 Wi-Fi hardware backend delegating to [EcuApiClient].
 */
class HardwareEcuBackend(private val api: EcuApiClient) : EcuBackend {
    override suspend fun getStatus(): EcuStatus = api.getStatus()
    override suspend fun getLive(sinceSeq: Long): LiveTelemetry = api.getLive(sinceSeq)
    override suspend fun connectEcu() = api.connectEcu()
    override suspend fun setLiveMode(on: Boolean) = api.setLiveMode(on)
    override suspend fun readDtc(): List<DtcCode> = api.readDtc()
    override suspend fun clearDtc() = api.clearDtc()
    override suspend fun uploadBin(fileName: String, bytes: ByteArray): Pair<Long, Int> = api.uploadBin(fileName, bytes)
    override suspend fun checksum(fix: Boolean, algo: ChecksumAlgo): ChecksumReport = api.checksum(fix, algo)
    override suspend fun startDump() = api.startDump()
    override suspend fun startFlash(recovery: Boolean) = api.startFlash(recovery)
    override suspend fun abortJob() = api.abortJob()
    override suspend fun saveFileToDownloads(kind: SavedFileKind): String = api.downloadToDevice(kind)
    override suspend fun getLiveMap(): List<LiveMapChannel> = api.getLiveMap()
    override suspend fun saveLiveMap(channels: List<LiveMapChannel>) = api.saveLiveMap(channels)
}
