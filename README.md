## Backend (Sherry Local Sharing API)

Серверная часть сервиса локальной аренды вещей между пользователями (VK Mini App). Реализует авторизацию через ВКонтакте, управление объявлениями, бронирование с проверкой пересечения дат, загрузку изображений и систему рейтингов и отзывов.

### Стек технологий

* **Язык:** Python 3.11
* **Фреймворк:** FastAPI + Uvicorn
* **База данных и ORM:** PostgreSQL + SQLAlchemy
* **Валидация данных:** Pydantic v2
* **Авторизация и безопасность:** HMAC-SHA256 проверка подписи `launch_params` VK Mini Apps + JWT (`PyJWT`)
* **Обработка изображений:** Pillow (`PIL`)

### Структура проекта

```text
.
├── amvera.yml         # Конфигурация сборки и запуска проекта на хостинге Amvera
├── database.py        # Подключение к PostgreSQL и генератор сессий get_db
├── main.py            # Точка входа FastAPI, эндпоинты API, проверка подписи VK, загрузка файлов
├── models.py          # SQLAlchemy-модели таблиц БД (users, items, bookings, reviews и др.)
├── schemas.py         # Pydantic-схемы запросов и ответов API
├── requirements.txt   # Зависимости Python
└── README.md          # Документация проекта
