package `in`.rescigo.phonecrm

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.telecom.Call
import android.telecom.CallAudioState
import android.telecom.InCallService
import android.telecom.VideoProfile
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread

/**
 * Rescigo Phone as the default phone app. Android hands every call to this service once the
 * user picks Rescigo Phone as the default calling app (ROLE_DIALER). We:
 *   • keep the live Call objects so JS (and the web CRM, via polled commands) can answer,
 *     end, mute and hold;
 *   • post each state change to POST /api/crm/phone/events with a unique event_id so the web
 *     CRM shows the call live and never creates a second record;
 *   • raise a full-screen notification that opens the in-app call screen.
 * We never record call audio.
 */
class RescigoInCallService : InCallService() {

    override fun onCreate() { super.onCreate(); installCrashRecorder(applicationContext); instance = this }
    override fun onDestroy() { instance = null; super.onDestroy() }

    override fun onCallAdded(call: Call) {
        super.onCallAdded(call)
        val key = UUID.randomUUID().toString()
        keys[call] = key
        call.registerCallback(object : Call.Callback() {
            override fun onStateChanged(c: Call, state: Int) { report(c) }
        })
        report(call)
        runCatching { if (direction(call) == "incoming") showIncoming(call) else launchUi(call) }
    }

    override fun onCallRemoved(call: Call) {
        super.onCallRemoved(call)
        report(call, forceEnd = true)
        keys.remove(call)
        (getSystemService(NOTIFICATION_SERVICE) as NotificationManager).cancel(NOTIF_ID)
    }

    override fun onCallAudioStateChanged(audioState: CallAudioState?) {
        super.onCallAudioStateChanged(audioState)
        val c = current() ?: return
        val muted = audioState?.isMuted == true
        if (muted != lastMuted) { lastMuted = muted; emit(c, if (muted) "muted" else "unmuted") }
    }

    private fun report(call: Call, forceEnd: Boolean = false) {
        val st = when {
            forceEnd -> if (answered.contains(keys[call])) "ended" else if (direction(call) == "incoming") "missed" else "ended"
            else -> when (call.state) {
                Call.STATE_RINGING -> "ringing"
                Call.STATE_DIALING, Call.STATE_CONNECTING, Call.STATE_SELECT_PHONE_ACCOUNT -> "dialing"
                Call.STATE_ACTIVE -> { keys[call]?.let { answered.add(it) }; "active" }
                Call.STATE_HOLDING -> "holding"
                Call.STATE_DISCONNECTED -> if (answered.contains(keys[call]) || direction(call) == "outgoing") "ended" else
                    if (call.details?.disconnectCause?.code == android.telecom.DisconnectCause.REJECTED) "rejected" else "missed"
                else -> return
            }
        }
        if (lastState[keys[call]] == st) return
        lastState[keys[call] ?: return] = st
        emit(call, st)
    }

    private fun emit(call: Call, state: String) {
        val key = keys[call] ?: return
        val ev = JSONObject()
            .put("event_id", UUID.randomUUID().toString())
            .put("call_key", key)
            .put("number", number(call))
            .put("direction", direction(call))
            .put("state", state)
            .put("at", isoNow())
            .put("controls", JSONArray(controls(call)))
        listeners.forEach { runCatching { it(ev) } }
        post(applicationContext, ev)
    }

    private fun showIncoming(call: Call) {
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Incoming calls", NotificationManager.IMPORTANCE_HIGH))
        }
        val pi = PendingIntent.getActivity(this, 1, uiIntent(call), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val b = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        val n = b.setSmallIcon(android.R.drawable.sym_call_incoming)
            .setContentTitle("Incoming call")
            .setContentText(number(call))
            .setCategory(Notification.CATEGORY_CALL)
            .setOngoing(true)
            .setContentIntent(pi)
            .setFullScreenIntent(pi, true)
            .build()
        runCatching { nm.notify(NOTIF_ID, n) }
        launchUi(call)
    }

