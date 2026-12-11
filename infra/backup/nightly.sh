#!/usr/bin/env bash
# Ночной бэкап «Кросса» (сервер Beget, /opt/kross). Запуск: cron от пользователя deploy в 03:30 МСК.
# Что сохраняет: база atlas_catalog (каталог + журнал agent_runs), база n8n (workflow, учётки — зашифрованы ключом n8n),
# экспорт workflow n8n в JSON, том podbor_state (состояние подборов для правок), infra/.env.
# Всё упаковывается в один архив и шифруется age публичным ключом BACKUP_AGE_RECIPIENT:
# закрытый ключ есть только у владельца (Bitwarden), на сервере его нет — украденную копию не прочитать.
# Копии: 14 дней на сервере + Яндекс Object Storage (бакет с блокировкой объектов от удаления).
# Переменные — в /opt/kross/infra/.env: BACKUP_AGE_RECIPIENT, BACKUP_S3_BUCKET, BACKUP_S3_KEY_ID, BACKUP_S3_SECRET.
# Уведомления в Telegram (необязательно): BACKUP_TG_TOKEN (бот), BACKUP_TG_CHAT (чат владельца) —
# при любой ошибке сразу, а по воскресеньям — короткое «в порядке», чтобы было видно, что уведомления живы.
set -euo pipefail

ROOT=/opt/kross
INFRA=$ROOT/infra
OUT=$ROOT/backups/nightly
KEEP_DAYS=14
STAMP=$(TZ=Europe/Moscow date +%Y-%m-%d_%H%M)
WORK=$(mktemp -d)
LOG=$ROOT/backups/nightly.log
trap 'rm -rf "$WORK"' EXIT

log() { echo "$(TZ=Europe/Moscow date '+%F %T') $*" | tee -a "$LOG"; }
notify() {   # токен не пишется ни в журнал, ни на экран
  [ -n "${BACKUP_TG_TOKEN:-}" ] && [ -n "${BACKUP_TG_CHAT:-}" ] || return 0
  curl -s -m 20 -o /dev/null "https://api.telegram.org/bot${BACKUP_TG_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${BACKUP_TG_CHAT}" --data-urlencode "text=$1" || log "не удалось отправить уведомление в Telegram"
}
fail() {
  trap - ERR
  log "ОШИБКА: $*"; touch "$OUT/FAILED_$STAMP" 2>/dev/null || true
  notify "⚠️ Кросс: ночной бэкап НЕ прошёл ($STAMP): $*. Журнал: /opt/kross/backups/nightly.log"
  exit 1
}
trap 'fail "непредвиденная ошибка в строке $LINENO"' ERR

set -a; . "$INFRA/.env"; set +a
[ "${1:-}" = "--test-notify" ] && { notify "✅ Кросс: проверка уведомлений о бэкапах — работает"; echo "тестовое уведомление отправлено"; exit 0; }
: "${BACKUP_AGE_RECIPIENT:?нет BACKUP_AGE_RECIPIENT в .env}"
mkdir -p "$OUT"; chmod 700 "$ROOT/backups" "$OUT"
cd "$INFRA"
dc() { docker compose "$@"; }

log "старт $STAMP"
dc exec -T postgres pg_dump -U "$PG_USER" -d atlas_catalog -Fc > "$WORK/atlas_catalog.dump" </dev/null || fail "pg_dump atlas_catalog"
dc exec -T postgres pg_dump -U "$PG_USER" -d "$N8N_DB_NAME" -Fc > "$WORK/n8n.dump" </dev/null || fail "pg_dump n8n"
dc exec -T n8n sh -c 'n8n export:workflow --all --output=/tmp/wf.json >/dev/null 2>&1 && cat /tmp/wf.json && rm -f /tmp/wf.json' \
  > "$WORK/n8n_workflows.json" </dev/null || fail "экспорт workflow n8n"
dc exec -T podbor tar czf - -C /data/state . > "$WORK/podbor_state.tgz" </dev/null || fail "том podbor_state"
cp "$INFRA/.env" "$WORK/infra.env"
git -C "$ROOT" rev-parse HEAD > "$WORK/git_commit.txt" 2>/dev/null || true

# проверка: дампы читаются
dc exec -T postgres pg_restore --list < "$WORK/atlas_catalog.dump" >/dev/null || fail "дамп atlas_catalog не читается"
[ -s "$WORK/n8n_workflows.json" ] || fail "пустой экспорт workflow"

ARCH="$OUT/kross_$STAMP.tar.age"
tar -C "$WORK" -cf - . | age -r "$BACKUP_AGE_RECIPIENT" -o "$ARCH" || fail "шифрование"
chmod 600 "$ARCH"
sha256sum "$ARCH" > "$ARCH.sha256"
ln -sfn "$(basename "$ARCH")" "$OUT/latest.tar.age"
log "архив $(basename "$ARCH") $(du -h "$ARCH" | cut -f1)"

if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
  RCLONE_CONFIG=/dev/null RCLONE_CONFIG_YC_TYPE=s3 RCLONE_CONFIG_YC_PROVIDER=Other RCLONE_CONFIG_YC_ENDPOINT=https://storage.yandexcloud.net \
  RCLONE_CONFIG_YC_REGION=ru-central1 RCLONE_CONFIG_YC_ACCESS_KEY_ID="$BACKUP_S3_KEY_ID" \
  RCLONE_CONFIG_YC_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET" RCLONE_CONFIG_YC_NO_CHECK_BUCKET=true \
    rclone copy "$ARCH" "yc:$BACKUP_S3_BUCKET/kross/" --s3-no-head 2>>"$LOG" || fail "отправка в Object Storage"
  log "отправлено в Object Storage: $BACKUP_S3_BUCKET/kross/"
else
  log "ВНИМАНИЕ: BACKUP_S3_BUCKET не задан — копия только на сервере"
fi

find "$OUT" -name 'kross_*.tar.age*' -mtime +$KEEP_DAYS -delete
find "$OUT" -name 'FAILED_*' -mtime +$KEEP_DAYS -delete
log "готово"
if [ "$(TZ=Europe/Moscow date +%u)" = "7" ]; then
  notify "✅ Кросс: бэкапы в порядке. Последний: $(basename "$ARCH"), $(du -h "$ARCH" | cut -f1), копий на сервере: $(ls "$OUT"/kross_*.tar.age | wc -l)"
fi
