# Call-log native plugin — quick reference

## Option 1 — Community plugin (fastest)

```bash
yarn add capacitor-plugin-call-log
npx cap sync android
```

Usage (already wired in `src/main.jsx`):
```js
import { CallLog } from "capacitor-plugin-call-log";
const rows = await CallLog.list({ since: 0, limit: 200 });
```

Grant `READ_CALL_LOG` on first use — the plugin prompts natively.

## Option 2 — Roll your own (~40 lines Kotlin)

```kotlin
@CapacitorPlugin(name = "CallLog",
   permissions = [Permission(strings = ["android.permission.READ_CALL_LOG"])])
class CallLogPlugin : Plugin() {
   @PluginMethod
   fun list(call: PluginCall) {
     val since = call.getLong("since") ?: 0L
     val limit = call.getInt("limit") ?: 200
     val out = JSArray()
     val cursor = context.contentResolver.query(
        CallLog.Calls.CONTENT_URI,
        arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.TYPE,
                 CallLog.Calls.DATE, CallLog.Calls.DURATION,
                 CallLog.Calls.CACHED_NAME),
        "${CallLog.Calls.DATE} > ?",
        arrayOf(since.toString()),
        "${CallLog.Calls.DATE} DESC LIMIT $limit",
     ) ?: return call.reject("cursor null")
     cursor.use {
        while (it.moveToNext()) {
          val row = JSObject().apply {
            put("number",   it.getString(0))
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
}
```

Register the plugin in `MainActivity.java`:
```java
public class MainActivity extends BridgeActivity {
   @Override public void onCreate(Bundle savedInstanceState) {
     registerPlugin(CallLogPlugin.class);
     super.onCreate(savedInstanceState);
   }
}
```

## Incoming-call overlay (bonus)

Use `android.telephony.TelephonyManager.listen(...)` with
`PhoneStateListener` in a foreground service. When state changes to
`RINGING`, POST `GET /api/customers?q=<phone>&limit=1` and render a
small `WindowManager` overlay showing the customer name + last invoice
status. `SYSTEM_ALERT_WINDOW` permission is required.

## Background sync

For a scheduled sync every 15 min while the app is closed, register a
`WorkManager` job in Kotlin. Foreground services are the only reliable
option on Android 12+.
