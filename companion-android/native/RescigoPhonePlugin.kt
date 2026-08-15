package `in`.rescigo.phonecrm

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.CallLog
import android.provider.Settings
import androidx.core.content.ContextCompat
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback

/**
 * Iter 146 · Rescigo Phone native bridge.
 *
 * Exposes 5 methods to the WebView so `src/main.jsx` can:
 *   • list()             — read the device's CallLog (READ_CALL_LOG)
 *   • saveAuth()         — persist base_url + JWT to SharedPreferences
 *                          so IncomingCallOverlayService can call the
 *                          backend without a round-trip through JS
 *   • startOverlay()     — launch the foreground service that draws
 *                          the caller-ID card
 *   • openDialer()       — hand over a number to Android's dialer
 *   • requestOverlay()   — bounce the user to "Draw over other apps"
 */
@CapacitorPlugin(
    name = "RescigoPhone",
    permissions = [
        Permission(
            alias = "callLog",
            strings = [Manifest.permission.READ_CALL_LOG],
        ),
        Permission(
            alias = "phoneState",
            strings = [Manifest.permission.READ_PHONE_STATE],
        ),
    ],
)
class RescigoPhonePlugin : Plugin() {

    // ── list() ────────────────────────────────────────────────────
    @PluginMethod
    fun list(call: PluginCall) {
        val granted = ContextCompat.checkSelfPermission(
            context, Manifest.permission.READ_CALL_LOG,
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            requestPermissionForAlias("callLog", call, "listAfterPerm")
            return
        }
        emitCallLog(call)
    }

    @PermissionCallback
    private fun listAfterPerm(call: PluginCall) {
        val granted = ContextCompat.checkSelfPermission(
            context, Manifest.permission.READ_CALL_LOG,
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            call.reject("READ_CALL_LOG permission denied")
            return
        }
        emitCallLog(call)
    }

    private fun emitCallLog(call: PluginCall) {
        val since = call.getString("since")?.toLongOrNull() ?: 0L
        val limit = call.getInt("limit") ?: 200
        val out = JSArray()
        val projection = arrayOf(
            CallLog.Calls.NUMBER, CallLog.Calls.TYPE,
            CallLog.Calls.DATE,   CallLog.Calls.DURATION,
            CallLog.Calls.CACHED_NAME,
        )
        val cursor = try {
            context.contentResolver.query(
                CallLog.Calls.CONTENT_URI, projection,
                "${CallLog.Calls.DATE} > ?", arrayOf(since.toString()),
                "${CallLog.Calls.DATE} DESC LIMIT $limit",
            )
        } catch (e: SecurityException) {
            call.reject("READ_CALL_LOG denied at query time: ${e.message}")
            return
        } ?: run { call.reject("Unable to open CallLog cursor"); return }
        cursor.use {
            while (it.moveToNext()) {
                val row = JSObject().apply {
                    put("number",   it.getString(0) ?: "")
                    put("type",     it.getInt(1))
                    put("date",     it.getLong(2))
                    put("duration", it.getInt(3))
                    put("name",     it.getString(4))
                }
                out.put(row)
            }
        }
        call.resolve(JSObject().put("rows", out))
    }

    // ── saveAuth() ────────────────────────────────────────────────
    @PluginMethod
    fun saveAuth(call: PluginCall) {
        val base = call.getString("base_url") ?: "https://rescigo.in"
        val token = call.getString("token") ?: ""
        val prefs = context.getSharedPreferences(
            "RescigoPhonePrefs", Context.MODE_PRIVATE,
        )
        prefs.edit()
            .putString("base_url", base)
            .putString("token", token)
            .apply()
        call.resolve(JSObject().put("ok", true))
    }

    // ── startOverlay() ────────────────────────────────────────────
    @PluginMethod
    fun startOverlay(call: PluginCall) {
        if (!Settings.canDrawOverlays(context)) {
            call.resolve(
                JSObject().put("started", false)
                    .put("reason", "overlay_permission_missing"),
            )
            return
        }
        IncomingCallOverlayService.start(context)
        call.resolve(JSObject().put("started", true))
    }

    // ── requestOverlay() ──────────────────────────────────────────
    @PluginMethod
    fun requestOverlay(call: PluginCall) {
        if (Settings.canDrawOverlays(context)) {
            call.resolve(JSObject().put("granted", true))
            return
        }
        val i = Intent(
            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            Uri.parse("package:${context.packageName}"),
        ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(i)
        call.resolve(JSObject().put("granted", false).put("prompted", true))
    }

    // ── openDialer() ──────────────────────────────────────────────
    @PluginMethod
    fun openDialer(call: PluginCall) {
        val number = call.getString("number")
            ?: run { call.reject("number required"); return }
        val intent = Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
        call.resolve(JSObject().put("ok", true))
    }

    // ── hasOverlayPermission() — quick probe for JS ───────────────
    @PluginMethod
    fun hasOverlayPermission(call: PluginCall) {
        call.resolve(
            JSObject().put(
                "granted",
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M)
                    Settings.canDrawOverlays(context) else true,
            ),
        )
    }

    // ── checkVersion() — return installed versionCode / versionName
    //     so the JS updater can compare against the latest GitHub
    //     release manifest and decide whether to prompt.
    @PluginMethod
    fun checkVersion(call: PluginCall) {
        try {
            val pi = context.packageManager.getPackageInfo(context.packageName, 0)
            val vc = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P)
                pi.longVersionCode else pi.versionCode.toLong()
            call.resolve(
                JSObject()
                    .put("versionCode", vc)
                    .put("versionName", pi.versionName ?: "")
                    .put("packageName", context.packageName),
            )
        } catch (e: Exception) {
            call.reject("Cannot read package info: ${e.message}")
        }
    }

    // ── installApk(url) — download an APK to app cache and launch
    //     Android's package installer so the user can approve the
    //     silent-update. Assumes the signature matches the currently
    //     installed release (Play Store update semantics).
    @PluginMethod
    fun installApk(call: PluginCall) {
        val url = call.getString("url")
        if (url.isNullOrBlank()) { call.reject("url required"); return }
        Thread {
            try {
                val outFile = java.io.File(context.cacheDir, "rescigo-update.apk")
                val client = okhttp3.OkHttpClient.Builder()
                    .connectTimeout(20, java.util.concurrent.TimeUnit.SECONDS)
                    .readTimeout(120, java.util.concurrent.TimeUnit.SECONDS)
                    .build()
                val req = okhttp3.Request.Builder().url(url).build()
                client.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful)
                        throw java.io.IOException("HTTP ${resp.code}")
                    resp.body?.byteStream()?.use { inp ->
                        outFile.outputStream().use { out -> inp.copyTo(out) }
                    } ?: throw java.io.IOException("empty response body")
                }
                // Launch Android's package installer via FileProvider so it
                // works on Android 7+ (Nougat).
                val authority = "${context.packageName}.fileprovider"
                val uri = androidx.core.content.FileProvider.getUriForFile(
                    context, authority, outFile,
                )
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, "application/vnd.android.package-archive")
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                context.startActivity(intent)
                call.resolve(JSObject().put("launched", true))
            } catch (e: Exception) {
                call.reject("Update download failed: ${e.message}")
            }
        }.start()
    }
}
