# Сводка «Кросс» (запчасти + оборудование), v12 — 04.12.2026, конец дня

Предыдущие: v10 (решения), v11 (03.12).

## Где остановились — начать отсюда
1. Ждём поддержку Yutex: A-запись n8n.decompnw.ru → 90.156.168.17 (запрос отправлен 04.12). DNS домена decompnw.ru обслуживает Yutex (dns81/dns82.yutex.ru), не Beget. Субдомен n8n в «Управлении субдоменами» Yutex не удалять.
2. Когда Yutex поменяет: в Claude Code на ноутбуке (`cd D:\decomp`, `git pull`, `claude`) — «DNS готов»: проверить DNS у главных серверов, выпустить сертификат Let's Encrypt, проверить https://n8n.decompnw.ru, создать аккаунт владельца n8n.
3. Владелец: снапшот в панели Beget после сертификата.
4. Владелец: сохранить N8N_ENCRYPTION_KEY в Bitwarden (запись «Логин»). Команду `ssh decomp "sudo grep N8N_ENCRYPTION_KEY /opt/kross/infra/.env"` запускать самой в PowerShell, НЕ через Claude Code (иначе ключ попадёт в переписку); после — `cls`.
5. Не ждать DNS: начинать этап 1 «Подбор» — код `src/` (расчёты M2 в коде, клиент нейросетей с цепочками `config/models.yaml`, тесты на 13 м³/мин, 7 бар) на ноутбуке; клон репозитория в /opt/kross на сервере — в начале этапа 1.

## Сделано 04.12 (шаг 0, Claude Code с ноутбука по SSH)
- Обновление системы, ядро 7.0.0-44, перезагрузка.
- authorized_keys root: оставлен только текущий ключ ноутбука (удалены две копии старого ключа decomp-laptop и ключ консоли Beget).
- Пользователь deploy (sudo без пароля), `Host decomp` и `Host decomp-deploy` в ~/.ssh/config входят под deploy. Вход root и по паролю выключен (файл 00-kross-hardening.conf).
- ufw: 22 для всех (вход только по ключу + fail2ban), 80, 443. fail2ban, unattended-upgrades.
- Docker из официального репозитория; `infra/docker-compose.yml`: postgres:16 (база atlas_catalog + отдельная база n8n) и n8n 3.4.4, порты только 127.0.0.1; секреты в /opt/kross/infra/.env (chmod 600).
- nginx проксирует n8n.decompnw.ru (websocket), certbot установлен; сертификат ждёт DNS.
- Deploy-ключ GitHub kross-server (только чтение) — добавлен владельцем.
- Заметки Claude Code: в n8n 3.x переменная WEBHOOK_URL заменена на N8N_WEBHOOK_URL; проверка портов с ноутбука недостоверна (сеть владельца «открывает» любой порт) — проверять на сервере `ss -tlnp`.
