#!/bin/bash
# Выполняется Postgres один раз — при первом создании тома pgdata.
# Создаёт отдельного пользователя и базу для собственных данных n8n.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v n8n_user="$N8N_DB_USER" -v n8n_pw="$N8N_DB_PASSWORD" -v n8n_db="$N8N_DB_NAME" <<'EOSQL'
CREATE USER :"n8n_user" WITH PASSWORD :'n8n_pw';
CREATE DATABASE :"n8n_db" OWNER :"n8n_user";
EOSQL
