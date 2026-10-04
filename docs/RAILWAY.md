# SelCheck на Railway

Состав: один Docker-сервис с интерфейсом и API, отдельный PostgreSQL, приватное S3-совместимое хранилище чеков. Vercel и Caddy для этого размещения не нужны.

1. Создать Railway Project, добавить PostgreSQL.
2. Добавить сервис из GitHub `GorozhankinMax/selcheck`, ветка `main`. Корень проекта — корень репозитория. Dockerfile и railway.json уже включены. Не задавать собственные Build/Start commands.
3. В Variables сервиса приложения добавить значения ниже. Имена пользователей уже заданы в bootstrap, нужны их числовые Telegram ID.

| Переменная | Значение |
| --- | --- |
| DATABASE_URL | Ссылка на DATABASE_URL сервиса PostgreSQL; если он называется Postgres: `${{Postgres.DATABASE_URL}}` |
| BOT_TOKEN | Токен вашего бота из BotFather |
| ADMIN_TELEGRAM_ID | Числовой Telegram ID Макса |
| USER_TELEGRAM_ID | Числовой Telegram ID Нурика |
| SESSION_SECRET | Случайный секрет длиной минимум 32 символа |
| ENABLE_MOCK | `false` |
| S3_ENDPOINT | Endpoint приватного S3-совместимого хранилища |
| S3_ACCESS_KEY | Access key хранилища |
| S3_SECRET_KEY | Secret key хранилища |
| S3_BUCKET | Имя bucket |
| S3_REGION | Регион, указанный провайдером хранилища |

Секреты вводить только в Variables, не в исходники или чат. SESSION_SECRET можно получить локально: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Без S3 основной учет запускается, но прикрепление и чтение чеков не работает. Хранилище необходимо настроить до приемки этой функции.

4. Запустить deployment. Docker собирает React; при запуске выполняются миграции и идемпотентное создание справочников/пользователей. Сервер слушает PORT, заданный Railway. Оставить одну реплику приложения: параллельный запуск миграций несколькими репликами не поддерживается.
5. В Networking создать публичный HTTPS-домен приложения. Проверить `/api/health`: ожидается `status: ok`. Это проверка процесса; доступ к БД подтверждается входом и выполнением операции.
6. В BotFather указать HTTPS-адрес приложения для Mini App/Menu Button. Открыть через Telegram с аккаунта из списка доступа. Обычный браузер без Telegram initData не авторизуется.
7. Пройти `docs/ACCEPTANCE.md`, включая загрузку чека и повторный вход после перезапуска сервиса. До реального учета настроить резервные копии PostgreSQL и проверить восстановление в отдельной тестовой базе.

GitHub Actions проверяет миграции, backend-тесты с настоящим PostgreSQL и frontend-сборку. Зеленая проверка CI не заменяет проверку внутри Telegram и тест настоящего S3. Для экспериментов с Ozon/Яндекс используйте отдельное окружение и БД с ENABLE_MOCK=true.

Документация Railway: https://docs.railway.com/config-as-code/reference и https://docs.railway.com/builds/dockerfiles.
