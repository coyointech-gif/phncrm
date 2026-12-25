package `in`.rescigo.phonecrm

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import android.telephony.PhoneStateListener
import android.telephony.TelephonyManager
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.*
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Iter 143 — Incoming call overlay.
 *
 * Runs as a foreground service, listens for phone-state changes and,
 * on RINGING, floats a small window with the caller's Rescigo profile
 * on top of the dialer. Uses SYSTEM_ALERT_WINDOW so the user must
 * grant "Display over other apps" once from Settings.
 */
class IncomingCallOverlayService : Service() {

    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private lateinit var wm: WindowManager
    private var overlay: View? = null
    private val http = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(4, TimeUnit.SECONDS)
        .build()

    override fun onCreate() {
        super.onCreate()
        installCrashRecorder(applicationContext)
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIF_ID, buildNotification(), android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(NOTIF_ID, buildNotification())
            }
        } catch (t: Throwable) {
            stopSelf(); return
        }
        if (androidx.core.content.ContextCompat.checkSelfPermission(this, android.Manifest.permission.READ_PHONE_STATE)
            != android.content.pm.PackageManager.PERMISSION_GRANTED) { stopSelf(); return }
        val tm = getSystemService(Context.TELEPHONY_SERVICE) as TelephonyManager
        try { tm.listen(object : PhoneStateListener() {
            override fun onCallStateChanged(state: Int, phoneNumber: String?) {
                when (state) {
                    TelephonyManager.CALL_STATE_RINGING ->
                        phoneNumber?.let { onRinging(it) }
                    TelephonyManager.CALL_STATE_IDLE -> removeOverlay()
                }
            }
        }, PhoneStateListener.LISTEN_CALL_STATE) } catch (t: Throwable) { stopSelf() }
    }

    private fun onRinging(number: String) {
        scope.launch {
            val profile = fetchCustomer(number)
            withContext(Dispatchers.Main) { showOverlay(number, profile) }
        }
    }

    private fun fetchCustomer(number: String): JSONObject? {
        val prefs = getSharedPreferences("RescigoPhonePrefs", Context.MODE_PRIVATE)
        val base = prefs.getString("base_url", "https://rescigo.in") ?: return null
        val token = prefs.getString("token", null) ?: return null
        val req = Request.Builder()
            .url("$base/api/customers?q=$number&limit=1")
            .header("Authorization", "Bearer $token")
            .build()
        return try {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return null
                val arr = resp.body?.string() ?: return null
                val first = org.json.JSONArray(arr).takeIf { it.length() > 0 }?.getJSONObject(0)
                first
            }
        } catch (_: Exception) { null }
    }

    private fun showOverlay(number: String, profile: JSONObject?) {
        removeOverlay()
        if (!Settings.canDrawOverlays(this)) return  // permission not granted yet
        val v = LayoutInflater.from(this).inflate(R.layout.overlay_incoming, null)
        v.findViewById<TextView>(R.id.overlay_name).text =
            profile?.optString("name")?.ifEmpty { number } ?: number
        v.findViewById<TextView>(R.id.overlay_sub).text = buildString {
            append(number)
            profile?.optString("customer_code")?.let { if (it.isNotEmpty()) append(" · $it") }
        }
        val type =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
            else
                @Suppress("DEPRECATION")
                WindowManager.LayoutParams.TYPE_SYSTEM_ALERT
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            type,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        )
        lp.gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
        lp.y = 120
        wm.addView(v, lp)
        overlay = v
    }

    private fun removeOverlay() {
        overlay?.let { try { wm.removeView(it) } catch (_: Exception) {} }
        overlay = null
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int) = START_NOT_STICKY
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        removeOverlay()
        scope.cancel()
        super.onDestroy()
    }

    private fun buildNotification(): Notification {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ch = NotificationChannel(
                CHANNEL_ID, "Rescigo Phone Overlay",
                NotificationManager.IMPORTANCE_MIN,
            ).apply { setShowBadge(false) }
            nm.createNotificationChannel(ch)
        }
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Rescigo Phone")
            .setContentText("Watching for incoming calls")
            .setSmallIcon(android.R.drawable.stat_notify_more)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .build()
    }

    companion object {
        private const val NOTIF_ID = 1717
        private const val CHANNEL_ID = "rescigo_phone_overlay"
        fun start(ctx: Context): Boolean = runCatching {
            val i = Intent(ctx, IncomingCallOverlayService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) ctx.startForegroundService(i)
            else ctx.startService(i)
        }.isSuccess
        fun requestOverlayPermission(ctx: Context) {
            if (!Settings.canDrawOverlays(ctx)) {
                val i = Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:${ctx.packageName}"),
                ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                ctx.startActivity(i)
            }
        }
    }
}
