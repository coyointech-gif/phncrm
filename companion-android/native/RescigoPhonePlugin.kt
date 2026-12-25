package `in`.rescigo.phonecrm

import android.Manifest
import android.app.role.RoleManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.CallLog
import android.provider.Settings
import android.telephony.SubscriptionInfo
import android.telephony.SubscriptionManager
import androidx.core.content.ContextCompat
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback
import com.getcapacitor.annotation.ActivityCallback
import androidx.activity.result.ActivityResult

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
        Permission(
            alias = "callPhone",
            strings = [Manifest.permission.CALL_PHONE],
        ),
    ],
)
class RescigoPhonePlugin : Plugin() {

    // ── Default phone app (ROLE_DIALER) + live call bridge ────────
    private val callListener: (org.json.JSONObject) -> Unit = { ev ->
        notifyListeners("callState", JSObject.fromJSONObject(ev), true)
    }

    override fun load() {
        installCrashRecorder(context.applicationContext)
        RescigoInCallService.listeners.add(callListener)
    }

    override fun handleOnDestroy() {
        RescigoInCallService.listeners.remove(callListener)
        super.handleOnDestroy()
    }

    /** Last native crash (stack trace) saved by RescigoCrashHandler; cleared once read. */
    @PluginMethod
    fun lastCrash(call: PluginCall) {
        val p = context.getSharedPreferences("RescigoCrash", Context.MODE_PRIVATE)
        val txt = p.getString("last", null)
        val at = p.getLong("at", 0L)
        if (txt != null) p.edit().clear().apply()
        val pi = runCatching { context.packageManager.getPackageInfo(context.packageName, 0) }.getOrNull()
        call.resolve(JSObject().put("crash", txt).put("at", at).put("version", pi?.versionName ?: "")
            .put("android", Build.VERSION.SDK_INT).put("device", "${Build.MANUFACTURER} ${Build.MODEL}"))
    }

    @PluginMethod
    fun notificationsEnabled(call: PluginCall) {
        call.resolve(JSObject().put("granted", androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled()))
    }

    @PluginMethod
    fun openNotificationSettings(call: PluginCall) {
        val i = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(i)
        call.resolve(JSObject().put("prompted", true))
    }

    @PluginMethod
    fun isDefaultDialer(call: PluginCall) {
        val tm = context.getSystemService(Context.TELECOM_SERVICE) as android.telecom.TelecomManager
        call.resolve(JSObject().put("supported", Build.VERSION.SDK_INT >= Build.VERSION_CODES.M)
            .put("granted", tm.defaultDialerPackage == context.packageName))
    }

