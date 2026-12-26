# WORKLOG

## 2026-12-26T05:51:30Z — Создание автоматического установщика `agy-autonomous-arch`

### Цель
Собрать переносимый, проверенный тестами автоматический установщик под Arch Linux для всей связки:
- системные зависимости Arch (`pacman`: X11/Xtst, `scrot`, `tesseract` `eng`+`rus`, `espeak-ng`, `node`/`npm`, `python`, `git`);
- `Valen-Team/open-skydive` + лаунчер `~/.local/bin/open-skydive-desktop`;
- глобальный плагин Antigravity `autonomous-perfection` (`1.1.1`) с правилами `AGENTS.md`, 5-ступенчатым `Stop`-хуком (`stop-check.py`) и `open-skydive` MCP (`SKYDIVE_OCR_LANG=eng+rus`);
- идемпотентный патчер `picom` (`scripts/patch-picom.py`) для устранения блюра от оверлея `open-skydive` (legacy, modern v12+ `rules = (...)`, fallback-блок, `--check`, `--dry-run`, `--revert`).

### Выполненные действия и созданные файлы
- `.gitignore`, `LICENSE` (MIT, 2026 B10Sreg), `README.md`
- `plugin/autonomous-perfection/plugin.json`, `hooks.json`, `mcp_config.json.tmpl`, `rules/AGENTS.md.tmpl`, `scripts/stop-check.py`
- `scripts/patch-picom.py`, `scripts/open-skydive-launch.sh`, `scripts/verify.sh`
- `install.sh` (поддержка `--dry-run`, `--verify`, `--uninstall`, `--picom-config`, `--with-speech`, `--skip-*`)
- `tests/test_installer.py` (unit + e2e тесты)

### Команды проверки и результаты
- `./scripts/verify.sh` → exit 0 (`All checks passed!`):
  - `bash -n` (3 скрипта) — OK
  - `python3 -m py_compile` (3 файла) — OK
  - проверка отсутствия захардкоженных личных путей — OK
  - `python3 -m unittest discover -s tests -v` → **Ran 5 tests in 2.805s — OK** (`test_dry_run_install_verify_uninstall`, `test_legacy_patch_idempotency_and_revert`, `test_minimal_fallback_block`, `test_modern_rules_syntax`, `test_all_seven_cases`).

### Следующие шаги и масштабирование (опционально)
- Опубликовать репозиторий на GitHub через `gh repo create` (после проверки авторизации `gh auth status`).
- Опционально: добавить GitHub Actions CI-workflow для прогона `./scripts/verify.sh` на push/PR.
- Опционально: добавить `PKGBUILD` для локальной установки через `makepkg -si`.

## 2026-12-26T06:03:15Z — Публикация репозитория на GitHub

### Коммиты
- `2ae0a05` — `feat: add Arch installer, autonomous-perfection plugin, and picom patcher`
- `10e1a4f` — `test: add unit and end-to-end installer tests`
- `1d52587` — `docs: add README and WORKLOG`

### Публикация
- Создан публичный репозиторий: `https://github.com/B10Sreg/agy-autonomous-arch` (ветка `main`).
- Первый `gh repo create --push` завис из-за глобального правила `url.git@github.com:.insteadof=https://github.com/` (ожидание интерактивного SSH); зависшая задача отменена, отправка выполнена неинтерактивно по HTTPS через `gh auth git-credential` (`GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0`).

## 2026-12-26T10:35:30Z — Интеграция Open Skydive с меню приложений (FreeDesktop `.desktop` + иконки)

### Цель
Исправить невозможность запуска Open Skydive из меню приложений: установщик ранее создавал только CLI-лаунчер `~/.local/bin/open-skydive-desktop`, без `.desktop`-файла и иконок `hicolor`.

### Выполненные действия и изменённые файлы
- `scripts/open-skydive.desktop.tmpl` — добавлен шаблон ярлыка FreeDesktop (`Name=Open Skydive`, `Icon=open-skydive`, `StartupWMClass=open-skydive`, `Categories=Utility;Development;`).
- `scripts/open-skydive-launch.sh` — расширен `PATH` для GUI-сессий (`/usr/local/bin:/usr/bin`) и добавлен прямой запуск `$SKYDIVE_DIR/node_modules/.bin/electron .` с fallback на `npm start`.
- `install.sh` — установка `~/.local/share/applications/open-skydive.desktop` (с корректным экранированием пробелов/кавычек в `Exec=`) и иконок `~/.local/share/icons/hicolor/{scalable,512x512}/apps/open-skydive.{svg,png}`, обновление кэшей `update-desktop-database` и `gtk-update-icon-cache`, проверки в `--verify` (включая `desktop-file-validate`), поддержка `--dry-run` и `--uninstall`.
- `tests/test_installer.py` — расширен e2e-тест проверкой создания/валидации/удаления `.desktop`-файла и обеих иконок.
- `README.md` — обновлены разделы установки, запуска и удаления.

### Команды проверки и результаты
- `./scripts/verify.sh` → exit 0 (`All checks passed!`):
  - `bash -n`, `python3 -m py_compile`, проверка отсутствия личных путей — OK
  - `python3 -m unittest discover -s tests -v` → **Ran 5 tests in 2.545s — OK**

### Коммит
- `e556ddf` — `feat: install Open Skydive desktop entry and app icons`

### Следующие шаги
- Локально применить `./install.sh --skip-pacman --skip-desktop` и проверить `./install.sh --verify`.
- Опционально: отправить новые коммиты в `origin/main` (по явному запросу пользователя).
