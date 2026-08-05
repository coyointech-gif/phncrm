package `in`.rescigo.phonecrm

import android.os.Bundle
import com.getcapacitor.BridgeActivity

/** Iter 146 — registers the RescigoPhone Capacitor bridge so JS can
 *  read the call log, start the caller-ID overlay, and dial numbers. */
class MainActivity : BridgeActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        registerPlugin(RescigoPhonePlugin::class.java)
        super.onCreate(savedInstanceState)
    }
}