    @PluginMethod
    fun requestDialerRole(call: PluginCall) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val rm = context.getSystemService(RoleManager::class.java)
                if (rm == null || !rm.isRoleAvailable(RoleManager.ROLE_DIALER)) {
                    call.resolve(JSObject().put("supported", false).put("reason", "role_unavailable")); return
                }
                if (rm.isRoleHeld(RoleManager.ROLE_DIALER)) { call.resolve(JSObject().put("granted", true)); return }
                // The role prompt only works when started *for result* (it needs the calling package).
                startActivityForResult(call, rm.createRequestRoleIntent(RoleManager.ROLE_DIALER), "dialerRoleResult")
            } else {
                val i = Intent(android.telecom.TelecomManager.ACTION_CHANGE_DEFAULT_DIALER)
                    .putExtra(android.telecom.TelecomManager.EXTRA_CHANGE_DEFAULT_DIALER_PACKAGE_NAME, context.packageName)
                startActivityForResult(call, i, "dialerRoleResult")
            }
        } catch (t: Throwable) {
            call.reject("Cannot request default phone app: ${t.message}")
        }
    }

    @ActivityCallback
    private fun dialerRoleResult(call: PluginCall?, result: ActivityResult) {
        val tm = context.getSystemService(Context.TELECOM_SERVICE) as android.telecom.TelecomManager
        call?.resolve(JSObject().put("granted", tm.defaultDialerPackage == context.packageName).put("resultCode", result.resultCode))
    }

    @PluginMethod
    fun openDefaultAppsSettings(call: PluginCall) {
        val i = Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { context.startActivity(i) }.onFailure { openAppSettingsInternal() }
        call.resolve(JSObject().put("prompted", true))
    }

    @PluginMethod
    fun openAppSettings(call: PluginCall) { openAppSettingsInternal(); call.resolve(JSObject().put("prompted", true)) }

    private fun openAppSettingsInternal() {
        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    @PluginMethod
    fun callLogPermission(call: PluginCall) {
        val g = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CALL_LOG) == PackageManager.PERMISSION_GRANTED
        call.resolve(JSObject().put("granted", g).put("native_v", 2))
    }

    @PluginMethod
    fun callControl(call: PluginCall) {
        val action = call.getString("action") ?: run { call.reject("action required"); return }
        val err = RescigoInCallService.control(action, call.getString("call_key"))
        if (err == null) call.resolve(JSObject().put("ok", true)) else call.resolve(JSObject().put("ok", false).put("error", err))
    }

    @PluginMethod
    fun activeCall(call: PluginCall) {
        val snap = RescigoInCallService.snapshot()
        call.resolve(JSObject().put("call", if (snap == null) null else JSObject.fromJSONObject(snap)))
    }

    @PluginMethod
    fun placeCall(call: PluginCall) {
        val number = call.getString("number") ?: run { call.reject("number required"); return }
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            requestPermissionForAlias("callPhone", call, "placeCallAfterPerm"); return
        }
        doPlaceCall(call, number)
    }

    @PermissionCallback
    private fun placeCallAfterPerm(call: PluginCall) {
        if (getPermissionState("callPhone") != com.getcapacitor.PermissionState.GRANTED) { call.reject("Phone permission denied"); return }
        doPlaceCall(call, call.getString("number") ?: "")
    }

    private fun doPlaceCall(call: PluginCall, number: String) {
        val tm = context.getSystemService(Context.TELECOM_SERVICE) as android.telecom.TelecomManager
        try {
            tm.placeCall(Uri.fromParts("tel", number, null), android.os.Bundle())
            call.resolve(JSObject().put("ok", true))
        } catch (t: SecurityException) {
            openDialerFallback(number); call.resolve(JSObject().put("ok", true).put("fallback", "dialer"))
        }
    }

    private fun openDialerFallback(number: String) {
        context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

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
        // Iter 211 — request SIM slot info alongside the basic columns so
        // the JS Home tab can badge each call with SIM 1 / SIM 2. The
        // PHONE_ACCOUNT_ID column has been available since API 21.
        val projection = arrayOf(
            CallLog.Calls.NUMBER, CallLog.Calls.TYPE,
            CallLog.Calls.DATE,   CallLog.Calls.DURATION,
            CallLog.Calls.CACHED_NAME,
            CallLog.Calls.PHONE_ACCOUNT_ID,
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
                    put("phone_account_id", it.getString(5))
                    // subscription_id is what SubscriptionManager returns
                    // for the same SIM — the two are usually equal on
                    // stock Android but some OEMs prefix account_ids so
                    // we surface both and let JS pick.
                    put("subscription_id", it.getString(5))
                }
                out.put(row)
            }
        }
        call.resolve(JSObject().put("rows", out))
    }

    // ── listSims() — enumerate active SIMs (Iter 211) ─────────────
    // Returns:
    //   { sims: [{ slot, subscription_id, display_name, carrier_name,
    //              phone_number? }] }
    // phone_number is only surfaced when the READ_PHONE_NUMBERS
    // permission has been granted (Android 8+); otherwise the field
    // is omitted and the UI shows the carrier + slot only.
    @PluginMethod
    fun listSims(call: PluginCall) {
        val out = JSArray()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.LOLLIPOP_MR1) {
            call.resolve(JSObject().put("sims", out))
            return
        }
        // READ_PHONE_STATE gates the SubscriptionManager on many devices.
        val hasPhoneState = ContextCompat.checkSelfPermission(
            context, Manifest.permission.READ_PHONE_STATE,
        ) == PackageManager.PERMISSION_GRANTED
        if (!hasPhoneState) {
            requestPermissionForAlias("phoneState", call, "listSimsAfterPerm")
            return
        }
        emitSims(call)
    }

    @PermissionCallback
    private fun listSimsAfterPerm(call: PluginCall) {
        emitSims(call)
    }

    private fun emitSims(call: PluginCall) {
        val out = JSArray()
        try {
            val sm = context.getSystemService(Context.TELEPHONY_SUBSCRIPTION_SERVICE)
                as? SubscriptionManager
            val subs: List<SubscriptionInfo> = sm?.activeSubscriptionInfoList ?: emptyList()
            for (s in subs) {
                val row = JSObject().apply {
                    put("subscription_id", s.subscriptionId)
                    put("slot", s.simSlotIndex)
                    put("display_name", s.displayName?.toString())
                    put("carrier_name", s.carrierName?.toString())
                    // number may be blank on Android 10+ unless carrier
                    // has provisioned it — that's expected.
                    val num = try { s.number } catch (_: SecurityException) { null }
                    if (!num.isNullOrBlank()) put("phone_number", num)
                }
                out.put(row)
            }
        } catch (e: SecurityException) {
            // Fall through and return an empty list; the JS layer
            // renders a "SIM info not available" hint.
        }
        call.resolve(JSObject().put("sims", out))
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
        val ok = IncomingCallOverlayService.start(context)
        call.resolve(JSObject().put("started", ok))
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

    // ── Iter 212 · Call-screening role (Android 10+) ──────────────
    // Returns whether we currently hold ROLE_CALL_SCREENING (a.k.a.
    // "Caller ID & spam app" in Android Settings).
    @PluginMethod
    fun hasCallScreeningRole(call: PluginCall) {
        val ok = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val rm = context.getSystemService(RoleManager::class.java)
            rm?.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING) == true &&
                rm.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
        } else false
        call.resolve(
            JSObject()
                .put("supported", Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
                .put("granted", ok),
        )
    }

    // Kicks off the system dialog: "Set Rescigo Phone as your caller
    // ID & spam app?". Only supported on Android 10+; older devices
    // resolve with `supported=false` and JS hides the button.
    @PluginMethod
    fun requestCallScreeningRole(call: PluginCall) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            call.resolve(JSObject().put("supported", false)); return
        }
        val rm = context.getSystemService(RoleManager::class.java)
        if (rm == null || !rm.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING)) {
            call.resolve(JSObject().put("supported", false)
                .put("reason", "role_unavailable"))
            return
        }
        if (rm.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)) {
            call.resolve(JSObject().put("supported", true).put("granted", true))
            return
        }
        try {
            val intent = rm.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
            call.resolve(JSObject().put("supported", true).put("prompted", true))
        } catch (t: Throwable) {
            call.reject("Cannot request role: ${t.message}")
        }
    }

    // ── Iter 212 · Default handler for tel: links ────────────────
    // Opens Android Settings → Default apps → Opening links, focused
    // on our package. From there the user picks Rescigo Phone as the
    // handler for phone numbers. Works on API 24+ (older versions
    // fall back to the generic App Info screen).
    @PluginMethod
    fun requestTelHandlerDefault(call: PluginCall) {
        val intents = mutableListOf<Intent>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            intents.add(
                Intent(Settings.ACTION_APP_OPEN_BY_DEFAULT_SETTINGS)
                    .setData(Uri.parse("package:${context.packageName}")),
            )
        }
        // Generic app-details screen fallback — every Android version
        // has this and the user can tap "Open by default" from there.
        intents.add(
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
                .setData(Uri.parse("package:${context.packageName}")),
        )
        for (i in intents) {
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            try { context.startActivity(i); call.resolve(JSObject().put("ok", true)); return }
            catch (_: Throwable) { /* try next fallback */ }
        }
        call.reject("Cannot open default-apps settings on this device")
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
