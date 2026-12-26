# agy-autonomous-arch

Автоматический установщик для **Arch Linux**, собирающий в одну команду полную связку для автономной работы **Google Antigravity** с визуальным управлением рабочим столом через **Open Skydive (MCP)**.

## Что ставит установщик

1. **Системные пакеты Arch Linux** (`pacman`):
   - `git`, `python`, `nodejs`, `npm`
   - `libx11`, `libxtst`, `xdotool`, `xorg-xprop` (ввод и инспекция окон в X11)
   - `scrot` (standalone-скриншоты)
   - `tesseract`, `tesseract-data-eng`, `tesseract-data-rus` (локальный OCR для английского и русского)
   - `espeak-ng` (локальная озвучка TTS)
2. **`Valen-Team/open-skydive`** (по умолчанию в `~/open-skydive`):
   - клонирование репозитория, `npm ci` и `npx install-electron`
   - опциональный голосовой пакет (`--with-speech`)
   - лаунчер `~/.local/bin/open-skydive-desktop`, ярлык меню приложений `~/.local/share/applications/open-skydive.desktop` и иконки в `~/.local/share/icons/hicolor/{scalable,512x512}/apps/open-skydive.{svg,png}`
3. **Глобальный плагин Antigravity `autonomous-perfection` (`1.1.1`)** в `~/.gemini/config/plugins/autonomous-perfection/`:
   - `rules/AGENTS.md` — правила качества, самопроверки, атомарных git-коммитов, ведения `WORKLOG.md`, проверки планов/опциональных задач и безопасной работы с `open-skydive`
   - `hooks.json` + `scripts/stop-check.py` — 5-ступенчатый `Stop`-хук:
     1. **Gate 1**: незакоммиченные изменения Git
     2. **Gate 2**: автопроверка проекта (`scripts/verify.sh`, `pytest`, `npm test`, `cargo test`, `go test`)
     3. **Gate 3**: наличие и обновление `WORKLOG.md`
     4. **Gate 4**: неотмеченные пункты `- [ ]` в `TODO.md`, `ROADMAP.md`, `PLAN.md` и др.
     5. **Gate 5**: финальный самоаудит (один раз за рабочий ход)
   - `mcp_config.json` — подключение `open-skydive` MCP (`desktop/mcp.mjs`) с `SKYDIVE_OCR_LANG=eng+rus`
4. **Идемпотентный патч `picom`** (`scripts/patch-picom.py`):
   - автоматически находит `~/.config/picom/picom.conf` и/или `~/.config/picom.conf` (плюс дополнительные пути/шаблоны через `--picom-config`)
   - поддерживает классический синтаксис (`shadow-exclude`, `blur-background-exclude`, `rounded-corners-exclude`, `focus-exclude`, `unredir-if-possible-exclude`, `opacity-rule`), современный синтаксис `rules = ( ... );` (picom v12+) и fallback-блок
   - делает резервную копию `<file>.bak` перед первой правкой и убирает полноэкранный блюр от прозрачного оверлея `class_g = 'open-skydive'`

## Быстрая установка

```sh
git clone https://github.com/B10Sreg/agy-autonomous-arch.git
cd agy-autonomous-arch
./install.sh
```

Пример с дополнительным шаблоном `picom` (например, из dotfiles/rice) и голосовым пакетом:

```sh
./install.sh --picom-config ~/LoadOfReger/vxwm/rice/templates/picom.conf.tmpl --with-speech
```

## Флаги `install.sh`

| Флаг | Назначение |
| --- | --- |
| `--skydive-dir <path>` | Куда клонировать `open-skydive` (по умолчанию `~/open-skydive`) |
| `--ocr-lang <lang>` | Значение `SKYDIVE_OCR_LANG` (по умолчанию `eng+rus`) |
| `--picom-config <path>` | Дополнительный конфиг или шаблон `picom` (можно указывать несколько раз) |
| `--skip-pacman` | Пропустить установку пакетов через `pacman` |
| `--skip-skydive` | Не клонировать/не трогать репозиторий `open-skydive` |
| `--skip-desktop` | Не запускать `npm ci` и `npx install-electron` |
| `--skip-picom` | Не патчить конфиги `picom` |
| `--with-speech` | Дополнительно выполнить `npm run voice:install` |
| `--dry-run` | Показать планируемые действия без изменения файлов |
| `--verify` | Проверить текущую установку |
| `--uninstall` | Удалить плагин, лаунчер, ярлык меню приложений, иконки и откатить правила `open-skydive` в `picom` (`open-skydive` репозиторий не удаляется) |

## После установки

1. **Перезапусти `picom`**, если конфиг был изменён:
   - если используется `picom-keeper.sh`:
     ```sh
     pkill -f '[p]icom-keeper.sh'; sleep 0.5; pkill -x picom; sleep 0.3; DISPLAY="${DISPLAY:-:0}" PATH="$HOME/.local/bin:$PATH" setsid -f bash /path/to/picom-keeper.sh ~/.config/picom/picom.conf >/tmp/picom-keeper.log 2>&1 </dev/null
     ```
   - если `picom` запускается напрямую:
     ```sh
     pkill -x picom; sleep 0.3; picom -b --config ~/.config/picom/picom.conf
     ```
2. **Запусти Open Skydive** из меню приложений (**Open Skydive**) или из терминала:
   ```sh
   open-skydive-desktop
   ```
   В окне **Settings → Speech and action options**:
   - включи **`Allow local MCP auto-discovery`**
   - включи **`Find labels with local OCR`**
   - сними **`Guide only`** (если нужны реальные действия, а не только аннотации)
   - нажми **`Enable desktop`**
3. **Запусти Antigravity CLI** в максимально автономном режиме:
   ```sh
   agy --dangerously-skip-permissions
   ```
   Внутри чата используй `/goal` для долгих автономных задач или `/schedule` для фоновой работы по расписанию.

## Проверка и тесты

```sh
./scripts/verify.sh     # синтаксис shell/Python, отсутствие личных путей, unit/e2e тесты
./install.sh --verify   # проверка установленной системы
```

## Удаление

```sh
./install.sh --uninstall
```

Плагин, лаунчер, ярлык меню приложений и иконки будут удалены, а правила `open-skydive` аккуратно убраны из конфигов `picom` без потери остальных пользовательских настроек.

## Лицензия

[MIT](LICENSE)
