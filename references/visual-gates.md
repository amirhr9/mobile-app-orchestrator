# Visual, ergonomics, anti-AI-slop, and Persian/RTL gates

Apply these checks in `brand-and-tokens` (Phase 1) and `ui-and-motion` (Phase 3) across **Flutter**, **React Native / Expo**, and **Android Native (Compose)**.

## 1. Visual identity & anti-AI-slop

- Lock `DESIGN.md` and code tokens **before** writing screen layouts.
- No generic defaults: avoid unmotivated purple-blue gradients, uniform bento card soup, default system fonts without hierarchy, or mismatched icon weights.
- Explore distinct directions side-by-side when starting a fresh visual identity (prefer `oil-ui` / `brand-identity-skill` patterns), then commit to **one** cohesive system.
- No hardcoded raw hex colors, arbitrary spacing, or magic font sizes inside feature screens when a semantic token exists.
- Light and dark modes must both use semantic surface/on-surface/outline/error roles with readable contrast (WCAG AA >= 4.5:1 body text, >= 3:1 large text & UI icons).
- Design all **4 screen states** before coding happy-path polish: `loading` (skeleton/shimmer or calm indicator), `empty` (clear message + next action), `error` (human message + retry), `content`.

## 2. Mobile ergonomics (distilled cross-platform rules)

- **Edge-to-edge & safe areas:** respect status bar, display cutout/notch, navigation bar/gesture inset, and rounded screen corners on every root scaffold and modal/sheet.
- **Soft keyboard / IME safety:** focused inputs must stay visible above the keyboard (`imePadding` / `KeyboardAvoidingView` / `resizeToAvoidBottomInset`); sticky bottom CTAs must never hide focused fields or overlap the gesture bar.
- **Touch targets:** minimum interactive hit area **48×48 dp** on Android (Material 3) and **44×44 pt** on iOS (HIG), even for compact icon buttons.
- **Scroll & sheet behavior:** prevent accidental nested scroll fighting and background scroll bleed behind bottom sheets/modals; show clear drag handle/dismiss affordance; avoid copying desktop wide tables onto phones (use cards, lists, or progressive disclosure).
- **8/4 dp rhythm:** align padding, gaps, and section rhythm consistently on a 4dp/8dp grid; keep primary thumb-zone actions comfortably reachable in the bottom third of the viewport.
- **Performance-safe motion:** animate transform/opacity/shared bounds on the UI/render thread, keep spring/timing purposeful (not bouncy gimmicks), support reduced motion / animator duration scale, and never block tap responsiveness during transitions.

## 3. Persian / RTL first-class gate (required whenever app includes `fa` / RTL)

- Set root directionality explicitly (`Directionality.rtl` / `Locale('fa')` in Flutter, `I18nManager` / RTL layout rules in RN/Expo, `android:supportsRtl="true"` + `LocalLayoutDirection.Rtl` in Compose).
- Use logical/directional properties everywhere: `start`/`end` (`EdgeInsetsDirectional`, `AlignmentDirectional`, `paddingStart`/`paddingEnd`, `marginStart`/`marginEnd`) — never assume `left`/`right` for leading/trailing UI.
- Mirror **directional icons** only (back arrow, chevron, progress direction); do **not** mirror symmetrical/media/brand icons (play, check, clock, logos).
- Load a proper **Persian font family** (e.g., Vazirmatn or user-chosen Persian brand font) with clear weights, crisp line-height (slightly taller than Latin to avoid diacritic/descender clipping), and proper fallback for embedded English text.
- Handle **BiDi (mixed Persian + English/numbers)** explicitly: wrap phone numbers, URLs, emails, OTP codes, amounts with currency, and technical IDs in LTR directionality so punctuation and signs never jump to the wrong side.
- Use consistent **numeral and date formatting** (Persian vs. Latin digits decided in `APP_SPEC.md`; Jalali/Shamsi calendar where specified) across screens, inputs, and empty states.
- Verify **text scaling & small screens**: capture previews/screenshots at both normal scale and large font scale (e.g., `1.3x`–`1.5x`) plus narrow width (~360dp) — zero overflow/clipping/ellipsis on critical labels or buttons.
- Do **not** hardcode Persian or English copy in widgets/composables when localization is enabled; keep strings in ARB/strings.xml/i18n JSON.

## 4. Required visual gate evidence

Before marking `ui-and-motion` as `passed`, capture real artifact(s) in the case evidence ledger:
- `DESIGN.md` / token file snapshot
- Screen preview or emulator screenshots covering: happy path (`content`), at least one non-happy state (`empty`/`error`/`loading`), and (for RTL apps) Persian text with mixed numbers/Latin + large font or small screen.
- Short critique note (layout defects, contrast, motion jank, RTL issues found and fixed).
