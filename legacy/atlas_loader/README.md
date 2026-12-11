# legacy/atlas_loader — загрузчик каталога запчастей со старого сервера (как есть)

Откуда: `D:\backups\backup.tar` (бэкап старого сервера, снят около 21.10.2026), `/root` и `/opt/atlas-manuals`. Перенесено 11.12.2026 **без адаптации и без запуска**. Изменено только подключение к базе: вместо чтения `/opt/postgres/.env` и значений в коде — переменные `PG_HOST` (по умолчанию 127.0.0.1), `PG_PORT` (5432), `PG_DB`, `PG_USER`, `PG_PASSWORD` из `.env`; пароль xls IQ Quoter — `XLS_PASSWORD` из `.env`. Пути к файлам (`/opt/atlas-manuals/...`) старые.

Порядок, которым грузили: опись (`manuals_inventory`) → `atlas_extract_parts_v2.py` (PDF) / `atlas_load_excel_kits.py` (Excel) / `load_iq_quoter.py` → `atlas_postprocess_v2.py` (связи с моделями).

## Файлы
| Файл | Что делает | Таблицы | Опасно |
|---|---|---|---|
| `atlas_extract_parts_v2.py` | PDF-каталоги Atlas Copco (parts lists, service kits) → строки деталей (pdftotext/pdfplumber, шаблоны таблиц «Ref Part number Qty Name», «Pos Qty Part number»). Папки — аргументами (`top_folder` из описи), `--only` — фильтр файлов, `--log` — список неразобранных (сканы, без таблиц). | создаёт при отсутствии `atlas_parts_catalog`; читает `manuals_inventory`; пишет `atlas_parts_catalog` | **Нет сухого прогона**: по каждому файлу `DELETE FROM atlas_parts_catalog WHERE source_file=…` и сразу запись с commit. |
| `atlas_load_excel_kits.py` | Excel-книги service kits (2946 xxxx) → строки комплектов с `serial_from`/`serial_to`; из старых редакций — только исчезнувшие номера («superseded»). Список книг и разметка листов — в коде (`DOCS`). | читает `manuals_inventory`; пишет `atlas_parts_catalog` (нужен столбец `serial_to`) | По умолчанию сухой прогон. С `--apply`: `DELETE … WHERE source_file = ANY(…)` по своим файлам, затем запись. |
| `atlas_postprocess_v2.py` | После загрузки: номер из названия, если поле пустое; `is_kit` (слово kit или номер на 29); компоненты комплекта → remarks; нормализация моделей (`normalize`, GA/VSD/W/+); связи деталь ↔ модель. | `UPDATE atlas_parts_catalog` (все строки); создаёт `atlas_parts_models`; временная `model_map` | **`DELETE FROM atlas_parts_models` — пересобирает все связи** (одной транзакцией, не TRUNCATE). Меняет `is_kit` у всего каталога. |
| `load_iq_quoter.py` | IQ Free Quoter 2010 (xls, при необходимости расшифровка msoffcrypto) → «Parts list external» и «Kit Content». | `INSERT manuals_inventory` (1 строка), `INSERT atlas_parts_catalog`, `UPDATE atlas_parts_catalog` (is_kit, состав набора) | Нет проверки на повтор: второй запуск задвоит источник и строки. |
| `atlas_todo.txt` | Отложенные задачи 02–05.10: 19 книг комплектов без связей с моделями; наборы инструментов 2903 с is_kit; файлы на OCR (WUXI, сканы); таблица «серийник → поколение» (листы Overlap); отбор по `serial_to`; motor overhaul kits GA30-90. | — | — |
| `manuals_inventory_from_transcript.txt` | Отдельного скрипта описи не было: код создания и заполнения `manuals_inventory` (обход `/opt/atlas-manuals`, `brand_guess` по папке) — 5 выдержек из журнала сессии Claude Code 25.09–01.10. | `manuals_inventory` | **`TRUNCATE manuals_inventory RESTART IDENTITY`** — сбросит id, на которые ссылается `atlas_parts_catalog.source_file`. Не запускать на заполненной базе. |

Первые версии в Git не положены (есть в `backup.tar`): `atlas_extract_parts.py` (список папок GA зашит в код) и `atlas_postprocess.py` (**`TRUNCATE atlas_parts_models`**). Там же — копии `.bak`, логи и списки неразобранных файлов (`atlas_parts_unparsed*.txt`).

## Чего не хватает (v3, 26.10 — потеряно вместе со старым сервером)
В бэкапе и в журналах сессий (до 05.10) этого нет; известно только из `docs/handoff/handoff_v7.md`:
- `atlas_postprocess_v3.py` и `atlas_normalize_v3.py` — нормализатор серий (GA, GAR, GX, G, ZT, ZR, ZH, L*, осушители, Kaeser, IR, Alup, Ceccato, Remeza), синонимы брендов;
- миграция: столбцы `brand`, `model_key`, `part_number_norm` у всех строк;
- `is_kit` для номеров на 29 — только при словах kit/набор/комплект/set (снято у 3 168 строк; 264 строки Service kits и 58 MOTOR RETROF оставлены);
- удаление ложной модели «GA 60» (−9 146 связей), добавлена GAR 10;
- исправление 48 комплектов ТО 8000 в 2946 1194 (22.10, handoff_v6);
- 33 эталонных запроса для регрессии.
Рабочий workflow (`legacy/n8n/kross-v14-live.sanitized.json`) и код узлов (`legacy/n8n_nodes/`) столбцы `brand`, `model_key`, `part_number_norm` не используют (проверено поиском 11.12) — агент работает и без v3.

## Перед любым запуском (CLAUDE.md, правила 1–2, 11)
Адаптировать под новый сервер (Docker, пути к мануалам), дамп `pg_dump`, сухой прогон с отчётом «сколько строк затронет», «да» владельца; после загрузки — дамп на ноутбук и в бакет, запись в `docs/plan.md`.
