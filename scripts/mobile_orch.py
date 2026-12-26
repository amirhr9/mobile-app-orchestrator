#!/usr/bin/env python3
"""Deterministic CLI for mobile-app-orchestrator (اپ‌ساز)."""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "references" / "registry.json"
PACKS_DIR = ROOT / "packs"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PHASES = [
    "discover",
    "brand-and-tokens",
    "core-architecture",
    "ui-and-motion",
    "device-qa",
    "security-and-perf",
    "release-pack",
]
ALLOWED_PHASE_STATUS = {"pending", "in_progress", "passed", "blocked", "failed", "skipped", "invalidated"}
ALLOWED_GOALS = {"build", "redesign", "audit", "release"}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def fail(message):
    raise ValueError(message)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_registry():
    return read_json(REGISTRY_PATH)


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if Path(tmp_name).exists():
            Path(tmp_name).unlink()


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_name(value):
    if not NAME_RE.fullmatch(value):
        fail("Use a lowercase name with letters, digits or hyphens (max 64).")
    return value


def project_path(value):
    p = Path(value).expanduser().resolve()
    if not p.is_dir():
        fail("Project directory must exist: " + str(p))
    installed = Path.home() / ".gemini" / "config" / "skills"
    if p.is_relative_to(installed) or p == installed.parent:
        fail("Use a project directory outside installed skills.")
    return p


@contextlib.contextmanager
def locked(project):
    directory = project / ".planning" / "mobile-app"
    if not directory.resolve().is_relative_to(project):
        fail("Case directory must remain inside its project.")
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / ".lock"
    if os.name == "nt":
        import msvcrt
        with lock_path.open("a+b") as f:
            if f.tell() == 0:
                f.write(b"\n")
                f.flush()
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                fail("Another mobile-app-orchestrator operation owns the project lock; retry shortly.")
            try:
                yield
            finally:
                f.seek(0)
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
    else:
        import fcntl
        with lock_path.open("a", encoding="utf-8") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                fail("Another mobile-app-orchestrator operation owns the project lock; retry shortly.")
            yield