    private fun uiIntent(call: Call) = Intent(this, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        .putExtra("rescigo_call", true)
        .putExtra("rescigo_call_key", keys[call])

    private fun launchUi(call: Call) { runCatching { startActivity(uiIntent(call)) } }

    companion object {
        private fun isoNow(): String = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", java.util.Locale.US)
            .apply { timeZone = java.util.TimeZone.getTimeZone("UTC") }.format(java.util.Date())
        private const val CHANNEL = "rescigo_calls"
        private const val NOTIF_ID = 4711
        @Volatile var instance: RescigoInCallService? = null
        val keys = java.util.concurrent.ConcurrentHashMap<Call, String>()
        private val answered = java.util.Collections.synchronizedSet(mutableSetOf<String>())
        private val lastState = java.util.concurrent.ConcurrentHashMap<String, String>()
        @Volatile private var lastMuted = false
        val listeners = CopyOnWriteArrayList<(JSONObject) -> Unit>()

        fun direction(c: Call): String =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && c.details?.callDirection == Call.Details.DIRECTION_OUTGOING) "outgoing"
            else if (c.state == Call.STATE_DIALING || c.state == Call.STATE_CONNECTING) "outgoing" else "incoming"

        fun number(c: Call): String = c.details?.handle?.schemeSpecificPart ?: ""

        fun controls(c: Call): List<String> {
            val out = mutableListOf("answer", "end", "mute")
            if (c.details?.can(Call.Details.CAPABILITY_HOLD) == true || c.details?.can(Call.Details.CAPABILITY_SUPPORT_HOLD) == true) out.add("hold")
            return out
        }

        fun current(): Call? = instance?.calls?.lastOrNull()

        fun byKey(key: String?): Call? = if (key.isNullOrEmpty()) current() else keys.entries.firstOrNull { it.value == key }?.key ?: current()

        /** Executes a control on the live call; returns null on success or an error message. */
        fun control(action: String, key: String? = null): String? {
            val svc = instance ?: return "No active call"
            val c = byKey(key) ?: return "No active call"
            when (action) {
                "answer" -> c.answer(VideoProfile.STATE_AUDIO_ONLY)
                "end" -> if (c.state == Call.STATE_RINGING) c.reject(false, null) else c.disconnect()
                "hold" -> c.hold()
                "unhold" -> c.unhold()
                "mute" -> svc.setMuted(true)
                "unmute" -> svc.setMuted(false)
                "speaker" -> svc.setAudioRoute(CallAudioState.ROUTE_SPEAKER)
                "earpiece" -> svc.setAudioRoute(CallAudioState.ROUTE_WIRED_OR_EARPIECE)
                else -> return "Unsupported action"
            }
            return null
        }

        fun snapshot(): JSONObject? {
            val c = current() ?: return null
            return JSONObject().put("call_key", keys[c]).put("number", number(c)).put("direction", direction(c))
                .put("state", c.state).put("muted", lastMuted).put("controls", JSONArray(controls(c)))
        }

        /** Fire-and-forget POST with 3 retries; the backend de-duplicates on event_id. */
        fun post(ctx: Context, ev: JSONObject) {
            val prefs = ctx.getSharedPreferences("RescigoPhonePrefs", Context.MODE_PRIVATE)
            val base = prefs.getString("base_url", "https://rescigo.in") ?: return
            val token = prefs.getString("token", "") ?: ""
            if (token.isEmpty()) return
            thread(isDaemon = true) {
                repeat(3) { attempt ->
                    val ok = runCatching {
                        val con = URL("$base/api/crm/phone/events").openConnection() as HttpURLConnection
                        con.requestMethod = "POST"
                        con.connectTimeout = 8000; con.readTimeout = 8000; con.doOutput = true
                        con.setRequestProperty("Content-Type", "application/json")
                        con.setRequestProperty("Authorization", "Bearer $token")
                        con.outputStream.use { it.write(ev.toString().toByteArray()) }
                        val code = con.responseCode
                        con.disconnect()
                        code in 200..299 || code in 400..499
                    }.getOrDefault(false)
                    if (ok) return@thread
                    Thread.sleep(2000L * (attempt + 1))
                }
            }
        }
    }
}
