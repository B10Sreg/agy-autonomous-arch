#!/usr/bin/env python3
"""Idempotent picom config patcher to prevent Open Skydive overlay blur/dimming."""

import argparse
import re
import shutil
import sys
from pathlib import Path
from typing import List, Tuple

TARGET_CLASS = "open-skydive"
MARKER_BEGIN = "# BEGIN open-skydive"
MARKER_END = "# END open-skydive"

LEGACY_RULES = {
    "shadow-exclude": f"\"class_g = '{TARGET_CLASS}'\"",
    "blur-background-exclude": f"\"class_g = '{TARGET_CLASS}'\"",
    "rounded-corners-exclude": f"\"class_g = '{TARGET_CLASS}'\"",
    "focus-exclude": f"\"class_g = '{TARGET_CLASS}'\"",
    "unredir-if-possible-exclude": f"\"class_g = '{TARGET_CLASS}'\"",
    "opacity-rule": f"\"100:class_g = '{TARGET_CLASS}'\"",
}

MODERN_RULE_LINE = (
    f"  {{ match = \"class_g = '{TARGET_CLASS}'\"; "
    "blur-background = false; shadow = false; corner-radius = 0; "
    "opacity = 1.0; unredir = false; },"
)

FALLBACK_BLOCK = "\n".join(
    [
        MARKER_BEGIN,
        *(f"{key} = [ {val} ];" for key, val in LEGACY_RULES.items()),
        MARKER_END,
    ]
)

BLOCK_RE = re.compile(
    r"\n?" + re.escape(MARKER_BEGIN) + r".*?" + re.escape(MARKER_END) + r"\n?",
    re.DOTALL,
)

MODERN_RULES_RE = re.compile(
    r"^(?P<indent>[ \t]*)rules\s*=\s*\((?P<body>.*?)\)\s*;",
    re.DOTALL | re.MULTILINE,
)

QUOTED_ITEM_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')


def _legacy_array_re(key: str) -> re.Pattern:
    return re.compile(
        rf"^(?P<prefix>[ \t]*{re.escape(key)}\s*=\s*\[)(?P<body>.*?)(?P<suffix>\][ \t]*;)",
        re.DOTALL | re.MULTILINE,
    )


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"(?m)//.*$", "", text)
    text = re.sub(r"(?m)#.*$", "", text)
    return text


def _append_to_legacy_array(prefix: str, body: str, suffix: str, entry: str) -> str:
    if TARGET_CLASS in body:
        return f"{prefix}{body}{suffix}"

    is_multiline = "\n" in body
    stripped_no_comments = _strip_comments(body).strip()

    if not stripped_no_comments:
        if is_multiline:
            return f"{prefix}\n  {entry}\n{suffix}"
        return f"{prefix} {entry} {suffix}"

    if not is_multiline:
        inner = body.rstrip()
        if not _strip_comments(inner).rstrip().endswith(","):
            inner = inner + ","
        return f"{prefix}{inner} {entry} {suffix}"

    lines = body.splitlines(keepends=True)
    # Find last line containing a non-comment token (usually a quoted string)
    last_idx = -1
    for i in range(len(lines) - 1, -1, -1):
        if _strip_comments(lines[i]).strip():
            last_idx = i
            break

    if last_idx == -1:
        return f"{prefix}\n  {entry}\n{suffix}"

    line = lines[last_idx]
    match_indent = re.match(r"^[ \t]*", line)
    item_indent = match_indent.group(0) if match_indent else "  "

    # Separate trailing comment and newline so comma goes before any /* ... */ comment
    nl = "\n" if line.endswith("\n") else ""
    no_nl = line[:-1] if nl else line
    comment_match = re.search(r"(\s*(?:/\*.*\*/|//.*|#.*))$", no_nl)
    if comment_match:
        code_part = no_nl[: comment_match.start()]
        comment_part = comment_match.group(1)
    else:
        code_part = no_nl
        comment_part = ""

    if not code_part.rstrip().endswith(","):
        code_part = code_part.rstrip() + ","

    lines[last_idx] = f"{code_part}{comment_part}{nl}"
    insert_line = f"{item_indent}{entry}\n"
    if not lines[last_idx].endswith("\n"):
        lines[last_idx] += "\n"
    lines.insert(last_idx + 1, insert_line)
    return f"{prefix}{''.join(lines)}{suffix}"


def _remove_from_legacy_array(prefix: str, body: str, suffix: str) -> str:
    if TARGET_CLASS not in body:
        return f"{prefix}{body}{suffix}"

    is_multiline = "\n" in body
    if not is_multiline:
        items = [m.group(0) for m in QUOTED_ITEM_RE.finditer(body)]
        kept = [item for item in items if TARGET_CLASS not in item]
        if not kept:
            return f"{prefix} {suffix}"
        return f"{prefix} {', '.join(kept)} {suffix}"

    raw_lines = body.splitlines()
    kept_lines: List[str] = []
    for line in raw_lines:
        if TARGET_CLASS in line:
            continue
        kept_lines.append(line)

    # Remove trailing comma from the last remaining item line (preserving comments)
    last_idx = -1
    for i in range(len(kept_lines) - 1, -1, -1):
        if _strip_comments(kept_lines[i]).strip():
            last_idx = i
            break

    if last_idx != -1:
        line = kept_lines[last_idx]
        comment_match = re.search(r"(\s*(?:/\*.*\*/|//.*|#.*))$", line)
        if comment_match:
            code_part = line[: comment_match.start()]
            comment_part = comment_match.group(1)
        else:
            code_part = line
            comment_part = ""
        code_part = re.sub(r",\s*$", "", code_part)
        kept_lines[last_idx] = f"{code_part}{comment_part}"

    # Rebuild cleanly
    if not any(l.strip() for l in kept_lines):
        return f"{prefix}{suffix}"
    new_body = "\n".join(kept_lines)
    if body.startswith("\n") and not new_body.startswith("\n"):
        new_body = "\n" + new_body
    if body.endswith("\n") and not new_body.endswith("\n"):
        new_body = new_body + "\n"
    return f"{prefix}{new_body}{suffix}"


