# Data safety form — suggested answers

Play Console → Policy → App content → **Data safety**. Review against your real practices before submitting.

**Does your app collect or share user data?** Yes
**Is all data encrypted in transit?** Yes (HTTPS only)
**Can users request data deletion?** Yes — in app (Settings → Delete my account) and at https://rescigo.in/delete-account

| Data type | Collected | Shared | Purpose | Optional? |
|---|---|---|---|---|
| Name | Yes | With assigned service partners | App functionality, Account management | Required |
| Phone number | Yes | With assigned service partners | Account management (OTP login), App functionality | Required |
| Email address | Yes | No | Account management, Communications | Optional |
| Physical address | Yes | With assigned service partners | App functionality (pickups, home visits) | Required |
| Precise location | Yes | With assigned service partners | App functionality (pickup location, staff ETA) | Optional |
| Health info (prescriptions, lab reports, vitals) | Yes | With the doctor / lab / pharmacy you book | App functionality | Optional |
| Purchase history | Yes | No | App functionality, Analytics | Required |
| Payment info | No — handled by Razorpay | — | — | — |
| Photos | Yes (only when you upload) | With the partner handling that request | App functionality | Optional |
| App interactions | Yes | No | Analytics | Required |
| Device or other IDs (push token) | Yes | No | App functionality (phone alerts) | Optional |

**Other App content answers**
- Ads: **No** (the app shows your own Rescigo offers only, no ad network)
- Target audience: **18 and over**
- Health apps declaration: select **Medical / health services booking**; not a medical device
- Government app: No · Financial features: No (payments are via Razorpay checkout)
- Content rating questionnaire: Category **Utility/Productivity/Other**, answer "No" to violence, sexuality, gambling, etc.
- App access: logins need an OTP. Give Google a **test customer phone number + fixed passcode**, or create one test account and share its login steps
