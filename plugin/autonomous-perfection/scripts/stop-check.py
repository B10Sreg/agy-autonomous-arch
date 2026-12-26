#!/usr/bin/env python3
"""Stop lifecycle hook enforcing git cleanliness, tests, WORKLOG.md, and plan completion."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

STATE_TTL_SECONDS = 7 * 86400
DEFAULT_STATE_FILE = "/tmp/agy-autonomous-perfection-state.json"

WRITE_TOOLS = {
    "write_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
    "write_to_file",
    "create_file",
    "delete_file",
}

PLAN_FILENAMES = {
    "todo.md",
    "tasks.md",
    "plan.md",
    "roadmap.md",
    "backlog.md",
    "scaling.md",
    "next_steps.md",
    "next-steps.md",
    "checklist.md",
    "implementation_plan.md",
}

UNCHECKED_RE = re.compile(r"^\s*[-*]\s+\[\s\]\s+(.+)")
GIT_COMMIT_OR_INIT_RE = re.compile(r"\bgit\s+(?:commit|init)\b")


def emit(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_cmd(
    cmd: List[str],
    cwd: str,
    timeout: int = 5,
    env: Optional[Dict[str, str]] = None,
) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def get_state_path() -> Path:
    return Path(os.environ.get("AGY_STOP_STATE_FILE", DEFAULT_STATE_FILE))


def load_state() -> Dict[str, Any]:
    path = get_state_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("conversations", {})
                data.setdefault("turns", {})
                return data
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {"conversations": {}, "turns": {}}


def save_state(state: Dict[str, Any]) -> None:
    now = time.time()
    for bucket_name in ("conversations", "turns"):
        bucket = state.get(bucket_name)
        if not isinstance(bucket, dict):
            state[bucket_name] = {}
            continue
        stale_keys = [
            key
            for key, value in bucket.items()
            if not isinstance(value, dict)
            or now - float(value.get("updated_at", now)) > STATE_TTL_SECONDS
        ]
        for key in stale_keys:
            bucket.pop(key, None)

    path = get_state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
        tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
    except OSError:
        pass


def inspect_transcript(
    transcript_path: str,
    last_user_input: str,
) -> Tuple[str, bool, bool, bool]:
    did_write_tool = False
    did_git_commit = False
    touched_worklog = False
    entries: List[Dict[str, Any]] = []

    if transcript_path and os.path.isfile(transcript_path):
        try:
            with open(transcript_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(obj, dict):
                        entries.append(obj)
        except OSError:
            entries = []

    last_user_idx = -1
    last_user_entry: Optional[Dict[str, Any]] = None
    for idx, entry in enumerate(entries):
        if entry.get("type") == "USER_INPUT":
            last_user_idx = idx
            last_user_entry = entry

    if last_user_entry is not None:
        step_id = last_user_entry.get("step_index", last_user_idx)
        turn_id = f"step-{step_id}"
        scan_entries = entries[last_user_idx + 1 :]
    else:
        digest = hashlib.sha1((last_user_input or "").encode("utf-8")).hexdigest()[:16]
        turn_id = f"input-{digest}"
        scan_entries = entries

    for entry in scan_entries:
        tool_calls = entry.get("tool_calls")
        if not isinstance(tool_calls, list):
            continue
        for call in tool_calls:
            if not isinstance(call, dict):
                continue
            name = str(call.get("name", ""))
            args = call.get("args", {})
            args_str = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
            args_lower = args_str.lower()

            if name in WRITE_TOOLS:
                did_write_tool = True
                if "worklog.md" in args_lower:
                    touched_worklog = True
            elif name == "run_command":
                if GIT_COMMIT_OR_INIT_RE.search(args_str):
                    did_git_commit = True
                if "worklog.md" in args_lower:
                    touched_worklog = True

    return turn_id, did_write_tool, did_git_commit, touched_worklog


def detect_git_state(cwd: str) -> Tuple[bool, str, Optional[str], List[str]]:
    res = run_cmd(["git", "-C", cwd, "rev-parse", "--show-toplevel"], cwd=cwd, timeout=5)
    if res is None or res.returncode != 0 or not res.stdout.strip():
        return False, cwd, None, []

    project_root = res.stdout.strip()

    head_res = run_cmd(["git", "-C", project_root, "rev-parse", "HEAD"], cwd=project_root, timeout=5)
    current_head = head_res.stdout.strip() if head_res and head_res.returncode == 0 and head_res.stdout.strip() else None

    status_res = run_cmd(
        ["git", "-C", project_root, "status", "--porcelain"],
        cwd=project_root,
        timeout=5,
    )
    dirty_lines: List[str] = []
    if status_res and status_res.returncode == 0:
        dirty_lines = [line.rstrip() for line in status_res.stdout.splitlines() if line.strip()]

    return True, project_root, current_head, dirty_lines


def head_touched_worklog(project_root: str) -> bool:
    res = run_cmd(
        ["git", "-C", project_root, "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "HEAD"],
        cwd=project_root,
        timeout=5,
    )
    if not res or res.returncode != 0:
        return False
    for line in res.stdout.splitlines():
        if Path(line.strip()).name.lower() == "worklog.md":
            return True
    return False


def detect_verify_command(project_root: str) -> Optional[Tuple[List[str], bool]]:
    """Return (command_list, is_pytest) or None if no safe command is detected."""
    root = Path(project_root)

    verify_sh = root / "scripts" / "verify.sh"
    if verify_sh.is_file() and os.access(verify_sh, os.X_OK):
        return ([str(verify_sh)], False)

    if shutil.which("pytest"):
        has_pytest_config = (
            (root / "pytest.ini").is_file()
            or (root / "conftest.py").is_file()
            or (root / "tests").is_dir()
        )
        if not has_pytest_config and (root / "pyproject.toml").is_file():
            try:
                pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8", errors="ignore")
                if "pytest" in pyproject_text.lower():
                    has_pytest_config = True
            except OSError:
                pass
        if has_pytest_config:
            return (["pytest", "-q"], True)

    pkg_json = root / "package.json"
    if pkg_json.is_file() and (root / "node_modules").is_dir() and shutil.which("npm"):
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
            test_script = str((pkg.get("scripts") or {}).get("test", "")).strip()
            test_lower = test_script.lower()
            if (
                test_script
                and "no test specified" not in test_lower
                and not ("--watch" in test_lower and "run" not in test_lower)
            ):
                return (["npm", "test"], False)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    if (root / "Cargo.toml").is_file() and shutil.which("cargo"):
        return (["cargo", "test", "--quiet"], False)

    if (root / "go.mod").is_file() and shutil.which("go"):
        return (["go", "test", "./..."], False)

    return None


def scan_unchecked_items(project_root: str) -> List[str]:
    root = Path(project_root)
    candidate_dirs = [root]
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        candidate_dirs.append(docs_dir)

    items: List[str] = []
    seen_files = set()

    for directory in candidate_dirs:
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file():
                continue
            if entry.name.lower() not in PLAN_FILENAMES:
                continue
            resolved = str(entry.resolve())
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            try:
                rel = entry.relative_to(root).as_posix()
                lines = entry.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, start=1):
                match = UNCHECKED_RE.match(line)
                if match:
                    text = match.group(1).strip()
                    items.append(f"{rel}:{lineno}: {text}")

    return items


def continue_with(
    state: Dict[str, Any],
    turn_state: Dict[str, Any],
    reason: str,
) -> None:
    turn_state["continuations"] = int(turn_state.get("continuations", 0)) + 1
    turn_state["updated_at"] = time.time()
    save_state(state)
    emit({"decision": "continue", "reason": reason})


def main() -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        emit({"decision": "allow"})
        return

    payload = json.loads(raw)
    if not isinstance(payload, dict):
        emit({"decision": "allow"})
        return

    termination_reason = str(payload.get("terminationReason", "") or "")
    if termination_reason and termination_reason != "NO_TOOL_CALL":
        emit({"decision": "allow"})
        return

    if payload.get("fullyIdle") is False:
        emit({"decision": "allow"})
        return

    workspace_paths = payload.get("workspacePaths") or []
    cwd = payload.get("cwd") or (workspace_paths[0] if isinstance(workspace_paths, list) and workspace_paths else "")
    if not cwd or not os.path.isdir(cwd):
        emit({"decision": "allow"})
        return

    conversation_id = str(payload.get("conversationId", "default") or "default")
    transcript_path = str(payload.get("transcriptPath", "") or "")
    last_user_input = str(payload.get("lastUserInput", "") or "")

    turn_id, did_write_tool, did_git_commit, touched_worklog = inspect_transcript(
        transcript_path, last_user_input
    )

    max_continuations = int(os.environ.get("AGY_STOP_MAX_RETRIES", "8"))
    state = load_state()

    conv_state = state["conversations"].setdefault(conversation_id, {})
    conv_last_head = conv_state.get("last_head")

    turn_key = f"{conversation_id}:{turn_id}"
    turn_state = state["turns"].setdefault(
        turn_key,
        {
            "continuations": 0,
            "audit_done": False,
            "last_unchecked_sig": "",
            "tests_passed_head": None,
            "updated_at": time.time(),
        },
    )

    if int(turn_state.get("continuations", 0)) >= max_continuations:
        emit({"decision": "allow"})
        return

    in_git, project_root, current_head, dirty_lines = detect_git_state(cwd)
    head_changed = bool(conv_last_head and current_head and conv_last_head != current_head)
    did_work = bool(dirty_lines) or did_write_tool or did_git_commit or head_changed

    if not did_work:
        conv_state["last_head"] = current_head
        conv_state["updated_at"] = time.time()
        turn_state["updated_at"] = time.time()
        save_state(state)
        emit({"decision": "allow"})
        return

    # Gate 1: Uncommitted Git Changes
    if in_git and dirty_lines:
        shown = "\n".join(f"  - {line}" for line in dirty_lines[:20])
        extra = f"\n  ... и ещё {len(dirty_lines) - 20} записей" if len(dirty_lines) > 20 else ""
        reason = (
            "[Autonomous Perfection — Gate 1/5: Незакоммиченные изменения]\n"
            "В репозитории остались незакоммиченные файлы:\n"
            f"{shown}{extra}\n\n"
            "Перед завершением проверь `git diff`, убери или добавь в `.gitignore` временные файлы/секреты, "
            "убедись что `WORKLOG.md` обновлён, прогони проверки и сделай чистые атомарные `git commit`."
        )
        continue_with(state, turn_state, reason)
        return

    # Gate 2: Automated Project Verification
    skip_tests = bool(
        in_git and current_head and turn_state.get("tests_passed_head") == current_head
    )
    if not skip_tests:
        detected = detect_verify_command(project_root)
        if detected is not None:
            cmd, is_pytest = detected
            env = os.environ.copy()
            env["CI"] = "true"
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=project_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                proc = None
            except OSError:
                proc = None

            if proc is not None:
                ok = proc.returncode == 0 or (is_pytest and proc.returncode == 5)
                if not ok:
                    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                    tail = "\n".join(combined.splitlines()[-35:])
                    cmd_str = " ".join(cmd)
                    reason = (
                        "[Autonomous Perfection — Gate 2/5: Проверка проекта не прошла]\n"
                        f"Команда `{cmd_str}` завершилась с кодом {proc.returncode}.\n"
                        f"Последние строки вывода:\n```\n{tail}\n```\n\n"
                        "Исправь причину падения, снова прогони проверки до зелёного результата, "
                        "обнови `WORKLOG.md` и закоммить исправления."
                    )
                    continue_with(state, turn_state, reason)
                    return
                if current_head:
                    turn_state["tests_passed_head"] = current_head

    # Gate 3: WORKLOG.md Logging
    worklog_exists = (Path(project_root) / "WORKLOG.md").is_file()
    worklog_dirty = any("worklog.md" in line.lower() for line in dirty_lines)
    worklog_in_head = bool(
        in_git and current_head and (head_changed or did_git_commit) and head_touched_worklog(project_root)
    )
    worklog_updated = touched_worklog or worklog_dirty or worklog_in_head

    if not worklog_exists or not worklog_updated:
        if not worklog_exists:
            issue = "Файл `WORKLOG.md` в корне проекта отсутствует."
        else:
            issue = "Файл `WORKLOG.md` не был обновлён в рамках этого этапа работы."
        reason = (
            "[Autonomous Perfection — Gate 3/5: Журнал WORKLOG.md]\n"
            f"{issue}\n\n"
            "Запиши в `WORKLOG.md` (в корне проекта) хронологическую запись с датой/временем UTC, "
            "целью/этапом, всеми выполненными действиями и изменёнными файлами, результатами проверок, "
            "хэшами/сообщениями коммитов и заметками по следующим шагам/масштабированию. "
            "Если проект под Git — закоммить обновлённый `WORKLOG.md`."
        )
        continue_with(state, turn_state, reason)
        return

    # Gate 4: Unchecked Tasks, Scaling Plans & Optional Items Scanner
    unchecked = scan_unchecked_items(project_root)
    if unchecked:
        sig = hashlib.sha1("\n".join(unchecked).encode("utf-8")).hexdigest()
        if turn_state.get("last_unchecked_sig") != sig:
            turn_state["last_unchecked_sig"] = sig
            shown = "\n".join(f"  - {item}" for item in unchecked[:15])
            extra = f"\n  ... и ещё {len(unchecked) - 15} пунктов" if len(unchecked) > 15 else ""
            reason = (
                "[Autonomous Perfection — Gate 4/5: Незавершённые задачи / планы масштабирования]\n"
                "В файлах планирования найдены неотмеченные пункты `- [ ]`:\n"
                f"{shown}{extra}\n\n"
                "Выполни все реализуемые пункты — включая опциональные улучшения и планы по масштабированию. "
                "Отметь завершённые пункты как `[x]`, прогони проверки, обнови `WORKLOG.md` и закоммить изменения. "
                "Если какой-то пункт объективно заблокирован внешними причинами или требует решения пользователя, "
                "явно зафиксируй блокер в файле плана и в итоговом ответе."
            )
            continue_with(state, turn_state, reason)
            return

    # Gate 5: Mandatory Final Self-Audit & Scaling/Next-Steps Check
    if not turn_state.get("audit_done"):
        turn_state["audit_done"] = True
        reason = (
            "[Autonomous Perfection — Gate 5/5: Финальный самоаудит]\n"
            "Перед завершением выполни обязательный финальный аудит:\n"
            "1. Проверь качество изменений (граничные случаи, обработка ошибок, отсутствие заглушек/`TODO`/`FIXME`).\n"
            "2. Убедись, нет ли в репозитории или плане неописанных/невыполненных планов по масштабированию, "
            "следующих этапов или опциональных задач; если есть реализуемые — выполни их, проверь, залогируй и закоммить.\n"
            "3. Подтверди, что проверки зелёные, `WORKLOG.md` актуален и `git status` чист.\n"
            "4. В финальном ответе в чате подробно опиши каждое выполненное действие, проверки и коммиты."
        )
        continue_with(state, turn_state, reason)
        return

    # All gates passed
    conv_state["last_head"] = current_head
    conv_state["updated_at"] = time.time()
    turn_state["updated_at"] = time.time()
    save_state(state)
    emit({"decision": "allow"})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        emit({"decision": "allow"})
        sys.exit(0)
