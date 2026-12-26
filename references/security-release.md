# Security, performance, and release gates

Apply during `security-and-perf` (Phase 5) and `release-pack` (Phase 6).

## 1. Security checklist (OWASP MASVS / MASTG baseline)

- **Manifest & entrypoints (Android):** no unintended `android:exported="true"` activities/services/receivers/providers; validate every incoming Intent, extra, and deep link/App Link (prefer verified HTTPS App Links with strict host/path checks).
- **Permissions:** request least privilege, runtime-only for dangerous permissions, clear rationale, graceful denial state.
- **Secrets & config:** no API private keys, signing passwords, service tokens, or hardcoded credentials in source, assets, `BuildConfig`, JS bundles, or Dart `--dart-define` secrets assumed hidden. Use backend proxies or short-lived tokens.
- **Storage & crypto:** sensitive data only in platform-backed secure storage (`EncryptedSharedPreferences`/Keystore, `flutter_secure_storage`, `expo-secure-store`, Keychain); disable cleartext traffic (`usesCleartextTraffic="false"`) and unnecessary backup (`allowBackup="false"` or explicit rules).
- **Network & TLS:** HTTPS only, no disabled certificate validation/trust-all managers in release builds, proper timeouts, handle offline/retry cleanly.
- **WebView:** disable JS/file access unless strictly required; never expose unsafe JS bridges to untrusted origins; allowlist navigation hosts.
- **Logging & crash reporting:** strip sensitive payloads (tokens, OTPs, PII) from logs, `Log.*`, `print`, and `console.log` in release builds.
- **Native code (if JNI/NDK/C++/Nitro):** apply `android-jni-security` checks (bounds, input validation, safe memory ownership).
- **Post-build audit:** for Android APKs/AABs, you can delegate static verification to `reverse-orchestrator` when deeper binary inspection is requested.

## 2. Performance checks by stack

- **Flutter:** avoid unnecessary rebuilds, check list virtualization (`ListView.builder`), isolate heavy JSON/image work, release-profile scroll/jank check, inspect APK/AAB size and unused assets.
- **React Native / Expo:** use `FlatList`/`FlashList` properly, memoize heavy rows, run animations on UI thread/native driver/Reanimated, watch bundle/JS thread stalls, Hermes enabled, consider `margelo/react-native-skills` only when native throughput/MMKV/SQLite/camera is required.
- **Android Native (Compose):** avoid unstable params and unnecessary recompositions (`jetpack-compose-performance`), inspect bitmap/image memory (`bitmap-memory-analyzer`), check main-thread blocking (`anr-audit-and-fix`), run R8/shrinking audit (`r8-analyzer`).

## 3. Release gate (hard safety boundaries)

- **Signing:** never ship or upload artifacts signed with disposable debug keys. Production keystores/passwords stay strictly in the user's own secret store/CI environment — never print, log, commit, or copy them into evidence.
- **Versioning & build:** verify `applicationId`/bundle ID, `versionCode`/`versionName` (or `buildNumber`), `targetSdk`/`minSdk`, ABI splits/AAB format, and R8/ProGuard keep rules tested in release mode.
- **Store compliance:** verify privacy policy, data safety declarations, permission justifications, account deletion flow (if accounts exist), and billing rules (`play-policy-insights` / `play-billing-library-version-upgrade` / `eas-app-stores`).
- **Store visuals:** generate Play Store / App Store promotional frames with **pixel-exact original app screenshots** (`zaferayan/app-store-screenshot-skill` — never redraw or alter buttons/labels/icons).
- **Truthful reporting:** if signing, Play Console upload, iOS Xcode archive, or physical device tests cannot run in this environment, record the gate as `blocked` with exact missing prerequisite. Never claim store-ready pass without real release-mode evidence.
