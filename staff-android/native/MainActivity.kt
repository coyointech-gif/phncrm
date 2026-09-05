package `in`.rescigo.wmpartner

import android.os.Bundle
import com.getcapacitor.BridgeActivity

/**
 * Rescigo WM Partner — Capacitor bridge entry point.
 *
 * The whole UI lives at https://rescigo.in/staff-app/ (configured
 * in capacitor.config.json → server.url). This class exists only
 * to register any future custom plugins and to set the status-bar
 * colour before the WebView loads.
 */
class MainActivity : BridgeActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
    }
}
