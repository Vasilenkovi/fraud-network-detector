# Fraud Graph — Anti-Fraud

Учебный проект для выявления подозрительных групп клиентов и счетов по графу связей.

## Возможности текущей версии

- Генерация тестовых событий и трёх сценариев: `shared_device`, `fast_chain`, `cycle_transfer`.
- Публикация событий в Kafka.
- Валидация входящих событий и пакетная запись в PostgreSQL.
- Синхронизация клиентов, счетов, устройств и переводов в Neo4j.
- Rule-based обнаружение подозрительных групп командой `analyze_fraud`.
- REST API для просмотра инцидентов, фиксации решений аналитика и запуска Replay.
- Celery + Redis для асинхронных задач Replay.

> Это инструкция для локальной разработки. Конфигурация DGX Spark / Linux ARM64 пока не проходила отдельное аппаратное тестирование.

## 1. Требования

- Git
- Docker Desktop (Windows/macOS) или Docker Engine + Docker Compose plugin (Linux)
- Python 3.12
- Доступные локальные порты: `5432`, `6379`, `7474`, `7687`, `9092`, `8000`

В этой инструкции Python-процессы запускаются на хосте. PostgreSQL, Kafka, Neo4j и Redis запускаются через Docker Compose.

## 2. Получение проекта

```bash
git clone https://github.com/Vasilenkovi/fraud-network-detector.git
cd fraud-network-detector
```

Если репозиторий уже клонирован, перейдите в каталог проекта.

## 3. Настройка окружения

Скопируйте пример переменных окружения.

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
```

**Linux / macOS:**
```bash
cp .env.example .env
```

Для локального запуска значения из `.env.example` подходят как стартовые. При необходимости измените `DJANGO_SECRET_KEY` и пароли. Не коммитьте `.env`.

Основные параметры:
- PostgreSQL: `POSTGRES_*`
- Kafka: `KAFKA_*`
- Neo4j: `NEO4J_*`
- Redis / Celery: `REDIS_URL`, `CELERY_RESULT_BACKEND`

При запуске Python на хосте адреса сервисов должны указывать на `localhost`. Не заменяйте их на имена Compose-сервисов (`postgres`, `kafka` и т. п.), если приложение по-прежнему запускается вне Docker.

## 4. Запуск инфраструктуры

```bash
docker compose up -d
docker compose ps
```

Дождитесь, пока PostgreSQL и Redis перейдут в состояние `healthy`. Kafka и Neo4j должны иметь статус `Up`.

Веб-интерфейсы:
- Neo4j Browser: http://localhost:7474
- Веб-интерфейс Fraud Graph: http://127.0.0.1:8000/
- Администрирование Django: http://127.0.0.1:8000/admin/

Neo4j для локальной конфигурации:
- пользователь: `neo4j`
- пароль: `fraudgraph123` (если не меняли `.env`)

## 5. Установка Python-зависимостей

Создайте виртуальное окружение.

**Windows PowerShell:**
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Если PowerShell запрещает запуск скрипта активации, выполните для текущего окна:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS:**
```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 6. Подготовка Django

Из корня проекта и при активированном `.venv`:

```bash
python manage.py check
python manage.py migrate
python manage.py createsuperuser
```

Суперпользователь нужен для первого входа в Django Admin. API доступен пользователям с активной Django-сессией.

## 7. Запуск приложения

Каждый постоянно работающий процесс запускайте в отдельном терминале. В каждом терминале перейдите в каталог проекта и активируйте `.venv`.

### Терминал 1 — Django

```bash
python manage.py runserver
```

