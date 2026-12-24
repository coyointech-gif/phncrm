# Rescigo Phone v2.0.0 — No-Java Setup & Install

A one-time "Android app signing" card in the Rescigo Super Admin creates the app's signing key for you. You copy its 4 values into GitHub, press one button, and get the new Rescigo Phone app to send to staff on WhatsApp.
You don't need Java, a terminal or any technical tools; everything is done in Chrome on the MacBook.

## Who it's for
- The Rescigo owner (Super Admin) with limited technical knowledge, using a MacBook and the private GitHub project `coyointech-gif/rescigowm4`.
- Office staff who install the app on their Android phones from a WhatsApp file.

## Core features and experience
- **Android app signing card (Super Admin only):** a **Create signing key** button makes the key once. It then shows exactly 4 values, each with its name and a **Copy** button:
  `RESCIGO_ANDROID_KEYSTORE_B64`, `RESCIGO_KEYSTORE_PASSWORD`, `RESCIGO_KEY_ALIAS`, `RESCIGO_KEY_PASSWORD`.
  - The key is created only once and cannot be replaced by accident, so future app updates always install over the old app.
  - Only the Super Admin can see it, and every view is recorded in the audit log.
  - A **Download backup** button saves the key file to the Mac, to keep safe.
- **Step-by-step help on the same card**, with the exact GitHub button names, mirroring the flow below.
- The new app (v2.0.0) brings the "default phone app" mode, the live call screen, call controls, working Allow buttons, the keypad and sync.

## User flow
1. **Create the key (1 minute).** On rescigo.in, go to Super Admin → Settings → **Android app signing** and click **Create signing key**. The 4 values appear.
2. **Add the 4 values to GitHub (5 minutes).** In GitHub, open **rescigowm4 → Settings → Secrets and variables → Actions → Secrets** tab. Then, for each of the 4 values:
   1. Click **New repository secret**.
   2. Paste the **name** from Rescigo into *Name* and the **value** into *Secret*.
   3. Click **Add secret**.

   This is the *Secrets* tab, not *Variables*. Leave the empty "Environment secrets" box alone.
3. **Allow GitHub to publish the app (1 minute).** In **Settings → Actions → General**, scroll to **Workflow permissions**, choose **Read and write permissions** and click **Save**.
4. **Build the app (10–15 minutes, automatic).**
   1. Open the **Actions** tab at the top of the repo. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
   2. In the left list, pick **Release Rescigo Phone Companion APK (signed)**.
   3. Click **Run workflow** and type `2.0.0`, then click the green **Run workflow** button.
   4. Wait for the green tick. If you see a red cross, click it, open the red step, copy the error text and paste it to the builder to fix.
5. **Download the app.** Open the repo home page → **Releases** (right side) → **Rescigo Phone v2.0.0** → under *Assets*, click `rescigo-phone-v2.0.0.apk`. It saves to the Mac's Downloads folder.
6. **Send it on WhatsApp.** In WhatsApp (Mac or WhatsApp Web), attach the APK **as a Document** (not as a photo) and send it to each staff member.
7. **Install on each staff phone.**
   1. Tap the file in WhatsApp. If Android asks, allow installs from WhatsApp, then tap **Install**.
   2. If it says the app *conflicts* or *wasn't installed*, uninstall the old Rescigo Phone first and install again.
   3. Sign in with phone/email + passcode.
8. **Turn it on (Profile → Permissions).**
   1. **Default phone app → Allow → pick Rescigo Phone.**
   2. **Call history → Allow.** If it is blocked, the app opens App info: tap **Permissions → Call logs → Allow**.
   3. **Notifications → Allow.**
   4. **Caller ID over other apps** (optional).
   5. Tap **Sync now**, then test by calling the phone from another number. The Rescigo call screen should appear on the phone and the green "Incoming Call" bar on the web Phone CRM.
9. **Future updates:** repeat steps 4–7 with a higher number (2.0.1, 2.1.0…). The key and GitHub secrets never need to change. Because files are sent on WhatsApp, the app's own "Update available" banner won't appear.

## UI/UX feel
A single calm card in Super Admin Settings, using the existing Rescigo look:
- numbered steps;
- big Copy buttons with a "Copied" tick;
- a red "Keep this private" note;
- a green "Key created" state that stays on screen.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - The Super Admin "Android app signing" card: create the key once, show the 4 values with Copy buttons, download the backup, keep the audit log, and show the in-card step-by-step guide.
  - Check that the existing GitHub build accepts this key.
  - Fix any build error the owner pastes back.
- **Phase 2:** a "Download Rescigo Phone" link inside Rescigo (upload the APK once in Super Admin), so staff can install from a link and the in-app update banner works despite the private repo.
- **Phase 3:** an admin view showing each staff phone's app version and whether it's set as the default phone app, plus a short setup checklist inside the app.

## Assumptions
- The key is created on the live site (rescigo.in), after this change is published. The preview has a separate database, so a key made there would not be the one you use.
- The 4 values are copied by you into GitHub; they are never typed into chat.
- The key never expires in practice (valid ~27 years). It can't be regenerated from the card; replacing it later is a manual builder task, because it forces every phone to reinstall.
- Version **2.0.0**, distributed on **WhatsApp** as chosen; the GitHub project stays private.
- Staff phones run Android 10 or newer.
- Because the old app was signed differently or unsigned, the first v2.0.0 install may need the old app uninstalled once.
