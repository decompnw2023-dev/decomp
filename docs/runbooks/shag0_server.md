# Шаг 0. Новый сервер Beget для «Кросса»: защита и основа

Сервер: Beget VPS «Decomp», СПб, IP 90.156.168.17, Ubuntu 26.04.1 LTS (Beget поставил 26.04, не 24.04).
Claude Code НЕ ставится на сервер: из РФ сервисы Anthropic недоступны (установщик возвращает страницу «недоступно в регионе»). Claude Code работает на ноутбуке в `D:\decomp` и выполняет команды на сервере через `ssh decomp "<команда>"`. Плюс: на сервере нет входа в Claude.

## А. Ключ SSH для входа без пароля (делаете вы, PowerShell на ноутбуке)
1. Создать ключ (на вопрос о пароле можно нажать Enter дважды):
   `ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\decomp_beget -C "decomp-laptop"`
2. Положить публичную часть ключа на сервер (спросит пароль root один раз):
   `type $env:USERPROFILE\.ssh\decomp_beget.pub | ssh root@90.156.168.17 "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys"`
3. Добавить короткое имя сервера:
   `notepad $env:USERPROFILE\.ssh\config`
   и вписать (файл может быть пустым или уже содержать другие записи — добавьте в конец):
   ```
   Host decomp
       HostName 90.156.168.17
       User root
       IdentityFile ~/.ssh/decomp_beget
   ```
4. Проверка: `ssh decomp "hostname && uptime"` — без вопроса о пароле печатает имя сервера.

## Б. Задание для Claude Code (запускать на ноутбуке: `cd D:\decomp`, затем `claude`)
```
Прочитай CLAUDE.md и docs/runbooks/shag0_server.md. Настраиваем новый сервер Ubuntu 26.04 LTS (IP 90.156.168.17). Ты работаешь на моём ноутбуке (Windows) и выполняешь команды на сервере только так: ssh decomp "<команда>". Я не программист: объясняй коротко, показывай каждую команду до запуска, после каждого пункта проверяй результат. Пароли и ключи на экран не выводи. Из старого бэкапа ничего не восстанавливай.

1. Обнови систему (apt update && apt upgrade -y, неинтерактивно). Не запускай do-release-upgrade. Затем в /root/.ssh/authorized_keys оставь только тот ключ, который совпадает с моим текущим ~/.ssh/decomp_beget.pub на ноутбуке (там есть второй, старый ключ с тем же комментарием decomp-laptop — его удали). Сначала покажи, сколько ключей было и сколько останется, и проверь вход ssh decomp после правки.
2. Создай пользователя deploy с sudo без пароля для этого пользователя, скопируй ему мой ключ из /root/.ssh/authorized_keys. Добавь в мой ~/.ssh/config запись Host decomp-deploy (тот же IP и ключ, User deploy) и проверь вход: ssh decomp-deploy "whoami". Только после успешной проверки и моего «да» отключи вход root по SSH и вход по паролю (PermitRootLogin no, PasswordAuthentication no), перезапусти ssh и снова проверь ssh decomp-deploy. Затем переключи запись Host decomp на User deploy.
3. Файрвол ufw: разрешить 22 только с моего IP (спроси его), 80 и 443 для всех; всё остальное закрыть. Включай ufw только после проверки, что правило для 22 есть, и сразу проверь, что ssh decomp-deploy работает.
4. Поставь fail2ban и unattended-upgrades.
5. Поставь Docker и docker compose plugin из официального репозитория Docker (для Ubuntu 26.04; если репозиторий Docker ещё не поддерживает эту версию — скажи мне и предложи вариант, не ставь пакеты из случайных источников); добавь deploy в группу docker.
6. Создай /opt/kross/infra/docker-compose.yml: postgres:16 (том pgdata, shm_size 256mb, порт 127.0.0.1:5432:5432) и n8n (последняя стабильная, том n8n_data, порт 127.0.0.1:5678:5678, N8N_HOST=n8n.decompnw.ru, WEBHOOK_URL=https://n8n.decompnw.ru/, N8N_PROTOCOL=https). Пароли и N8N_ENCRYPTION_KEY сгенерируй случайно на сервере и запиши в /opt/kross/infra/.env (chmod 600), на экран не выводи. Запусти контейнеры.
7. Поставь nginx и certbot. Сайт n8n.decompnw.ru проксирует на 127.0.0.1:5678 (с websocket). Сертификат Let's Encrypt — только после моего подтверждения, что DNS n8n.decompnw.ru указывает на 90.156.168.17.
8. Создай на сервере deploy-ключ GitHub (/home/deploy/.ssh/github_decomp, ed25519), покажи ТОЛЬКО публичную часть: я добавлю её в репозиторий decompnw2023-dev/decomp как Deploy key только на чтение. Проверь: ssh decomp-deploy "git ls-remote git@github.com:decompnw2023-dev/decomp.git".
9. Итог: таблица «что сделано / как проверено»; вывод ss -tlnp (снаружи слушают только 22, 80, 443); docker ps; ufw status. Обнови README.md (статус этапа 0) и docs/plan.md, закоммить и запушь.

Пока НЕ делай: восстановление базы, импорт workflow, ключи нейросетей и Bitrix24, запуск агентов.
```

## В. Что сделать вам по ходу
- Узнать свой внешний IP на 2ip.ru, когда Claude Code спросит. Если IP у вас меняется (мобильный интернет, перезагрузка роутера), скажите об этом Claude Code: тогда порт 22 открываем шире, но с fail2ban.
- DNS: домен decompnw.ru обслуживают DNS-серверы **Yutex** (dns81/dns82.yutex.ru), а не Beget — правка в панели Beget не действует. Запись `n8n` (A) → 90.156.168.17 менять в панели Yutex. Работает через 5–30 минут. Проверка: `ssh decomp "dig +short n8n.decompnw.ru @dns81.yutex.ru"`.
- GitHub: репозиторий decomp → Settings → Deploy keys → Add deploy key → вставить показанный ключ, «Allow write access» НЕ ставить.
- После итоговой таблицы: в панели Beget → Снапшоты → Создать (чистая точка отката).

## Готово, если
- Снаружи открыты только 22, 80, 443; вход root и вход по паролю выключены.
- `docker ps` — postgres и n8n в статусе Up.
- https://n8n.decompnw.ru открывается и предлагает создать аккаунт владельца.
- `git ls-remote` с сервера проходит.
