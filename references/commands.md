# CLI commands (`scripts/mobile_orch.py`)

Use `python` on Windows (Python 3.14+; avoid the WindowsApps `python3` stub). Always pass structured arguments. All commands emit JSON except `guide` (which prints raw Markdown).

Set `MOB` to this skill's absolute `scripts/mobile_orch.py`.

```powershell
python "$MOB" doctor
python "$MOB" detect --project "D:\path\to\app"
python "$MOB" init --project "D:\path\to\app" --name my-app --goal build --hint "Persian Android app"
python "$MOB" route --case "D:\path\to\app\.planning\mobile-app\my-app" --phase discover
python "$MOB" guide --case "D:\path\to\app\.planning\mobile-app\my-app" --pack flutter-skills-zakaria --skill i18n-rtl-l10n
python "$MOB" exec --case "$CASE" --phase core-architecture --timeout 300 -- flutter test
python "$MOB" evidence --case "$CASE" --phase ui-and-motion --file "D:\path\to\app\screenshots\home.png" --repro "Emulator API 35 Persian RTL normal font"
python "$MOB" gate --case "$CASE" --phase ui-and-motion --status passed --evidence E-0001 --rationale "RTL layout, contrast, 48dp targets, and 4 states verified in screenshots."
python "$MOB" gate --case "$CASE" --phase device-qa --status blocked --rationale "No emulator or USB Android device connected in this session."
python "$MOB" catalog-search --query "bluetooth ble"
python "$MOB" verify --case "$CASE"
python "$MOB" status --case "$CASE"
python "$MOB" next --case "$CASE"
python "$MOB" report --case "$CASE"
python "$MOB" reset --case "$CASE" --from ui-and-motion --reason "Updated design tokens"
```

## Command summary

| Command | Behavior |
|---|---|
| `doctor` | Read-only probe distinguishing `skill_installed`, `pack_verified` (SHA-256 integrity), and `runtime_ready` (`python`, `node`, `npx`, `git`, `flutter`, `dart`, `adb`, `java`, `android`). |
| `detect` | Read-only project scan for stack (`flutter`, `expo`, `react-native`, `android-native`, `kmp`, `ios-native`, `hybrid`), backend (`firebase`, `supabase`), RTL/Persian markers, and existing tests. |
| `init` | Create a resumable case under `<project>/.planning/mobile-app/<name>/` with `state.json` (`schema_version: 1`) and initial immutable input hashes. Refuses to overwrite an existing case. |
| `route` | Deterministically compute minimal active skills, conditional skills, and fallback search triggers for the project's stack and selected phase (or all phases). |
| `guide` | Print the `SKILL.md` of an installed, audited pack skill (validates path stays inside `packs/`). |
| `exec` | Run an authorized project command as an argv array (no shell interpolation), save stdout/stderr under `logs/`, and auto-register immutable evidence snapshots. |
| `evidence` | Snapshot a project-local file (screenshot, `DESIGN.md`, log, audit output) into `evidence/` with SHA-256 verification. |
| `gate` | Record a phase gate result (`passed`, `blocked`, `failed`, `skipped`, `in_progress`). `passed` requires >= 1 valid evidence ID and rationale; `device-qa` cannot pass with zero device evidence. |
| `catalog-search` | Read-only helper returning safe search instructions/URLs for Tier 3 fallback catalogs (`sickn33/agentic-awesome-skills`, `bergside/awesome-design-skills`) — never downloads or installs automatically. |
| `status` | Read state, integrity diagnostics (input/evidence tampering), and effective overall status. |
| `next` | Return the next incomplete phase, active skill paths, and required gate criteria. |
| `verify` | Verify case schema, SHA-256 hashes of inputs/evidence, phase ordering, and missing prerequisites. |
| `report` | Write `report.json` and `report.md` summarizing stack, packs used, phase gates, evidence IDs, blockers, and limitations. |
| `reset` | Reset a phase and downstream phases to `pending` (preserving historical evidence snapshots for traceability). |