def patch_content(content: str) -> Tuple[str, bool, List[str]]:
    actions: List[str] = []
    updated = content

    modern_match = MODERN_RULES_RE.search(updated)
    if modern_match:
        body = modern_match.group("body")
        if TARGET_CLASS not in body:
            indent = modern_match.group("indent")
            new_body = body.rstrip() + f"\n{indent}{MODERN_RULE_LINE}\n{indent}"
            if not body.startswith("\n"):
                new_body = "\n" + new_body.lstrip("\n")
            replacement = f"{indent}rules = ({new_body});"
            updated = (
                updated[: modern_match.start()]
                + replacement
                + updated[modern_match.end() :]
            )
            actions.append("rules")
        return updated, updated != content, actions

    found_legacy = False
    for key, entry in LEGACY_RULES.items():
        pattern = _legacy_array_re(key)
        match = pattern.search(updated)
        if match:
            found_legacy = True
            new_chunk = _append_to_legacy_array(
                match.group("prefix"), match.group("body"), match.group("suffix"), entry
            )
            if new_chunk != match.group(0):
                updated = updated[: match.start()] + new_chunk + updated[match.end() :]
                actions.append(key)

    if not found_legacy:
        if MARKER_BEGIN not in updated:
            sep = "" if (not updated or updated.endswith("\n\n")) else ("\n" if updated.endswith("\n") else "\n\n")
            updated = updated + sep + FALLBACK_BLOCK + "\n"
            actions.append("fallback-block")

    return updated, updated != content, actions


def revert_content(content: str) -> Tuple[str, bool, List[str]]:
    actions: List[str] = []
    updated = content

    if MARKER_BEGIN in updated and MARKER_END in updated:
        new_updated = BLOCK_RE.sub("\n", updated)
        if new_updated != updated:
            updated = new_updated.rstrip() + ("\n" if new_updated.strip() else "")
            actions.append("fallback-block")

    modern_match = MODERN_RULES_RE.search(updated)
    if modern_match and TARGET_CLASS in modern_match.group("body"):
        body = modern_match.group("body")
        kept = [line for line in body.splitlines() if TARGET_CLASS not in line]
        indent = modern_match.group("indent")
        new_body = "\n".join(kept)
        if body.endswith("\n") and new_body and not new_body.endswith("\n"):
            new_body += "\n"
        replacement = f"{indent}rules = ({new_body});"
        updated = (
            updated[: modern_match.start()]
            + replacement
            + updated[modern_match.end() :]
        )
        actions.append("rules")

    for key in LEGACY_RULES:
        pattern = _legacy_array_re(key)
        match = pattern.search(updated)
        if match and TARGET_CLASS in match.group("body"):
            new_chunk = _remove_from_legacy_array(
                match.group("prefix"), match.group("body"), match.group("suffix")
            )
            if new_chunk != match.group(0):
                updated = updated[: match.start()] + new_chunk + updated[match.end() :]
                actions.append(key)

    return updated, updated != content, actions


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Idempotently add or revert Open Skydive exclusions in picom configs."
    )
    parser.add_argument("--dry-run", action="store_true", help="Show changes without writing files.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 0 if all files are already patched, 1 if any file needs patching.",
    )
    parser.add_argument(
        "--revert",
        action="store_true",
        help="Remove Open Skydive entries added by this script.",
    )
    parser.add_argument("files", nargs="+", help="Path(s) to picom config or template file(s).")
    args = parser.parse_args()

    if args.check and args.revert:
        parser.error("--check and --revert are mutually exclusive.")

    needs_patch = False
    for raw_path in args.files:
        path = Path(raw_path)
        if not path.is_file():
            print(f"[skip] not found: {path}")
            continue

        content = path.read_text(encoding="utf-8")
        if args.revert:
            new_content, changed, actions = revert_content(content)
            verb = "reverted"
        else:
            new_content, changed, actions = patch_content(content)
            verb = "patched"

        if args.check:
            if changed:
                needs_patch = True
                print(f"[needs-patch] {path} ({', '.join(actions)})")
            else:
                print(f"[ok] {path}")
            continue

        if not changed:
            print(f"[unchanged] {path}")
            continue

        if args.dry_run:
            print(f"[dry-run] would {verb} {path} ({', '.join(actions)})")
            continue

        backup = path.with_name(path.name + ".bak")
        if not backup.exists():
            shutil.copy2(path, backup)
            print(f"[backup] {backup}")

        path.write_text(new_content, encoding="utf-8")
        print(f"[{verb}] {path} ({', '.join(actions)})")

    if args.check and needs_patch:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
