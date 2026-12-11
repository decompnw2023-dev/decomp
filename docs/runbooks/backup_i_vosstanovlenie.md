# Бэкапы и восстановление «Кросса»

## Что и куда
- Скрипт `infra/backup/nightly.sh`, cron пользователя deploy, каждую ночь в 03:30 МСК.
- В архиве: `atlas_catalog.dump` (каталог, связи, история ответов, журнал agent_runs), `n8n.dump` (база n8n целиком), `n8n_workflows.json` (экспорт workflow), `podbor_state.tgz` (состояние подборов), `infra.env` (пароли и ключи сервера), `git_commit.txt`.
- Архив зашифрован **age**: на сервере только публичный ключ (`BACKUP_AGE_RECIPIENT` в `infra/.env`). Закрытый ключ — только в Bitwarden («Кросс — ключ расшифровки бэкапов»). Потеря закрытого ключа = бэкапы не прочитать.
- Где лежит: `/opt/kross/backups/nightly/` (14 дней) и Яндекс Object Storage, бакет из `BACKUP_S3_BUCKET`, папка `kross/` (версионирование + блокировка объектов: сервисный аккаунт сервера может только загружать, удалить копии не может).
- Журнал: `/opt/kross/backups/nightly.log`; при сбое появляется файл `FAILED_<дата>` и приходит сообщение в Telegram (если заданы BACKUP_TG_TOKEN и BACKUP_TG_CHAT). По воскресеньям — «бэкапы в порядке». Проверка уведомлений: `bash /opt/kross/infra/backup/nightly.sh --test-notify`.
- Копия на ноутбук (раз в неделю, PowerShell): `scp decomp:/opt/kross/backups/nightly/latest.tar.age D:\backups\kross_latest.tar.age`

## Проверка (раз в месяц)
1. `tail -5 /opt/kross/backups/nightly.log` — последняя строка «готово» за сегодня.
2. Скачать архив на ноутбук и расшифровать (ниже, шаг 1) — открывается, внутри 6 файлов.
3. `pg_restore --list atlas_catalog.dump | head` — список объектов есть.

## Восстановление на чистом сервере
1. Расшифровать (на ноутбуке или новом сервере; ключ из Bitwarden сохранить во временный файл `key.txt`, после — удалить):
   `age -d -i key.txt kross_<дата>.tar.age | tar -x -C ./restore`
   В `key.txt` — строка `AGE-SECRET-KEY-1…` отдельной строкой (строки с `#` можно оставить). Если из Bitwarden публичный и закрытый ключ скопировались одной строкой через пробел, age выдаст «apparent recipient found in identities file» — оставьте в файле только `AGE-SECRET-KEY-1…`.
   На Windows: `winget install --id FiloSottile.age --exact`; распаковка — `age -d -i key.txt -o kross.tar kross_<дата>.tar.age`, затем `tar -xf kross.tar -C restore` (PowerShell; в Git Bash tar принимает `D:` за адрес сервера). `pg_restore` на ноутбуке не нужен: проверить дамп можно на сервере — `ssh decomp 'cd /opt/kross/infra && docker compose exec -T postgres pg_restore --list' < atlas_catalog.dump`.
2. Сервер по `docs/runbooks/shag0_server.md`, код: `git clone` в `/opt/kross`, `infra.env` → `/opt/kross/infra/.env` (chmod 600).
3. `cd /opt/kross/infra && docker compose up -d postgres` и дождаться healthy.
4. База каталога (пустая база создаётся при первом запуске): 
   `docker compose exec -T postgres pg_restore -U "$PG_USER" -d atlas_catalog --no-owner --role="$PG_USER" --exit-on-error < atlas_catalog.dump`
5. База n8n: `docker compose exec -T postgres pg_restore -U "$PG_USER" -d "$N8N_DB_NAME" --no-owner --role="$N8N_DB_USER" --clean --if-exists < n8n.dump` (тот же `N8N_ENCRYPTION_KEY` в `.env`, иначе учётки n8n не расшифруются).
6. `docker compose up -d` (n8n, podbor). Состояние подборов: `docker compose exec -T podbor tar xzf - -C /data/state < podbor_state.tgz`.
7. Проверить: n8n.decompnw.ru, workflow опубликован, тестовая карточка «Оборудование» и «Запчасти».
Все шаги с записью в базу — по правилу 2 CLAUDE.md (дамп текущего состояния, «да» владельца).
