package com.motorboy.ecu

import android.graphics.Bitmap
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import java.io.ByteArrayInputStream

/**
 * App-exclusive WebView: every request to the ECU is re-issued with the secret
 * X-MotorBoy-App header through the bound Wi-Fi network. Any other host is blocked.
 */
class SecureWebViewClient(
    private val onPage: (started: Boolean) -> Unit
) : WebViewClient() {

    private fun reply(code: Int, reason: String, body: String) = WebResourceResponse(
        "text/plain", "utf-8", code, reason, mapOf("Cache-Control" to "no-store"),
        ByteArrayInputStream(body.toByteArray())
    )

    private fun currentHost(): String = Uri.parse(Ecu.base).host ?: Ecu.host

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val uri = request.url
        if (uri.host != currentHost()) return reply(403, "Blocked", "blocked")
        // Non-GET requests (fetch POST/upload) are not interceptable; the page JS adds the header itself.
        if (!request.method.equals("GET", ignoreCase = true)) return null
        return try {
            val path = (uri.encodedPath ?: "/") + (uri.encodedQuery?.let { "?$it" } ?: "")
            val conn = Ecu.open(path)
            val code = conn.responseCode
            val stream = if (code >= 400) conn.errorStream else conn.inputStream
            val ct = conn.contentType ?: "application/octet-stream"
            val mime = ct.substringBefore(';').trim()
            val enc = Regex("charset=([^;]+)", RegexOption.IGNORE_CASE).find(ct)?.groupValues?.get(1)?.trim() ?: "utf-8"
            val reason = conn.responseMessage?.takeIf { it.isNotBlank() } ?: "OK"
            WebResourceResponse(
                mime, enc, code, reason, mapOf("Cache-Control" to "no-store"),
                stream ?: ByteArrayInputStream(ByteArray(0))
            )
        } catch (e: Exception) {
            reply(503, "Unavailable", "ECU unreachable")
        }
    }

    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
        request.url.host != currentHost()

    override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) = onPage(true)
    override fun onPageFinished(view: WebView, url: String?) = onPage(false)
}
