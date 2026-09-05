package `in`.rescigo.phonecrm

import android.annotation.TargetApi
import android.content.Intent
import android.os.Build
import android.telecom.Call
import android.telecom.CallScreeningService

/**
 * Iter 212 — Call screening service.
 *
 * Android 10+ (API 29). When Rescigo Phone is granted the
 * [android.app.role.RoleManager.ROLE_CALL_SCREENING] role, the OS
 * hands every incoming call to us *before* it rings. We:
 *
 *   1. Broadcast the caller number to the running app so JS can:
 *        - Trigger the CRM caller-ID overlay instantly (no more flaky
 *          BroadcastReceiver races).
 *        - Auto-log the call the moment it lands (no more sync gaps
 *          when the phone reboots or the app is background-killed).
 *   2. `respondToCall(...)` with **allow = true** — we NEVER silence
 *      or reject. We're purely a caller-ID assistant; the phone
 *      always rings normally on the stock dialer.
 *
 * Users keep whichever dialer app they had before (Samsung/Google
 * Phone) and can opt out of screening any time via
 * Settings → Apps → Default apps → Caller ID & spam.
 */
@TargetApi(Build.VERSION_CODES.Q)
class RescigoCallScreeningService : CallScreeningService() {

    override fun onScreenCall(callDetails: Call.Details) {
        val handle = callDetails.handle?.schemeSpecificPart ?: ""
        val number = handle.trim()
        val isIncoming =
            callDetails.callDirection == Call.Details.DIRECTION_INCOMING

        // Broadcast so any listener in the app (JS via BroadcastReceiver
        // or the caller-ID overlay service) can react. Ordered
        // broadcast so we don't block the OS.
        try {
            val i = Intent(ACTION_INCOMING_CALL_SCREENED)
                .setPackage(packageName)
                .putExtra("number", number)
                .putExtra("is_incoming", isIncoming)
                .putExtra("ts", System.currentTimeMillis())
            sendBroadcast(i)
        } catch (t: Throwable) {
            // Never let our side-effect crash the OS's screening loop.
            android.util.Log.w(TAG, "broadcast failed: ${t.message}")
        }

        // ALWAYS allow the call through. We're a caller-ID assistant,
        // never a blocker. Passing skipCallLog=false / skipNotification=
        // false keeps the stock dialer 100% functional.
        val response = CallResponse.Builder()
            .setDisallowCall(false)
            .setRejectCall(false)
            .setSilenceCall(false)
            .setSkipCallLog(false)
            .setSkipNotification(false)
            .build()
        respondToCall(callDetails, response)
    }

    companion object {
        const val TAG = "RescigoCallScreen"
        const val ACTION_INCOMING_CALL_SCREENED =
            "in.rescigo.phonecrm.ACTION_INCOMING_CALL_SCREENED"
    }
}
