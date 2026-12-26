#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_NAME="autonomous-perfection"
PLUGIN_SRC="$SCRIPT_DIR/plugin/$PLUGIN_NAME"
PLUGIN_DIR="$HOME/.gemini/config/plugins/$PLUGIN_NAME"
LAUNCHER_DST="$HOME/.local/bin/open-skydive-desktop"
DESKTOP_DST="$HOME/.local/share/applications/open-skydive.desktop"
ICON_SVG_DST="$HOME/.local/share/icons/hicolor/scalable/apps/open-skydive.svg"
ICON_PNG_DST="$HOME/.local/share/icons/hicolor/512x512/apps/open-skydive.png"
SKYDIVE_REPO="https://github.com/Valen-Team/open-skydive.git"

SKYDIVE_DIR="$HOME/open-skydive"
OCR_LANG="eng+rus"
SKIP_PACMAN=0
SKIP_SKYDIVE=0
SKIP_DESKTOP=0
SKIP_PICOM=0
WITH_SPEECH=0
DRY_RUN=0
DO_VERIFY=0
DO_UNINSTALL=0
EXTRA_PICOM_CONFIGS=()

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Automated Arch Linux installer for:
  - Arch system dependencies (X11/Xtst, scrot, tesseract eng+rus, espeak-ng, node/npm, python, git)
  - Valen-Team/open-skydive checkout & Electron desktop app launcher
  - Global Antigravity plugin "autonomous-perfection" (AGENTS.md, 5-gate Stop hook, Open-Skydive MCP)
  - Idempotent picom anti-blur rules for class_g = 'open-skydive'

Options:
  --skydive-dir <path>    Directory for open-skydive checkout (default: ~/open-skydive)
  --ocr-lang <lang>       Default SKYDIVE_OCR_LANG value (default: eng+rus)
  --picom-config <path>   Extra picom config or template path to patch (repeatable)
  --skip-pacman           Skip pacman package installation
  --skip-skydive          Skip cloning/updating open-skydive
  --skip-desktop          Skip npm ci and npx install-electron inside open-skydive
  --skip-picom            Skip patching picom configuration files
  --with-speech           Also run npm run voice:install inside open-skydive
  --dry-run               Print planned actions without making changes
  --verify                Verify existing installation
  --uninstall             Remove plugin & launcher and revert picom rules
  -h, --help              Show this help message
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --skydive-dir)
      [ "$#" -ge 2 ] || { echo "Missing value for --skydive-dir" >&2; exit 1; }
      SKYDIVE_DIR="$2"
      shift 2
      ;;
    --ocr-lang)
      [ "$#" -ge 2 ] || { echo "Missing value for --ocr-lang" >&2; exit 1; }
      OCR_LANG="$2"
      shift 2
      ;;
    --picom-config)
      [ "$#" -ge 2 ] || { echo "Missing value for --picom-config" >&2; exit 1; }
      EXTRA_PICOM_CONFIGS+=("$2")
      shift 2
      ;;
    --skip-pacman) SKIP_PACMAN=1; shift ;;
    --skip-skydive) SKIP_SKYDIVE=1; shift ;;
    --skip-desktop) SKIP_DESKTOP=1; shift ;;
    --skip-picom) SKIP_PICOM=1; shift ;;
    --with-speech) WITH_SPEECH=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --verify) DO_VERIFY=1; shift ;;
    --uninstall) DO_UNINSTALL=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# Normalize SKYDIVE_DIR to absolute path without trailing slash
