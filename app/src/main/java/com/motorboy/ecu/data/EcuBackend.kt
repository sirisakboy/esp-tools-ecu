package com.motorboy.ecu.data

import com.motorboy.ecu.model.ChecksumAlgo
import com.motorboy.ecu.model.ChecksumReport
import com.motorboy.ecu.model.DemoConfig
import com.motorboy.ecu.model.DtcCode
import com.motorboy.ecu.model.EcuStatus
import com.motorboy.ecu.model.LiveMapChannel
import com.motorboy.ecu.model.LiveTelemetry
import com.motorboy.ecu.model.SavedFileKind

/**
 * Abstraction shared by Demo Simulator and Real ESP8266 Hardware backends.
 */
interface EcuBackend {
    suspend fun getStatus(): EcuStatus
    suspend fun getLive(sinceSeq: Long): LiveTelemetry
    suspend fun connectEcu()
    suspend fun setLiveMode(on: Boolean)
    suspend fun readDtc(): List<DtcCode>
    suspend fun clearDtc()
    suspend fun uploadBin(fileName: String, bytes: ByteArray): Pair<Long, Int>
    suspend fun checksum(fix: Boolean, algo: ChecksumAlgo): ChecksumReport
    suspend fun startDump()
    suspend fun startFlash(recovery: Boolean)
    suspend fun abortJob()
    suspend fun saveFileToDownloads(kind: SavedFileKind): String
    suspend fun getLiveMap(): List<LiveMapChannel>
    suspend fun saveLiveMap(channels: List<LiveMapChannel>)
    fun updateDemoConfig(config: DemoConfig) {}
    fun resetDemo() {}
}
