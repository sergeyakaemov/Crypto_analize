# Крипто-анализатор

Django-приложение, которое периодически забирает цены монет с биржи
(CoinGecko или CoinMarketCap) и сохраняет **снимки рынка** — состояние на
конкретный момент времени. По накопленным снимкам REST API отдаёт цены,
аналитику и динамику, а пользователи ведут свой список отслеживаемых монет.

Стек: Django, Django REST Framework, PostgreSQL, Celery + Redis,
JWT-аутентификация, документация OpenAPI (drf-spectacular).

## Запуск в Docker

Основной способ запуска: весь стек поднимается одной командой.

### Требования

- Docker Desktop (на Windows — с WSL 2 и включённой виртуализацией в BIOS)
- make (на Windows: `winget install ezwinports.make`)

### Запуск

```bash
copy .env.example .env
```

Заполнить `.env` (см. [таблицу переменных](#переменные-окружения)), затем:

```bash
make up
docker compose exec web python manage.py createsuperuser
```

После запуска:

- админка: http://localhost/admin/
- Swagger UI: http://localhost/api/v1/docs/

При старте `web` сам применяет миграции и собирает статику. База в контейнере
своя, отдельная от локального PostgreSQL, поэтому суперпользователя для неё
нужно создать отдельно (вторая команда выше).

### Из чего состоит стек

| Сервис | Что делает |
|---|---|
| `nginx` | обратный прокси, единственный сервис с портом наружу (80) |
| `web` | Django под Gunicorn, 2 воркера |
| `worker` | Celery worker — выполняет фоновые задачи |
| `beat` | Celery beat — раз в час ставит задачу сбора снимка рынка |
| `db` | PostgreSQL 16 |
| `redis` | Redis 7 — брокер задач, результаты задач и кеш Django (лимиты запросов, аналитика, снимки) |

`web`, `worker` и `beat` запускаются из одного образа (`Dockerfile`) от
непривилегированного пользователя `app`. Данные PostgreSQL хранятся в volume
`crypto_pgdata` и сохраняются после `make down`.

### Команды Makefile

| Команда | Что делает | Где выполняется |
|---|---|---|
| `make up` | собрать образ и поднять стек | Docker |
| `make down` | остановить стек, данные базы сохраняются | Docker |
| `make logs` | логи всех сервисов в реальном времени (выход — Ctrl+C) | Docker |
| `make test` | тесты в одноразовом контейнере `web` | Docker |
| `make lint` | `ruff check` и `mypy` | локально, из `.venv` |
| `make format` | `ruff format` и `ruff check --fix` | локально, из `.venv` |

`lint` и `format` выполняются локально, потому что `format` переписывает файлы:
в контейнере он изменил бы копию кода из образа, а не файлы в репозитории.
Для них нужно активированное виртуальное окружение (см. следующий раздел).

## Локальная установка (без Docker)

### Требования

- Python 3.12+
- PostgreSQL
- Redis — брокер задач Celery и кеш Django: лимиты запросов, аналитика, снимки (на Windows подойдёт Memurai)

### Установка для разработки

Команды для PowerShell (Windows):

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Заполнить `.env` (см. таблицу ниже), затем:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Фоновые задачи (каждая команда в отдельном терминале, Redis должен быть запущен):

```bash
celery -A config worker -l info --pool=solo
celery -A config beat -l info
```

`--pool=solo` нужен только на Windows: стандартный пул процессов Celery там не работает.

## Переменные окружения

Хранятся в `.env` (не попадает в git), образец — `.env.example`.

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `DJANGO_SECRET_KEY` | секретный ключ Django | — (обязательна) |
| `DJANGO_DEBUG` | режим отладки: `True` или `False` | `False` |
| `DJANGO_ALLOWED_HOSTS` | разрешённые хосты через запятую | `localhost,127.0.0.1` |
| `POSTGRES_PASSWORD` | пароль пользователя `postgres` | — |
| `POSTGRES_HOST` | хост PostgreSQL | `localhost` |
| `EXCHANGE_PROVIDER` | биржа: `coingecko` или `coinmarketcap` | `coingecko` |
| `COINMARKETCAP_API_KEY` | ключ CoinMarketCap (если выбрана эта биржа) | — |
| `CELERY_BROKER_URL` | адрес брокера задач | `redis://localhost:6379/0` |
| `CELERY_RESULT_BACKEND` | хранилище результатов задач | `redis://localhost:6379/1` |
| `REDIS_CACHE_URL` | кеш Django: лимиты запросов, аналитика, снимки | `redis://localhost:6379/2` |

`DJANGO_DEBUG` по умолчанию выключен: если на сервере забыть задать переменную,
отладочные страницы с кодом и настройками не откроются посторонним.

В Docker `.env` подключается ко всем сервисам, но `POSTGRES_HOST`, `CELERY_BROKER_URL`,
`CELERY_RESULT_BACKEND`, `REDIS_CACHE_URL` и `DJANGO_DEBUG` (для `web` — `False`)
задаёт `docker-compose.yml`: внутри сети Compose сервисы доступны по именам `db` и `redis`.
Значения в `.env` для этих переменных остаются для локального запуска, менять их не нужно.

`POSTGRES_PASSWORD` образ PostgreSQL читает только при первом запуске, когда volume
пустой. Чтобы сменить пароль у уже созданной базы, его меняют SQL-командой
`ALTER USER` внутри базы, а не только в `.env`.

## Запуск в продакшен-режиме

Приложение запускается через WSGI-сервер Gunicorn с `DEBUG=False`.
Gunicorn работает только в Linux и macOS; на Windows — через WSL
(достаточно WSL 1: он видит PostgreSQL и Redis Windows по `localhost`).

В Linux / WSL, из корня проекта, с активированным виртуальным окружением:

```bash
pip install -r requirements.txt
python manage.py collectstatic --noinput
DJANGO_DEBUG=False gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2
```

- `collectstatic` собирает статику всех приложений (админка, Swagger, DRF) в папку `staticfiles/`;
- при `DEBUG=False` Django сам статику не отдаёт — её раздаёт Whitenoise (middleware сразу после `SecurityMiddleware`);
- `DJANGO_DEBUG=False` перед командой действует только на этот запуск и важнее значения из `.env`;
- debug_toolbar подключается только при `DEBUG=True`.

## Тесты

В Docker:

```bash
make test
```

Локально:

```bash
python -m pytest crypto/tests -q
```

## Документация API

Все эндпоинты находятся под префиксом `/api/v1/`.

- Swagger UI: http://localhost/api/v1/docs/ в Docker, http://127.0.0.1:8000/api/v1/docs/ при `runserver`
- OpenAPI-схема: http://localhost/api/v1/schema/ в Docker, http://127.0.0.1:8000/api/v1/schema/ при `runserver`

Для защищённых эндпоинтов получить токен через `POST /api/v1/token/`
(логин и пароль пользователя), в Swagger нажать **Authorize** и вставить значение `access`.
Обновление токена — `POST /api/v1/token/refresh/`.

### Формат ошибок

Все ошибки API (400, 401, 403, 404, 429, 500) возвращаются в одном формате:

```json
{"error": "Сообщение об ошибке.", "code": "error_code"}
```

Для ошибок валидации (400) добавляется ключ `details` с ошибками по каждому полю.