if [[ "$SKYDIVE_DIR" != /* ]]; then
  SKYDIVE_DIR="$PWD/$SKYDIVE_DIR"
fi
SKYDIVE_DIR="${SKYDIVE_DIR%/}"

collect_picom_configs() {
  local -a found=()
  local candidate
  for candidate in \
    "$HOME/.config/picom/picom.conf" \
    "$HOME/.config/picom.conf" \
    "${EXTRA_PICOM_CONFIGS[@]+"${EXTRA_PICOM_CONFIGS[@]}"}"; do
    [ -n "$candidate" ] || continue
    if [ -f "$candidate" ]; then
      found+=("$candidate")
    fi
  done
  if [ "${#found[@]}" -gt 0 ]; then
    printf '%s\n' "${found[@]}"
  fi
}

check_node_version() {
  local node_bin="$1"
  local ver
  ver="$("$node_bin" -v 2>/dev/null || echo "")"
  if [ -z "$ver" ]; then
    echo "WARN: could not determine Node.js version at $node_bin" >&2
    return
  fi
  python3 - "$ver" <<'PYEOF'
import re, sys
raw = sys.argv[1].lstrip("v")
m = re.match(r"(\d+)\.(\d+)\.(\d+)", raw)
if not m:
    sys.exit(0)
ver = tuple(int(x) for x in m.groups())
if ver < (22, 12, 0):
    print(f"WARN: Node.js {raw} detected; open-skydive MCP requires Node.js >= 22.12.0", file=sys.stderr)
PYEOF
}

run_verify() {
  local failed=0
  echo "==> Verifying autonomous-perfection & Open Skydive installation"

  local req
  for req in \
    "$PLUGIN_DIR/plugin.json" \
    "$PLUGIN_DIR/hooks.json" \
    "$PLUGIN_DIR/mcp_config.json" \
    "$PLUGIN_DIR/rules/AGENTS.md" \
    "$PLUGIN_DIR/scripts/stop-check.py"; do
    if [ ! -f "$req" ]; then
      echo "[FAIL] missing file: $req" >&2
      failed=1
    else
      echo "[OK]   exists: $req"
    fi
  done

  if [ -f "$PLUGIN_DIR/scripts/stop-check.py" ] && [ ! -x "$PLUGIN_DIR/scripts/stop-check.py" ]; then
    echo "[FAIL] not executable: $PLUGIN_DIR/scripts/stop-check.py" >&2
    failed=1
  fi

  local jf
  for jf in "$PLUGIN_DIR/plugin.json" "$PLUGIN_DIR/hooks.json" "$PLUGIN_DIR/mcp_config.json"; do
    if [ -f "$jf" ]; then
      if python3 -m json.tool "$jf" >/dev/null 2>&1; then
        echo "[OK]   valid JSON: $jf"
      else
        echo "[FAIL] invalid JSON: $jf" >&2
        failed=1
      fi
    fi
  done

  local tf
  for tf in "$PLUGIN_DIR/mcp_config.json" "$PLUGIN_DIR/rules/AGENTS.md" "$LAUNCHER_DST" "$DESKTOP_DST"; do
    if [ -f "$tf" ]; then
      if grep -qE '__[A-Z0-9_]+__' "$tf"; then
        echo "[FAIL] unresolved placeholder in: $tf" >&2
        failed=1
      else
        echo "[OK]   rendered cleanly: $tf"
      fi
    fi
  done

  if [ -f "$LAUNCHER_DST" ] && [ -x "$LAUNCHER_DST" ]; then
    echo "[OK]   launcher executable: $LAUNCHER_DST"
  else
    echo "[FAIL] launcher missing or not executable: $LAUNCHER_DST" >&2
    failed=1
  fi

  if [ -f "$DESKTOP_DST" ]; then
    echo "[OK]   desktop entry exists: $DESKTOP_DST"
    if command -v desktop-file-validate >/dev/null 2>&1; then
      if desktop-file-validate "$DESKTOP_DST" >/dev/null 2>&1; then
        echo "[OK]   desktop entry valid: $DESKTOP_DST"
      else
        echo "[FAIL] invalid desktop entry: $DESKTOP_DST" >&2
        failed=1
      fi
    fi
  else
    echo "[FAIL] desktop entry missing: $DESKTOP_DST" >&2
    failed=1
  fi

  if command -v agy >/dev/null 2>&1; then
    if agy plugin validate "$PLUGIN_DIR" --strict >/dev/null 2>&1; then
      echo "[OK]   agy plugin validate --strict passed"
    else
      echo "[FAIL] agy plugin validate --strict failed" >&2
      failed=1
    fi
  else
    echo "[WARN] agy CLI not found on PATH (skipping agy plugin validate)"
  fi

  if [ -f "$SKYDIVE_DIR/desktop/mcp.mjs" ] && command -v node >/dev/null 2>&1; then
    if node "$SKYDIVE_DIR/desktop/mcp.mjs" --status >/dev/null 2>&1; then
      echo "[OK]   open-skydive MCP status check passed"
    else
      echo "[FAIL] open-skydive MCP --status failed" >&2
      failed=1
    fi
  else
    echo "[WARN] $SKYDIVE_DIR/desktop/mcp.mjs or node not found (skipping MCP status check)"
  fi

  local tool
  for tool in tesseract scrot; do
    if command -v "$tool" >/dev/null 2>&1; then
      echo "[OK]   tool available: $tool"
    else
      echo "[WARN] tool not found: $tool"
    fi
  done

  local picom_files=()
  while IFS= read -r line; do
    [ -n "$line" ] && picom_files+=("$line")
  done < <(collect_picom_configs)

  if [ "${#picom_files[@]}" -gt 0 ]; then
    if python3 "$SCRIPT_DIR/scripts/patch-picom.py" --check "${picom_files[@]}"; then
      echo "[OK]   picom config(s) contain open-skydive exclusions"
    else
      echo "[FAIL] picom config(s) missing open-skydive exclusions" >&2
      failed=1
    fi
  else
    echo "[WARN] no picom config files found to check"
  fi

  return "$failed"
}

run_uninstall() {
  echo "==> Uninstalling $PLUGIN_NAME"
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] would remove $PLUGIN_DIR"
    echo "[dry-run] would remove $LAUNCHER_DST"
    echo "[dry-run] would remove $DESKTOP_DST"
    echo "[dry-run] would remove $ICON_SVG_DST"
    echo "[dry-run] would remove $ICON_PNG_DST"
  else
    rm -rf "$PLUGIN_DIR"
    rm -f "$LAUNCHER_DST" "$DESKTOP_DST" "$ICON_SVG_DST" "$ICON_PNG_DST"
    if command -v update-desktop-database >/dev/null 2>&1; then
      update-desktop-database -q "$HOME/.local/share/applications" >/dev/null 2>&1 || true
    fi
    echo "[removed] $PLUGIN_DIR"
    echo "[removed] $LAUNCHER_DST"
    echo "[removed] $DESKTOP_DST"
    echo "[removed] $ICON_SVG_DST"
    echo "[removed] $ICON_PNG_DST"
  fi

  local picom_files=()
  while IFS= read -r line; do
    [ -n "$line" ] && picom_files+=("$line")
  done < <(collect_picom_configs)

  if [ "${#picom_files[@]}" -gt 0 ]; then
    local -a revert_args=(--revert)
    [ "$DRY_RUN" -eq 1 ] && revert_args+=(--dry-run)
    python3 "$SCRIPT_DIR/scripts/patch-picom.py" "${revert_args[@]}" "${picom_files[@]}"
  fi

  echo "Note: open-skydive repository at $SKYDIVE_DIR was left untouched."
}

if [ "$DO_VERIFY" -eq 1 ]; then
  run_verify
  exit $?
fi

if [ "$DO_UNINSTALL" -eq 1 ]; then
  run_uninstall
  exit 0
fi

# Step 1: Arch Linux packages
if [ "$SKIP_PACMAN" -eq 0 ]; then
  echo "==> Step 1/4: Installing Arch Linux dependencies via pacman"
  if ! command -v pacman >/dev/null 2>&1; then
    echo "ERROR: pacman not found. This installer targets Arch Linux (use --skip-pacman to override)." >&2
    exit 1
  fi
  PACMAN_PKGS=(
    git python nodejs npm libx11 libxtst xdotool xorg-xprop
    scrot tesseract tesseract-data-eng tesseract-data-rus espeak-ng
  )
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] sudo pacman -S --needed --noconfirm ${PACMAN_PKGS[*]}"
  else
    sudo pacman -S --needed --noconfirm "${PACMAN_PKGS[@]}"
  fi
else
  echo "==> Step 1/4: Skipping pacman (--skip-pacman)"
fi

NODE_BIN="$(command -v node || true)"
if [ -z "$NODE_BIN" ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    NODE_BIN="node"
    echo "[dry-run] node not found yet; using placeholder 'node' for preview"
  else
    echo "ERROR: node is not installed or not on PATH." >&2
    exit 1
  fi
else
  check_node_version "$NODE_BIN"
fi

# Step 2: Open Skydive repository & dependencies
if [ "$SKIP_SKYDIVE" -eq 0 ]; then
  echo "==> Step 2/4: Preparing open-skydive at $SKYDIVE_DIR"
  if [ -d "$SKYDIVE_DIR" ]; then
    if [ -d "$SKYDIVE_DIR/.git" ]; then
      if [ -n "$(git -C "$SKYDIVE_DIR" status --porcelain 2>/dev/null || true)" ]; then
        echo "[warn] existing checkout at $SKYDIVE_DIR has local changes; leaving untouched."
      else
        echo "[ok] existing clean checkout found at $SKYDIVE_DIR"
      fi
    elif [ -f "$SKYDIVE_DIR/desktop/mcp.mjs" ]; then
      echo "[ok] existing open-skydive directory found at $SKYDIVE_DIR"
    else
      echo "ERROR: $SKYDIVE_DIR exists and is not an open-skydive checkout." >&2
      exit 1
    fi
  else
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[dry-run] git clone $SKYDIVE_REPO $SKYDIVE_DIR"
    else
      git clone "$SKYDIVE_REPO" "$SKYDIVE_DIR"
    fi
  fi

  if [ "$SKIP_DESKTOP" -eq 0 ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[dry-run] (cd $SKYDIVE_DIR && npm ci && npx install-electron)"
    else
      (
        cd "$SKYDIVE_DIR"
        npm ci
        npx install-electron
      )
    fi
  else
    echo "    Skipping npm ci / install-electron (--skip-desktop)"
  fi

  if [ "$WITH_SPEECH" -eq 1 ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[dry-run] (cd $SKYDIVE_DIR && npm run voice:install)"
    else
      (
        cd "$SKYDIVE_DIR"
        npm run voice:install
      )
    fi
  fi
else
  echo "==> Step 2/4: Skipping open-skydive checkout (--skip-skydive)"
fi

# Step 3: Install global Antigravity plugin & launcher
echo "==> Step 3/4: Installing global plugin $PLUGIN_NAME into $PLUGIN_DIR"
if [ "$DRY_RUN" -eq 1 ]; then
  echo "[dry-run] mkdir -p $PLUGIN_DIR/rules $PLUGIN_DIR/scripts $HOME/.local/bin $HOME/.local/share/applications"
  echo "[dry-run] install plugin.json, hooks.json, stop-check.py, AGENTS.md, mcp_config.json"
  echo "[dry-run] render mcp_config.json with node=$NODE_BIN mcp=$SKYDIVE_DIR/desktop/mcp.mjs ocr=$OCR_LANG"
  echo "[dry-run] install launcher $LAUNCHER_DST"
  echo "[dry-run] install desktop entry $DESKTOP_DST"
  echo "[dry-run] install icons $ICON_SVG_DST and $ICON_PNG_DST (when present in $SKYDIVE_DIR/assets)"
else
  mkdir -p "$PLUGIN_DIR/rules" "$PLUGIN_DIR/scripts" "$HOME/.local/bin" "$HOME/.local/share/applications"
  cp "$PLUGIN_SRC/plugin.json" "$PLUGIN_DIR/plugin.json"
  cp "$PLUGIN_SRC/hooks.json" "$PLUGIN_DIR/hooks.json"
  cp "$PLUGIN_SRC/scripts/stop-check.py" "$PLUGIN_DIR/scripts/stop-check.py"
  chmod +x "$PLUGIN_DIR/scripts/stop-check.py"

  python3 - \
    "$PLUGIN_SRC/rules/AGENTS.md.tmpl" \
    "$PLUGIN_DIR/rules/AGENTS.md" \
    "$PLUGIN_SRC/mcp_config.json.tmpl" \
    "$PLUGIN_DIR/mcp_config.json" \
    "$SCRIPT_DIR/scripts/open-skydive-launch.sh" \
    "$LAUNCHER_DST" \
    "$SCRIPT_DIR/scripts/open-skydive.desktop.tmpl" \
    "$DESKTOP_DST" \
    "$NODE_BIN" \
    "$SKYDIVE_DIR" \
    "$OCR_LANG" <<'PYEOF'
import json
import sys
from pathlib import Path

(
    agents_src,
    agents_dst,
    mcp_src,
    mcp_dst,
    launcher_src,
    launcher_dst,
    desktop_src,
    desktop_dst,
    node_bin,
    skydive_dir,
    ocr_lang,
) = sys.argv[1:]

agents_text = Path(agents_src).read_text(encoding="utf-8")
agents_text = agents_text.replace("__SKYDIVE_DIR__", skydive_dir)
Path(agents_dst).write_text(agents_text, encoding="utf-8")

mcp_text = Path(mcp_src).read_text(encoding="utf-8")
mcp_data = json.loads(mcp_text)
server = mcp_data["mcpServers"]["open-skydive"]
server["command"] = node_bin
server["args"] = [f"{skydive_dir}/desktop/mcp.mjs"]
server["env"]["SKYDIVE_OCR_LANG"] = ocr_lang
Path(mcp_dst).write_text(json.dumps(mcp_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

launcher_text = Path(launcher_src).read_text(encoding="utf-8")
launcher_text = launcher_text.replace("__SKYDIVE_DIR__", skydive_dir)
Path(launcher_dst).write_text(launcher_text, encoding="utf-8")

def format_exec_path(path: str) -> str:
    if any(ch.isspace() for ch in path) or any(ch in path for ch in ('"', "\\")):
        escaped = path.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return path

desktop_text = Path(desktop_src).read_text(encoding="utf-8")
desktop_text = desktop_text.replace("__LAUNCHER_PATH__", format_exec_path(launcher_dst))
Path(desktop_dst).write_text(desktop_text, encoding="utf-8")
PYEOF
  chmod +x "$LAUNCHER_DST"
  chmod 644 "$DESKTOP_DST"

  if [ -f "$SKYDIVE_DIR/assets/icon.svg" ]; then
    mkdir -p "$(dirname "$ICON_SVG_DST")"
    cp "$SKYDIVE_DIR/assets/icon.svg" "$ICON_SVG_DST"
  fi
  if [ -f "$SKYDIVE_DIR/assets/icon.png" ]; then
    mkdir -p "$(dirname "$ICON_PNG_DST")"
    cp "$SKYDIVE_DIR/assets/icon.png" "$ICON_PNG_DST"
  fi
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q "$HOME/.local/share/applications" >/dev/null 2>&1 || true
  fi
  if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -f "$HOME/.local/share/icons/hicolor/index.theme" ]; then
    gtk-update-icon-cache -q -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
  fi

  if command -v agy >/dev/null 2>&1; then
    agy plugin validate "$PLUGIN_DIR" --strict
    agy plugin enable "$PLUGIN_NAME" >/dev/null 2>&1 || true
  else
    echo "[warn] agy CLI not found on PATH; skipping agy plugin validate/enable."
  fi
fi

# Step 4: Patch picom configs
if [ "$SKIP_PICOM" -eq 0 ]; then
  echo "==> Step 4/4: Patching picom configuration(s)"
  picom_files=()
  while IFS= read -r line; do
    [ -n "$line" ] && picom_files+=("$line")
  done < <(collect_picom_configs)

  if [ "${#picom_files[@]}" -gt 0 ]; then
    patch_args=()
    [ "$DRY_RUN" -eq 1 ] && patch_args+=(--dry-run)
    python3 "$SCRIPT_DIR/scripts/patch-picom.py" "${patch_args[@]}" "${picom_files[@]}"
  else
    echo "[skip] no picom config files detected (use --picom-config <path> to specify)."
  fi
else
  echo "==> Step 4/4: Skipping picom patching (--skip-picom)"
fi

echo ""
echo "==> Done!"
echo "Next steps:"
echo "  1. If picom was patched, restart it cleanly:"
echo "     - With picom-keeper.sh: pkill -f '[p]icom-keeper.sh'; sleep 0.5; pkill -x picom; sleep 0.3; DISPLAY=\${DISPLAY:-:0} PATH=\"\$HOME/.local/bin:\$PATH\" setsid -f bash /path/to/picom-keeper.sh ~/.config/picom/picom.conf >/tmp/picom-keeper.log 2>&1 </dev/null"
echo "     - Standalone picom:     pkill -x picom; sleep 0.3; picom -b --config ~/.config/picom/picom.conf"
echo "  2. Launch Open Skydive:     open-skydive-desktop"
echo "  3. In Open Skydive:         Settings -> Speech and action options -> enable 'Allow local MCP auto-discovery' and 'Find labels with local OCR', disable 'Guide only', then click 'Enable desktop'."
echo "  4. Start Antigravity CLI:   agy --dangerously-skip-permissions   (and use /goal inside chat for long autonomous runs)"
echo "  5. Verify anytime:          ./install.sh --verify"