def front_name(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
        if not text.startswith("---"):
            return None
        parts = text.split("---", 2)
        if len(parts) < 3:
            return None
        m = re.search(r"^name:\s*['\"]?([a-zA-Z0-9._-]+)['\"]?\s*$", parts[1], re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def find_local_skill(skill_name):
    roots = [
        Path.home() / ".gemini" / "config" / "skills",
        Path.home() / ".gemini" / "config" / "plugins",
    ]
    for base in roots:
        if not base.is_dir():
            continue
        for md in base.rglob("SKILL.md"):
            # Skip nested upstream packs inside mobile-app-orchestrator to avoid shadowing.
            if PACKS_DIR in md.parents:
                continue
            if front_name(md) == skill_name:
                return str(md.parent.resolve())
    return None


def verify_pack(pack_id):
    pack_dir = PACKS_DIR / pack_id
    manifest_path = pack_dir / "PACK_MANIFEST.json"
    if not pack_dir.is_dir() or not manifest_path.is_file():
        return {"installed": False, "verified": False, "reason": "pack not installed"}
    try:
        manifest = read_json(manifest_path)
    except (OSError, ValueError) as exc:
        return {"installed": True, "verified": False, "reason": f"invalid manifest: {exc}"}
    errors = []
    files = manifest.get("files", {})
    for rel, expected_sha in files.items():
        target = (pack_dir / rel).resolve()
        if not target.is_relative_to(pack_dir.resolve()) or not target.is_file():
            errors.append(f"missing: {rel}")
        elif digest(target) != expected_sha:
            errors.append(f"sha_mismatch: {rel}")
    return {
        "installed": True,
        "verified": not errors,
        "commit_sha": manifest.get("commit_sha"),
        "source_repo": manifest.get("source_repo"),
        "audit_status": manifest.get("audit_status"),
        "skill_count": len(manifest.get("skills", [])),
        "skills": manifest.get("skills", []),
        "integrity_errors": errors,
        "path": str(pack_dir.resolve()),
    }


def probe_runtimes():
    names = ["python", "node", "npm", "npx", "git", "flutter", "dart", "adb", "java", "android", "gradle"]
    result = {}
    for cmd in names:
        path = shutil.which(cmd)
        result[cmd] = {"present": bool(path), "path": path}
    # On Windows, flag if python3 is the Microsoft Store stub.
    py3 = shutil.which("python3")
    result["python3_note"] = (
        "WindowsApps stub detected; use `python` on Windows."
        if py3 and "WindowsApps" in py3
        else (py3 or "not found")
    )
    return result


def doctor():
    reg = load_registry()
    local_skills = {}
    for sname, spec in reg.get("local_skills", {}).items():
        found = find_local_skill(sname)
        local_skills[sname] = {
            "installed": bool(found),
            "path": found,
            "role": spec.get("role", ""),
            "required": spec.get("required", False),
        }
    packs = {}
    for pid, spec in reg.get("packs", {}).items():
        status = verify_pack(pid)
        status["tier"] = spec.get("tier")
        status["stacks"] = spec.get("stacks", [])
        status["phases"] = spec.get("phases", [])
        status["role"] = spec.get("role", "")
        packs[pid] = status
    runtimes = probe_runtimes()
    installed_packs = sum(1 for p in packs.values() if p["installed"])
    verified_packs = sum(1 for p in packs.values() if p["verified"])
    return {
        "schema_version": 1,
        "orchestrator": "mobile-app-orchestrator",
        "version": reg.get("version", "1.0.0"),
        "read_only": True,
        "local_skills": local_skills,
        "packs": packs,
        "fallback_catalogs": reg.get("fallback_catalogs", []),
        "excluded": reg.get("excluded", []),
        "runtimes": runtimes,
        "summary": {
            "packs_registered": len(packs),
            "packs_installed": installed_packs,
            "packs_verified": verified_packs,
            "local_skills_installed": sum(1 for s in local_skills.values() if s["installed"]),
            "local_skills_total": len(local_skills),
        },
        "limitations": [
            "Read-only check: no devices, builds, emulators, workers, or network requests started.",
            "Pack integrity verification confirms file hashes match the audited snapshot, not runtime app correctness.",
            "Missing runtimes (e.g., `android` CLI) or iOS/Xcode on Windows must be reported as blocked when required.",
        ],
    }


def read_text_safe(path, limit=200_000):
    try:
        if not Path(path).is_file() or Path(path).stat().st_size > limit:
            return ""
        return Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def detect_project(project):
    p = project_path(project)
    stacks = []
    evidence = []
    backends = []
    features = []
    rtl_signals = []
    tests_present = []

    pubspec = p / "pubspec.yaml"
    if pubspec.is_file():
        txt = read_text_safe(pubspec)
        if re.search(r"^\s*flutter\s*:", txt, re.M) or "sdk: flutter" in txt:
            stacks.append("flutter")
            evidence.append("pubspec.yaml")
            if re.search(r"flutter_localizations|intl:", txt):
                rtl_signals.append("pubspec.yaml:intl/flutter_localizations")
            if re.search(r"firebase_core|firebase_auth|cloud_firestore|firebase_messaging", txt):
                backends.append("firebase")
            if re.search(r"supabase_flutter", txt):
                backends.append("supabase")
            if re.search(r"riverpod|flutter_riverpod", txt):
                features.append("riverpod")
            if re.search(r"drift:|isar:|hive:", txt):
                features.append("local-db")
            if re.search(r"go_router", txt):
                features.append("declarative-routing")
            if (p / "test").is_dir():
                tests_present.append("test/")
            if (p / "integration_test").is_dir():
                tests_present.append("integration_test/")
            if (p / "android").is_dir():
                features.append("android-host")
            if (p / "ios").is_dir():
                features.append("ios-host")

    pkg_json = p / "package.json"
    if pkg_json.is_file():
        try:
            pkg = read_json(pkg_json)
        except (OSError, ValueError):
            pkg = {}
        deps = {}
        for sec in ("dependencies", "devDependencies"):
            if isinstance(pkg.get(sec), dict):
                deps.update(pkg[sec])
        if "expo" in deps or (p / "app.json").is_file() and '"expo"' in read_text_safe(p / "app.json"):
            stacks.append("expo")
            evidence.append("package.json:expo")
        elif "react-native" in deps:
            stacks.append("react-native")
            evidence.append("package.json:react-native")
        if any(k in deps for k in ("@react-native-firebase/app", "firebase")):
            backends.append("firebase")
        if "@supabase/supabase-js" in deps:
            backends.append("supabase")
        if any(k in deps for k in ("react-native-mmkv", "react-native-nitro-modules", "react-native-vision-camera", "react-native-nitro-sqlite")):
            features.append("native-high-perf")
        if "i18next" in deps or "expo-localization" in deps or "react-native-localize" in deps:
            rtl_signals.append("package.json:i18n/localization")
        if (p / "__tests__").is_dir() or "jest" in deps:
            tests_present.append("jest/__tests__")
        if (p / "android").is_dir():
            features.append("android-host")
        if (p / "ios").is_dir():
            features.append("ios-host")

    # Android native (only treat as primary stack if not already Flutter/Expo/RN host project)
    gradle_files = [p / "build.gradle.kts", p / "build.gradle", p / "app" / "build.gradle.kts", p / "app" / "build.gradle"]
    gradle_text = "\n".join(read_text_safe(gf) for gf in gradle_files if gf.is_file())
    if gradle_text and not any(s in stacks for s in ("flutter", "expo", "react-native")):
        if "com.android.application" in gradle_text or "com.android.library" in gradle_text or "kotlin.multiplatform" in gradle_text or "kotlin(\"multiplatform\")" in gradle_text:
            if "multiplatform" in gradle_text:
                stacks.append("kmp")
                evidence.append("build.gradle:kotlin-multiplatform")
            else:
                stacks.append("android-native")
                evidence.append("build.gradle:android")
            if "compose" in gradle_text.lower():
                features.append("jetpack-compose")
            if "hilt" in gradle_text.lower():
                features.append("hilt")
            if "room" in gradle_text.lower():
                features.append("room")
            if "firebase" in gradle_text.lower():
                backends.append("firebase")
            if "supabase" in gradle_text.lower():
                backends.append("supabase")
            if "litert" in gradle_text.lower() or "mlkit" in gradle_text.lower() or "genai" in gradle_text.lower():
                features.append("device-ai")
            if "billing" in gradle_text.lower():
                features.append("play-billing")
            if (p / "app" / "src" / "test").is_dir() or (p / "app" / "src" / "androidTest").is_dir():
                tests_present.append("android-tests")

    # iOS native standalone check
    if not any(s in stacks for s in ("flutter", "expo", "react-native", "kmp")):
        has_ios = any(p.glob("*.xcodeproj")) or any(p.glob("*.xcworkspace")) or (p / "Package.swift").is_file()
        if has_ios:
            stacks.append("ios-native")
            evidence.append("xcodeproj/xcworkspace/Package.swift")

    # Persian / RTL manifest or localization checks
    for rel in ("android/app/src/main/AndroidManifest.xml", "app/src/main/AndroidManifest.xml"):
        mf = p / rel
        if mf.is_file() and "supportsRtl" in read_text_safe(mf):
            rtl_signals.append(rel + ":supportsRtl")
    for arb in p.glob("lib/l10n/*fa*"):
        rtl_signals.append(str(arb.relative_to(p)).replace("\\", "/"))
    for res in p.glob("app/src/main/res/values-fa*"):
        rtl_signals.append(str(res.relative_to(p)).replace("\\", "/"))

    primary = "unknown"
    if len(stacks) == 1:
        primary = stacks[0]
    elif len(stacks) > 1:
        primary = "hybrid"

    return {
        "project": str(p),
        "primary_stack": primary,
        "detected_stacks": sorted(set(stacks)),
        "evidence": evidence,
        "backends": sorted(set(backends)),
        "features": sorted(set(features)),
        "rtl_signals": sorted(set(rtl_signals)),
        "tests_present": sorted(set(tests_present)),
        "design_md_present": (p / "DESIGN.md").is_file(),
    }


def load_case(case_dir):
    cdir = Path(case_dir).expanduser().resolve()
    state = read_json(cdir / "state.json")
    if state.get("schema_version") != 1:
        fail("Unsupported case schema_version.")
    project = project_path(state["project"])
    expected = project / ".planning" / "mobile-app" / safe_name(state["name"])
    if cdir != expected:
        fail("Case directory does not match project identity.")
    return cdir, state, project


def save_case(cdir, state, event, **payload):
    state["updated_at"] = now()
    state["events"].append({"at": state["updated_at"], "event": event, **payload})
    atomic(cdir / "state.json", state)


def compute_route(state, phase=None):
    reg = load_registry()
    det = state.get("detection", {})
    stack = state.get("stack_override") or det.get("primary_stack") or "unknown"
    if stack == "hybrid":
        active_stacks = set(det.get("detected_stacks", []))
    elif stack == "unknown":
        active_stacks = {"android-native", "flutter", "expo"}
    else:
        active_stacks = {stack}
    features = set(det.get("features", []))
    backends = set(det.get("backends", []))
    rtl_mode = state.get("rtl", False) or bool(det.get("rtl_signals"))
    phases = [phase] if phase else PHASES

    route_phases = {}
    for ph in phases:
        if ph not in PHASES:
            fail("Unknown phase: " + ph)
        selected_packs = []
        selected_local = []
        conditional = []
        for sname, spec in reg.get("local_skills", {}).items():
            if ph in spec.get("phases", []):
                sp_stacks = spec.get("stacks", ["all"])
                if "all" in sp_stacks or any(st in sp_stacks for st in active_stacks) or ("android-host" in features and "android-native" in sp_stacks):
                    selected_local.append({
                        "name": sname,
                        "role": spec.get("role", ""),
                        "installed": bool(find_local_skill(sname)),
                    })
        for pid, spec in reg.get("packs", {}).items():
            if ph not in spec.get("phases", []):
                continue
            sp_stacks = spec.get("stacks", ["all"])
            match_stack = (
                "all" in sp_stacks
                or any(st in sp_stacks for st in active_stacks)
                or ("android-host" in features and "android-native" in sp_stacks and ph in ("security-and-perf", "release-pack"))
            )
            if not match_stack:
                continue
            cond_tags = spec.get("conditional_on", [])
            if spec.get("tier") == 1 or any(tag in (features | backends) for tag in cond_tags):
                pinfo = verify_pack(pid)
                selected_packs.append({
                    "pack": pid,
                    "role": spec.get("role", ""),
                    "tier": spec.get("tier"),
                    "installed": pinfo["installed"],
                    "verified": pinfo["verified"],
                    "recommended_skills": spec.get("phase_skills", {}).get(ph, []),
                    "path": pinfo.get("path"),
                })
            elif spec.get("tier") == 2:
                conditional.append({
                    "pack": pid,
                    "source_repo": spec.get("source_repo"),
                    "role": spec.get("role", ""),
                    "activate_when": cond_tags or spec.get("activate_when", "explicit project need"),
                })
        gates = []
        if ph == "ui-and-motion" and rtl_mode:
            gates.append("persian-rtl-gate")
        if ph == "device-qa":
            gates.append("real-device-or-emulator-required")
        if ph == "security-and-perf":
            gates.append("owasp-masvs-baseline")
        if ph == "release-pack":
            gates.append("user-owned-signing-key-only")
        route_phases[ph] = {
            "local_skills": selected_local,
            "packs": selected_packs,
            "conditional": conditional,
            "gates": gates,
        }
    return {
        "stack": stack,
        "active_stacks": sorted(active_stacks),
        "rtl_mode": rtl_mode,
        "phases": route_phases,
        "fallback_catalogs": [c["repo"] for c in reg.get("fallback_catalogs", [])],
        "fallback_rule": "Search-only when Tier 1 & Tier 2 lack coverage; audit SKILL.md and scripts before loading any candidate.",
    }


def frozen_inputs(files):
    items = []
    for raw in files:
        p = Path(raw).expanduser().resolve()
        if not p.is_file():
            fail("Input file missing: " + str(p))
        items.append({"path": str(p), "sha256": digest(p)})
    return items


def integrity_errors(state):
    input_errs = [
        it["path"] for it in state.get("inputs", [])
        if not Path(it["path"]).is_file() or digest(it["path"]) != it["sha256"]
    ]
    ev_errs = []
    for eid, ev in state.get("evidence", {}).items():
        snap = Path(ev["path"])
        orig = Path(ev["original_path"])
        if not snap.is_file() or digest(snap) != ev["sha256"]:
            ev_errs.append({"evidence": eid, "reason": "snapshot missing or changed"})
        elif ev.get("check_original", False) and (not orig.is_file() or digest(orig) != ev["sha256"]):
            ev_errs.append({"evidence": eid, "reason": "original source missing or changed"})
    return {"input_errors": input_errs, "evidence_errors": ev_errs}


def capture_evidence(cdir, state, phase, file_path, repro, check_original=False, execution=None, kind="artifact"):
    if phase not in PHASES:
        fail("Unknown phase: " + phase)
    src = Path(file_path).expanduser().resolve()
    project = Path(state["project"])
    if not src.is_file() or not src.is_relative_to(project):
        fail("Evidence must be an existing file inside the project directory.")
    ev_dir = cdir / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    existing_ids = list(state.get("evidence", {})) + [p.stem for p in ev_dir.glob("E-*")]
    nums = [int(x[2:]) for x in existing_ids if re.fullmatch(r"E-\d+", x)]
    eid = "E-" + str(max(nums, default=0) + 1).zfill(4)
    target = ev_dir / (eid + src.suffix)
    sha = digest(src)
    with src.open("rb") as fsrc, target.open("xb") as fdst:
        shutil.copyfileobj(fsrc, fdst)
    if digest(target) != sha:
        target.unlink(missing_ok=True)
        fail("Evidence file changed while snapshotting.")
    target.chmod(0o444)
    record = {
        "id": eid,
        "phase": phase,
        "kind": kind,
        "path": str(target),
        "original_path": str(src),
        "sha256": sha,
        "repro": repro,
        "check_original": check_original,
        "at": now(),
    }
    if execution is not None:
        record["execution"] = execution
    state["evidence"][eid] = record
    state["phases"][phase]["evidence"].append(eid)
    return record


def effective_status(state):
    errs = integrity_errors(state)
    statuses = [state["phases"][ph]["status"] for ph in PHASES]
    if errs["input_errors"] or errs["evidence_errors"] or any(s == "invalidated" for s in statuses):
        overall = "invalidated"
    elif all(s in ("passed", "skipped") for s in statuses) and any(s == "passed" for s in statuses):
        # Never report complete if a required gate was blocked/failed; skipped requires explicit rationale.
        overall = "complete"
    elif any(s == "blocked" for s in statuses):
        overall = "partial" if any(s == "passed" for s in statuses) else "blocked"
    elif any(s == "failed" for s in statuses):
        overall = "partial" if any(s == "passed" for s in statuses) else "failed"
    elif any(s in ("passed", "in_progress") for s in statuses):
        overall = "in_progress"
    else:
        overall = "pending"
    return {"status": overall, **errs}


def next_phase(state):
    for ph in PHASES:
        st = state["phases"][ph]["status"]
        if st not in ("passed", "skipped"):
            return {
                "phase": ph,
                "status": st,
                "blocker": state["phases"][ph].get("blocker"),
                "route": compute_route(state, phase=ph)["phases"][ph],
            }
    return {"phase": None, "status": "complete"}


def run_exec(cdir, state, phase, argv, timeout):
    if phase not in PHASES:
        fail("Unknown phase: " + phase)
    if not argv or not all(isinstance(x, str) and "\x00" not in x for x in argv):
        fail("Provide a nonempty command argument array after --.")
    if not 1 <= timeout <= 3600:
        fail("Timeout must be between 1 and 3600 seconds.")
    logs_root = cdir / "logs" / phase
    existing = [int(p.name) for p in logs_root.glob("*") if p.is_dir() and p.name.isdigit()] if logs_root.is_dir() else []
    known = [a["id"] for a in state["phases"][phase]["attempts"]]
    attempt_id = max(existing + known, default=0) + 1
    attempt_dir = logs_root / str(attempt_id)
    attempt_dir.mkdir(parents=True, exist_ok=False)
    out_p, err_p = attempt_dir / "stdout.txt", attempt_dir / "stderr.txt"
    attempt = {
        "id": attempt_id,
        "argv": argv,
        "started_at": now(),
        "stdout": str(out_p),
        "stderr": str(err_p),
        "status": "running",
    }
    state["phases"][phase]["attempts"].append(attempt)
    state["phases"][phase]["status"] = "in_progress"
    save_case(cdir, state, "exec-started", phase=phase, attempt=attempt_id)
    proc = None
    try:
        with out_p.open("wb") as fout, err_p.open("wb") as ferr:
            proc = subprocess.Popen(
                argv,
                cwd=state["project"],
                stdout=fout,
                stderr=ferr,
                start_new_session=(os.name == "posix"),
            )
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                proc.wait()
                rc = 124
                attempt["timeout"] = True
        attempt.update(exit_code=rc, finished_at=now(), status="succeeded" if rc == 0 else "failed")
    except OSError as exc:
        attempt.update(exit_code=127, finished_at=now(), status="failed", error=str(exc))
    eids = []
    for log_file in (out_p, err_p):
        if log_file.is_file():
            ev = capture_evidence(
                cdir,
                state,
                phase,
                log_file,
                f"exec attempt {attempt_id}: {' '.join(argv[:4])}",
                execution={"attempt": attempt_id, "exit_code": attempt["exit_code"]},
                kind="log",
            )
            eids.append(ev["id"])
    save_case(cdir, state, "exec-finished", phase=phase, attempt=attempt_id, exit_code=attempt["exit_code"])
    return {"phase": phase, "attempt": attempt, "evidence": eids}


def make_report(cdir, state):
    eff = effective_status(state)
    route = compute_route(state)
    report = {
        "case": str(cdir),
        "project": state["project"],
        "name": state["name"],
        "goal": state["goal"],
        "hint": state.get("hint", ""),
        "stack": route["stack"],
        "rtl_mode": route["rtl_mode"],
        **eff,
        "phases": state["phases"],
        "evidence": state["evidence"],
        "limitations": [
            "Command exit 0 proves execution only, not visual quality, security safety, or functional correctness.",
            "Device/emulator QA must be backed by real runtime evidence; missing device/Xcode stays blocked.",
            "Fallback catalogs are search-only and require manual security review before use.",
        ],
    }
    atomic(cdir / "report.json", report)
    lines = [
        f"# Mobile App Orchestrator Report — {state['name']}",
        "",
        f"- **Goal:** {state['goal']}",
        f"- **Project:** `{state['project']}`",
        f"- **Stack:** `{route['stack']}` ({', '.join(route['active_stacks'])})",
        f"- **RTL / Persian mode:** `{route['rtl_mode']}`",
        f"- **Overall status:** `{eff['status']}`",
        "",
        "## Phase gates",
        "",
    ]
    for ph in PHASES:
        pd = state["phases"][ph]
        ev_str = ", ".join(pd["evidence"]) or "none"
        extra = ""
        if pd.get("rationale"):
            extra += f" — {pd['rationale']}"
        if pd.get("blocker"):
            extra += f" [BLOCKER: {pd['blocker']}]"
        lines.append(f"- `{ph}`: **{pd['status']}** (evidence: {ev_str}){extra}")
    if eff["input_errors"] or eff["evidence_errors"]:
        lines += ["", "## Integrity errors", "", json.dumps({"inputs": eff["input_errors"], "evidence": eff["evidence_errors"]}, ensure_ascii=False, indent=2)]
    lines += [
        "",
        "## Limitations",
        "",
        *[f"- {x}" for x in report["limitations"]],
        "",
    ]
    (cdir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return {"report_json": str(cdir / "report.json"), "report_md": str(cdir / "report.md"), **eff}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")

    det = sub.add_parser("detect")
    det.add_argument("--project", required=True)

    init = sub.add_parser("init")
    init.add_argument("--project", required=True)
    init.add_argument("--name", default="main")
    init.add_argument("--goal", choices=sorted(ALLOWED_GOALS), default="build")
    init.add_argument("--hint", default="")
    init.add_argument("--stack", choices=["flutter", "expo", "react-native", "android-native", "kmp", "ios-native"], default=None)
    init.add_argument("--rtl", action="store_true")
    init.add_argument("--input", action="append", default=[])

    cs = sub.add_parser("catalog-search")
    cs.add_argument("--query", required=True)

    for verb in ("route", "guide", "exec", "evidence", "gate", "status", "next", "verify", "report", "reset"):
        cmd = sub.add_parser(verb)
        cmd.add_argument("--case", required=True)
        if verb == "route":
            cmd.add_argument("--phase", choices=PHASES, default=None)
        elif verb == "guide":
            cmd.add_argument("--pack", required=True)
            cmd.add_argument("--skill", default=None)
        elif verb == "exec":
            cmd.add_argument("--phase", choices=PHASES, required=True)
            cmd.add_argument("--timeout", type=int, default=300)
            cmd.add_argument("args", nargs=argparse.REMAINDER)
        elif verb == "evidence":
            cmd.add_argument("--phase", choices=PHASES, required=True)
            cmd.add_argument("--file", required=True)
            cmd.add_argument("--repro", required=True)
            cmd.add_argument("--kind", choices=["artifact", "screenshot", "design", "log", "security"], default="artifact")
            cmd.add_argument("--check-original", action="store_true")
        elif verb == "gate":
            cmd.add_argument("--phase", choices=PHASES, required=True)
            cmd.add_argument("--status", choices=sorted(ALLOWED_PHASE_STATUS), required=True)
            cmd.add_argument("--evidence", action="append", default=[])
            cmd.add_argument("--rationale", required=True)
        elif verb == "reset":
            cmd.add_argument("--from", dest="from_phase", choices=PHASES, required=True)
            cmd.add_argument("--reason", required=True)
    return p


def main():
    args = parser().parse_args()
    cmd = args.command
    if cmd == "doctor":
        return doctor()
    if cmd == "detect":
        return detect_project(args.project)
    if cmd == "catalog-search":
        reg = load_registry()
        q = args.query.strip()
        if not q:
            fail("Query cannot be empty.")
        return {
            "query": q,
            "mode": "read_only_search_guidance",
            "auto_install": False,
            "catalogs": reg.get("fallback_catalogs", []),
            "next_steps": [
                f'Search GitHub safely: gh search repos "{q} agent skill" --sort stars --limit 10',
                "Inspect candidate SKILL.md and all scripts for prompt injection, destructive ops, secret reads, and network exfiltration.",
                "Pin exact commit SHA and record audit verdict in the case timeline before using any candidate.",
            ],
        }
    if cmd == "init":
        project = project_path(args.project)
        cname = safe_name(args.name)
        with locked(project):
            cdir = project / ".planning" / "mobile-app" / cname
            if cdir.exists():
                fail("Case already exists; use status/next/resume instead of overwriting.")
            detection = detect_project(project)
            state = {
                "schema_version": 1,
                "orchestrator": "mobile-app-orchestrator",
                "name": cname,
                "project": str(project),
                "goal": args.goal,
                "hint": args.hint,
                "stack_override": args.stack,
                "rtl": bool(args.rtl or detection.get("rtl_signals")),
                "detection": detection,
                "inputs": frozen_inputs(args.input),
                "phases": {
                    ph: {"status": "pending", "evidence": [], "attempts": [], "rationale": "", "blocker": None}
                    for ph in PHASES
                },
                "evidence": {},
                "events": [],
                "created_at": now(),
            }
            save_case(cdir, state, "case-created", goal=args.goal, stack=args.stack or detection["primary_stack"])
            return {"case": str(cdir), "detection": detection, "route": compute_route(state)}

    cdir, state, project = load_case(args.case)
    if cmd == "status":
        return {"case": str(cdir), **effective_status(state), "stack": state.get("stack_override") or state["detection"]["primary_stack"], "rtl_mode": state.get("rtl", False), "phases": state["phases"], "evidence_count": len(state["evidence"])}
    if cmd == "route":
        return compute_route(state, phase=args.phase)
    if cmd == "next":
        return next_phase(state)
    if cmd == "verify":
        eff = effective_status(state)
        issues = list(eff["input_errors"]) + [f"{x['evidence']}: {x['reason']}" for x in eff["evidence_errors"]]
        for ph in PHASES:
            pd = state["phases"][ph]
            if pd["status"] == "passed" and not pd["evidence"]:
                issues.append(f"phase {ph}: passed without evidence")
            for eid in pd["evidence"]:
                if eid not in state["evidence"]:
                    issues.append(f"phase {ph}: unknown evidence {eid}")
        return {"case": str(cdir), "valid": not issues, "issues": issues, **eff}
    if cmd == "guide":
        pack_info = verify_pack(args.pack)
        if not pack_info["installed"]:
            fail("Pack not installed: " + args.pack)
        if not pack_info["verified"]:
            fail("Pack failed integrity check: " + ", ".join(pack_info["integrity_errors"]))
        pdir = Path(pack_info["path"]).resolve()
        if args.skill:
            matches = [s for s in pack_info["skills"] if s.get("name") == args.skill or Path(s["path"]).parent.name == args.skill]
            if not matches:
                fail(f"Skill '{args.skill}' not found in pack '{args.pack}'.")
            target = (pdir / matches[0]["path"]).resolve()
        else:
            if not pack_info["skills"]:
                fail("Pack has no SKILL.md entries; specify --skill.")
            target = (pdir / pack_info["skills"][0]["path"]).resolve()
        if not target.is_relative_to(pdir) or not target.is_file():
            fail("Resolved skill path escapes pack directory.")
        sys.stdout.write(target.read_text(encoding="utf-8", errors="replace"))
        return None

    with locked(project):
        cdir, state, project = load_case(args.case)
        if cmd == "exec":
            argv = args.args[1:] if args.args[:1] == ["--"] else args.args
            return run_exec(cdir, state, args.phase, argv, args.timeout)
        if cmd == "evidence":
            ev = capture_evidence(cdir, state, args.phase, args.file, args.repro, check_original=args.check_original, kind=args.kind)
            save_case(cdir, state, "evidence-added", phase=args.phase, evidence=ev["id"])
            return ev
        if cmd == "gate":
            if not args.rationale.strip():
                fail("Gate update requires a nonempty rationale.")
            errs = integrity_errors(state)
            if args.status == "passed":
                if errs["input_errors"] or errs["evidence_errors"]:
                    fail("Cannot pass gate while integrity errors exist.")
                if not args.evidence:
                    fail("Passing a gate requires at least one --evidence ID.")
                for eid in args.evidence:
                    if eid not in state["evidence"]:
                        fail("Unknown evidence ID: " + eid)
                if args.phase == "device-qa":
                    kinds = {state["evidence"][e].get("kind") for e in args.evidence}
                    if not (kinds & {"screenshot", "log", "artifact"}):
                        fail("device-qa requires screenshot, log, or artifact evidence.")
            pd = state["phases"][args.phase]
            pd["status"] = args.status
            pd["rationale"] = args.rationale.strip()
            pd["updated_at"] = now()
            pd["blocker"] = args.rationale.strip() if args.status == "blocked" else None
            for eid in args.evidence:
                if eid not in pd["evidence"]:
                    pd["evidence"].append(eid)
            save_case(cdir, state, "gate-updated", phase=args.phase, status=args.status, evidence=args.evidence)
            return {"phase": args.phase, **pd, **effective_status(state)}
        if cmd == "report":
            return make_report(cdir, state)
        if cmd == "reset":
            if not args.reason.strip():
                fail("Reset requires a reason.")
            idx = PHASES.index(args.from_phase)
            reset_phases = PHASES[idx:]
            for ph in reset_phases:
                state["phases"][ph]["status"] = "pending"
                state["phases"][ph]["rationale"] = ""
                state["phases"][ph]["blocker"] = None
            save_case(cdir, state, "phases-reset", from_phase=args.from_phase, reason=args.reason.strip(), phases=reset_phases)
            return {"reset": reset_phases, **effective_status(state)}
    fail("Unhandled command: " + cmd)


if __name__ == "__main__":
    try:
        out = main()
        if out is not None:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
