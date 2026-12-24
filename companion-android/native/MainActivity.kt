package `in`.rescigo.phonecrm

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import com.getcapacitor.BridgeActivity

/** Iter 146 — registers the RescigoPhone Capacitor bridge so JS can
 *  read the call log, start the caller-ID overlay, and dial numbers.
 *
 *  Iter 212 — additionally handles tel: intent launches. When the user
 *  taps a phone number anywhere in Android and picks "Rescigo Phone"
 *  from the chooser, we receive the intent here, extract the number,
 *  and hand it to the JS layer as a query string on the entry URL so
 *  main.jsx can render a "call this customer" prompt.
 */
class MainActivity : BridgeActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        registerPlugin(RescigoPhonePlugin::class.java)
        super.onCreate(savedInstanceState)
        handleTelIntent(intent)
        handleCallIntent(intent)
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        handleTelIntent(intent)
        handleCallIntent(intent)
    }

    /** Opened by RescigoInCallService for a live call: show over the lock screen + tell JS. */
    private fun handleCallIntent(intent: Intent?) {
        if (intent?.getBooleanExtra("rescigo_call", false) != true) return
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true); setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                android.view.WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        val key = (intent.getStringExtra("rescigo_call_key") ?: "").replace("'", "")
        bridge?.webView?.post {
            bridge.webView.evaluateJavascript(
                "window.__RESCIGO_CALL__ = '$key'; window.dispatchEvent(new CustomEvent('rescigo:call-ui', { detail: { call_key: '$key' } }));", null)
        }
    }

    private fun handleTelIntent(intent: Intent?) {
        val data: Uri = intent?.data ?: return
        if (data.scheme != "tel") return
        val number = data.schemeSpecificPart?.trim().orEmpty()
        if (number.isEmpty()) return
        // Push the number into the WebView via a global JS variable +
        // custom event. The JS Home tab listens for
        // `rescigo:tel-intent` on window and shows a "Call this number"
        // banner with lookup + template picker.
        val escaped = number.replace("\\", "\\\\").replace("'", "\\'")
        bridge?.webView?.post {
            bridge.webView.evaluateJavascript(
                "window.__RESCIGO_TEL_INTENT__ = '$escaped';" +
                "window.dispatchEvent(new CustomEvent('rescigo:tel-intent'," +
                    " { detail: { number: '$escaped' } }));",
                null,
            )
        }
    }
}