Откройте [веб-интерфейс](http://127.0.0.1:8000/) и войдите под учётной записью, созданной через `createsuperuser`. Главная, расследования, аналитика и реестр переводов читают данные проекта. В карточке расследования браузер запрашивает `GET /api/graph/?alert_id=...`. Если Neo4j недоступен, карточку и решение аналитика всё равно можно открыть. Для выдачи статики через WSGI или ASGI соберите её командой `python manage.py collectstatic` и настройте веб-сервер на выдачу каталога `staticfiles/`.

### Терминал 2 — Celery Worker

Celery нужен для асинхронного Replay.

**Windows:**
```powershell
celery -A config worker -l info --pool=solo
```

`--pool=solo` отключает prefork-мультипроцессность, которая может завершаться ошибкой `WinError 5` в Windows. Это режим локальной разработки, а не изменение кода задачи.

**Linux / macOS:**
```bash
celery -A config worker -l info
```

На Linux Celery использует стандартный пул `prefork`.

### Терминал 3 — Kafka Consumer

```bash
python manage.py consume_events
```

Consumer продолжает слушать топик `events`. Для штатной остановки нажмите `Ctrl+C`: текущая пачка должна быть обработана перед завершением.

### Терминал 4 — Генератор тестовых событий

```bash
python main.py
```

По умолчанию генератор работает 60 секунд, использует 20 клиентов и долю мошеннических сценариев 15%.

Параметры генератора:
```bash
python main.py --duration 60 --clients 20 --fraud-rate 0.15
```

Для непрерывной генерации:
```bash
python main.py --duration 0
```

Для повторяемой последовательности псевдослучайных данных:
```bash
python main.py --seed 42 --duration 60
```

После завершения генерации создаётся или обновляется `fraud_manifest.json` с описанием внедрённых сценариев.

Для этого сценария запуска используйте корневой `main.py`. Отдельный скрипт `generator/generator.py` по умолчанию пишет в топик `fraud-events`, а потребитель проекта читает `events`. При использовании отдельного генератора задайте ему переменную окружения `KAFKA_TOPIC=events`. Если поменяли адрес Kafka или топик в `.env`, передайте те же значения в окружение генератора.

### Терминал 5 — Анализ

После того как генератор завершился, а Consumer обработал накопившиеся сообщения (остановите Consumer через `Ctrl+C`), выполните:

```bash
python manage.py shell -c "from events.models import EventLog; print('Events:', EventLog.objects.count())"
python manage.py analyze_fraud
```

Команда `analyze_fraud` анализирует журнал событий PostgreSQL и сохраняет найденные группы в PostgreSQL.

Повторный запуск анализа не должен создавать новые копии уже известных групп при совпадающем fingerprint: существующие записи могут обновляться.

## 8. REST API

Все API-маршруты находятся под `/api/` и требуют аутентифицированную Django-сессию.

| Метод | Endpoint | Назначение |
|---|---|---|
| `GET` | `/api/alerts/` | Список инцидентов |
| `GET` | `/api/alerts/{alert_id}/` | Детали инцидента, признаки и участники |
| `POST` | `/api/alerts/{alert_id}/decision/` | Решение аналитика: `confirmed` или `rejected` |
| `GET` | `/api/graph/` | Граф расследования или окружение клиента |
| `POST` | `/api/replay/` | Создать задачу Replay |
| `GET` | `/api/replay/{task_id}/` | Получить состояние задачи Replay |

Войдите через [форму входа](http://127.0.0.1:8000/accounts/login/). Для POST-запросов с Django-сессией нужен CSRF-токен.

Контракт этих маршрутов описан в [OpenAPI v1.1](schemes/api_contract_v1.1.yaml). [Спецификация в events/docs](events/docs/api_contract.yaml) охватывает более широкий набор проектируемых маршрутов. Таблица выше перечисляет маршруты, подключённые в Django.

Replay запускает обнаружение за указанный период через Celery и сохраняет найденные группы в общей очереди расследований. Результат и состояние запуска доступны по ID задачи.

Список инцидентов возвращается массивом. Фильтры `status` и `min_risk` можно комбинировать. При `min_risk` от 0 до 1 группы без рассчитанного риска исключаются из результата. Дополнительно поддерживаются `scheme`, `offset` и явный `limit` от 1 до 200.

### Граф

`GET /api/graph/` принимает ровно один идентификатор. `alert_id` выбирает участников и переводы конкретного расследования, а `client_id` строит окружение клиента на глубину 1–3 (по умолчанию 2). Незнакомый клиент возвращает пустые `nodes` и `edges`. Если расследование не найдено, API возвращает 404.

Период `start_time`–`end_time` включает обе границы. Для перевода используется время события, для связи с устройством — последнее использование из Neo4j. У связей владения счётом нет времени, поэтому фильтр периода их сохраняет. В текущей схеме Neo4j есть клиенты, счета и устройства. Поля риска узла и подозрительности связи получают `null`, когда этих значений нет в базе. IP-адреса потребуют отдельной записи в графовое хранилище.

Ответ ограничен 120 вершинами и 240 связями. В режиме расследования читается до 40 ID каждого типа объекта и до 1000 ID событий из ссылки группы. Признак `meta.truncated` показывает, когда серверный лимит сократил фрагмент. `max_branches` ограничивает число веток от опорной вершины. Ветки определяются прямыми соседями, а остальные вершины распределяются по ближайшей ветке. `node_type` и `edge_type` задают видимость в полученном фрагменте.

## 9. Проверка и тесты

```bash
python manage.py test api dashboard --settings=config.test_settings
```

Команда запускает тесты реализованного API и страниц на SQLite в памяти. Docker и внешние службы для неё не нужны. В репозитории также есть отдельные наборы тестов на pytest, включая сценарии для маршрутов из расширенной спецификации.

Быстрые проверки:
```bash
python manage.py check
python manage.py showmigrations
python manage.py shell -c "from events.models import EventLog; print(EventLog.objects.count())"
```

## 10. Остановка

Остановить Django, Celery, Consumer и генератор можно через `Ctrl+C` в соответствующих терминалах.

Остановить контейнеры, сохранив данные:
```bash
docker compose down
```

Удалить контейнеры **вместе со всеми данными PostgreSQL, Neo4j и Redis**:
```bash
docker compose down -v
```

> `down -v` — разрушительная команда. Не используйте её, если нужно сохранить данные проекта.

## 11. Совместимость с Linux ARM64 / NVIDIA DGX Spark

В проекте не зафиксирована архитектура `amd64` и не задано принудительное поле `platform` для Docker-образов. Docker выбирает подходящий вариант образа для архитектуры хоста, если издатель образа публикует multi-architecture manifest.

При переносе на DGX Spark необходимо отдельно проверить:
1. Архитектуру и версию ОС (`uname -m`, ожидается `aarch64` / `arm64`).
2. Наличие ARM64-вариантов используемых Docker-образов PostgreSQL, Kafka, Neo4j и Redis.
3. Установку Python-пакетов из `requirements.txt` на ARM64, в первую очередь `confluent-kafka` и `psycopg[binary]`.
4. Запуск Django, Consumer и Celery Worker.
5. Корректность доступа к GPU для будущих ML-компонентов — текущий rule-based модуль GPU не использует.

На DGX Spark (Linux ARM64) для Celery следует начать со стандартного запуска:
```bash
celery -A config worker -l info
```

Если какой-либо Python-пакет не предоставляет совместимый ARM64 wheel, потребуется установленный системный компилятор и development-зависимости либо отдельный ARM64-совместимый способ установки. Этот сценарий ещё не проверен на целевом устройстве.

## 12. Структура проекта

```text
fraud-network-detector/
├── api/                  # REST API, модели инцидентов, Replay task
├── dashboard/            # шаблоны, статика и страницы
├── config/               # настройки Django и Celery
├── events/               # события, Consumer, PostgreSQL sink, Neo4j, detection
├── schemes/              # схемы и документация
├── templates/             # Django templates
├── docker-compose.yml     # инфраструктура
├── generator/            # отдельный генератор и его тесты
├── main.py               # генератор для запуска с потребителем проекта
├── manage.py
├── requirements.txt
├── .env.example
└── fraud_manifest.json    # эталон внедрённых сценариев (генерируется main.py)
```

## Примечание по безопасности

Значения `.env.example` предназначены только для локальной разработки. Перед развёртыванием в общей или производственной среде задайте уникальные пароли, надёжный `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0` и корректный список `DJANGO_ALLOWED_HOSTS`.
