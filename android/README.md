# Android pilot

TWA (Trusted Web Activity) using Google's Android Browser Helper 2.8.0. No native login, payment, advertising, analytics or personal-data SDK is added. Web processing remains in the existing application.

## Build

JDK 17, Android SDK platform 36, Build Tools 35.0.0, Gradle 8.13 (SHA-256 checked by CI), Android Gradle Plugin 8.13.2.

```
gradle :app:assemblePilotDebug :app:bundleProductionRelease :app:lintPilotDebug
```

- `pilotDebug`: `ru.privetek.app.pilot`, opens **test-lk.privetek.ru/account**. Disposable debug signature. No credentials embedded. Test data only; test environment blocks external providers.
- `productionRelease`: `ru.privetek.app`, opens **lk.privetek.ru/account**. **Unsigned AAB**, not upload-ready. Does not deploy/change the server or enable features. Application ID must be reserved/confirmed before first Play upload.
- CI is restricted to a standard Ubuntu runner in the public repository; no paid infrastructure or signing secrets. Artifact retention: 3 days. No production keystore in Git or artifacts.

## Ownership verification

Until the website publishes Digital Asset Links matching the installed application's certificate, Chrome displays a Custom Tab with a visible browser bar. That is expected, not verified fullscreen TWA. The existing PWA remains independently installable.

1. Extract APK SHA-256 signing certificate from CI `apk-certificate.txt` (not the APK file checksum).
2. Generate DAL:
   `python3 android/tools/assetlinks.py --package ru.privetek.app.pilot --fingerprint 'AA:BB:...' --output /tmp/assetlinks.json`
3. Publish JSON at **https://test-lk.privetek.ru/.well-known/assetlinks.json**, status 200, application/json, no login or redirects. This requires a separate staging web-server change; building does not publish it.
4. Test verified links/fullscreen on an Android device with Chrome. Browser support and verification can vary.
5. For Play production use **Play App Signing certificate**, not debug/upload certificate, and the production host. Do not publish pilot statements on the production host. Never add untrusted certificates.

## Device acceptance checklist

Install the test APK (enable installation only for the chosen trusted installer if Android requests it). Verify Chrome is installed/current. Use the separate synthetic credentials shared privately; never use real identifiers on staging.

- Cold launch, Back, close/reopen, rotation, split screen and tablet layout.
- Email/password and both supported MFA methods; logout hides private pages.
- Synthetic chat and clarifying questions; completed report, single PDF download, PDF viewer.
- Profile/avatar persists across relaunch; file picker works.
- Offline generic screen does not reveal cached reports; network restoration works.
- Links outside LK open with an identifiable origin; no hidden permission requests.

Debug APK signatures are regenerated on a clean runner. A later build may require uninstalling the old pilot APK; this clears its app state. This is not a release/update signing setup. Production signing must be owned/backed up by the account owner and configured separately after Play Console registration.

## Before store submission

See `docs/google-play/RELEASE-CHECKLIST.md`. No store submission, fee, paid provider or production deployment is performed by this preparation.
