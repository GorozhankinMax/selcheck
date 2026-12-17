# Карта кода SelCheck

Найдите сценарий в таблице и начните с его входа. Справа указаны данные и тесты, которые полезно проверить при изменении. [Архитектура и инварианты](ARCHITECTURE.md) объясняют общие правила.

## Карта модулей

| Область | Вход и зависимости | Данные и правило | Проверки |
|---|---|---|---|
| Планирование закупок | PlanningCard → GET /api/state → economics.procurement → [planning.py](../api/services/planning.py) | OrderItem, Movement, ShipmentItem, DemandForecast. Только worker пишет дневные прогнозы. Уведомления включает администратор | [Прогноз](../tests/test_planning.py) |
| HTTP и доступ | [main.py](../api/main.py) → COMMANDS → сервисы. [auth.py](../api/auth.py) проверяет вход и сессию. [session.py](../api/db/session.py) управляет транзакциями | User, Command, Audit (таблицы commands и audit_log). Повтор возвращает прежний результат, конфликт ключа отклоняется | [HTTP](../tests/test_api.py), [конкуренция](../tests/test_postgres.py) |
| Клиент и периоды | [main.tsx](../web/src/main.tsx) → [views.tsx](../web/src/views.tsx), [forms.tsx](../web/src/forms.tsx) → [api.ts](../web/src/api.ts) → HTTP | Снимок и вычисленные отчёты сервера. Фильтры периода используют согласованные поля дат | [клиент](../web/tests/regressions.test.cjs), [периоды](../tests/test_periods.py) |
| Товары и файлы | [catalog.py](../api/services/catalog.py), [product-photo.tsx](../web/src/product-photo.tsx), [main.py](../api/main.py) → S3 | Product, привязки SKU, ключи фото. Метаданные и объекты хранятся отдельно | [фото](../tests/test_product_photos.py), [Яндекс](../tests/test_yandex_shop_discovery.py) |
| Заказы | [orders.py](../api/services/orders.py) create, ship_one, buy, cancel, return_order → inventory, finance, history | Order, OrderItem, Allocation, Return. Резерв, отправка и выкуп меняют разные места и состояния | [учёт](../tests/test_accounting.py), [регрессии](../tests/test_accounting_regressions.py) |
| Остатки и FIFO | [inventory.py](../api/services/inventory.py) display_stock, fifo, инвентаризация ← orders, shipments, marketplace accounting. [old_stock.py](../api/services/old_stock.py) обслуживает старый пул | Movement, Batch, Allocation (таблицы inventory_movements, inventory_batches, fifo_allocations). Физический склад и резерв раздельны, старый FBS-пул общий | [учёт](../tests/test_accounting.py), [старый остаток](../tests/test_shared_old_stock.py), [склад Озона](../tests/test_ozon_stock.py) |
| Поставки и себестоимость | [shipments.py](../api/services/shipments.py) create, update, receive, costs → [purchase.py](../api/services/purchase.py), [delivery.py](../api/services/delivery.py), inventory → economics | Shipment, ShipmentItem, Batch, Cash. Проверка edit_token, сумма долей равна бюджету, поздние расходы уточняют стоимость закреплённых партий | [закупка](../tests/test_purchase.py), [доставка](../tests/test_delivery.py), [удаление позиции](../tests/test_shipment_remove.py) |
| Экономика, налог и касса | [economics.py](../api/services/economics.py) calculate, report, cash_view → [tax_estimate.py](../api/services/tax_estimate.py), партии, финансовые источники. [finance.py](../api/services/finance.py) создаёт расходы и поступления | Expense, Cash, Payout, PayoutOrder, FinancialTransaction. Прибыль до расчётного налога. Выплата не создаёт вторую выручку | [налог](../tests/test_tax_estimate.py), [касса](../tests/test_cash_view.py), [Авито](../tests/test_avito_receipts.py), [выплаты МП](../tests/test_marketplace_receipts.py) |
| Ozon | [ozon_sync.py](../api/services/ozon_sync.py) gather, sync → [ozon_feed.py](../api/adapters/ozon_feed.py), [ozon_stock.py](../api/adapters/ozon_stock.py), [ozon_accounting.py](../api/services/ozon_accounting.py) → orders, inventory, economics | OzonRecord, OzonLink, Order, Movement. Подключения, позиции отправлений, снимки складов и финансов. Повторное чтение внешнего отправления не списывает новую единицу автоматически | [API-адаптер](../tests/test_ozon.py), [учёт](../tests/test_ozon_accounting.py), [склад](../tests/test_ozon_stock.py) |
| Яндекс Маркет | [yandex_routes.py](../api/yandex_routes.py) и [yandex_sync.py](../api/services/yandex_sync.py) tick, reconcile → [yandex_feed.py](../api/adapters/yandex_feed.py), [yandex_reports.py](../api/adapters/yandex_reports.py), [yandex_accounting.py](../api/services/yandex_accounting.py) | YandexRecord, YandexLink, Order, Movement. Магазины, внешние заказы, возвраты, платёжные строки и назначения. Происхождение фиксируется, ключ финансовой строки учитывает структуру отчёта | [адаптер](../tests/test_yandex.py), [учёт](../tests/test_yandex_accounting.py), [ключ строки](../tests/test_yandex_report_identity.py) |
| Возвраты площадок | [return-inbox.tsx](../web/src/return-inbox.tsx) → [return_inbox.py](../api/services/return_inbox.py) pending, receive → учёт площадки и inventory | OzonRecord, YandexRecord, Movement и Return. Внешний возврат и внутреннее движение. Готовность к выдаче, физическая приёмка и склад МП различаются | [очередь](../tests/test_return_inbox.py), [статусы](../tests/test_marketplace_status.py) |
| Этикетки | [labels.tsx](../web/src/labels.tsx) → HTTP → [labels.py](../api/services/labels.py) prepare, finish, authorize_ticket → Seller/Partner API | LabelDocument и Order. Билет ограничен сроком, проверяется актуальность заказа | [этикетки](../tests/test_labels.py), [приёмка](ACCEPTANCE.md) |
| Диагностика | [inspection.py](../api/services/inspection.py) → read-only snapshot → economics и inventory | Отдельный доступ и очищенная проекция. [Контракт инспекции](INSPECTION.md) | [инспекция](../tests/test_inspection.py) |
| Схема и сборка | [models.py](../api/db/models.py) ↔ [миграции](../migrations/versions/). [CI](../.github/workflows/verify.yml) → [Dockerfile](../Dockerfile) → [Railway](../railway.json) | Миграции и ORM согласуются. PostgreSQL проверяет реальное конкурентное выполнение | [PostgreSQL](../tests/test_postgres.py), [чек-лист](ACCEPTANCE.md) |

## Критические цепочки

| Сценарий | Что проследить |
|---|---|
| Создание заказа и резерв | Форма → order.create → orders.create → проверка доступности и InventoryMovement. Сверить количества в карточке товара и списке отправки |
| Отправка | order.ship → orders.ship_one → FIFOAllocation и перенос из своего склада в доставку с освобождением резерва. Проверить массовую команду целиком и повтор отправки |
| Выкуп | order.buy → orders.buy → закреплённые партии, событие статуса, бухгалтерское поступление Авито → economics.report. Для импортированного заказа начать с учётного сервиса площадки |
| Возврат | Ручной order.return либо входящий возврат площадки → происхождение и состояние единицы → склад назначения → выручка, удержания и потери. Проверить повтор события и непригодную единицу |
| Выплата | Выкуп Авито → finance.receive_avito_buyout. Прошлые ручные выплаты читаются через связи. Фактическое зачисление Ozon/Яндекса → finance.marketplace_receipt → cash_view. Сверить кассу и прибыль |
| Синхронизация | Worker → пагинация и нормализация → применения в транзакции → состояние и отчёт. Для неактивных подключений и mock проверьте отдельные входы. Изучите дубли, поздние корректировки и сбой до фиксации прогресса |
| Себестоимость | Поставка → приёмка → InventoryBatch → FIFOAllocation → calculate. Поздняя доставка обновляет стоимость партии, поэтому проверить и проданные, и оставшиеся единицы |

## Источники и обновление

Код, актуальные миграции и тесты отвечают за технические факты. Архитектура объясняет общие правила. Тематический документ владеет формулой или процедурой, карта — навигацией, ROLLOUT — фактической приёмкой и хронологией. Старый блок журнала сохраняет исходный смысл своей даты. Локальные черновики проверяйте относительно текущего кода.

Фиксируйте в учебной теме Notion ссылку на Git с SHA коммита, путь и раздел, например ARCHITECTURE.md → «Экономика, начисления и касса». Для актуализации сравните два SHA по этим путям, обновите затронутые схемы, объяснения и вопросы, укажите новый SHA после сверки. Используйте обезличенные данные. Технические формулы и ограничения обновляйте сначала в Git.

## Результаты аудита контекста

Срез исходников — 577545d. Исправлены устаревшие статусы интеграций, ручное подтверждение выплаты Авито, формула прибыли после налога, отдельные старые FBS-пулы, обработка платёжных строк Яндекса, запрет менять позиции поставки, оплата только в RUB и старые обороты кассы. Чек-лист теперь описывает воспроизводимые проверки, а журнал хранит результаты по датам.

По исходникам нельзя подтвердить результат конкретного рабочего заказа, текущие права и состояние подключений, получение живого PDF Озона или вывод на физический принтер. Для сверки нужны данные и окружение соответствующего сценария. Рабочие операции для аудита контекста не требуются.

## Навигация и Code Graph

Срез аудита — 126 отслеживаемых файлов. Подключённый MCP Codebase Memory ответил на список проектов. SelCheck среди индексированных проектов отсутствовал. Коннекторы GitHub и Notion доступны в интерфейсе инструментов. Для навигации по репозиторию отдельный навык не требуется.

| Подход | Ресурсы и обслуживание | Точность и польза |
|---|---|---|
| Карта, rg и Git | Без отдельной индексируемой базы. Нужно править карту при изменении входа или контракта | Поиск точных команд и SQLAlchemy-сущностей по актуальным файлам. Цепочку собираем из кода, включая связи через строки |
| Локальная индексация | Список символов Python AST / импортов можно строить по запросу базовыми средствами. Повторный запуск после изменений | Быстрее находит объявления и прямые импорты. Динамические роуты, реестр COMMANDS и ORM-связи требуют дополнительной проверки |
| Code Graph / Graph RAG | Первичный индекс, хранилище, обновление после смены ветки или коммита, накладные расходы запросов и проверка актуальности | Полезен для повторяющихся многошаговых трасс между модулями. Возможны пропуски динамических связей. Семантический поиск расширяет выдачу, вывод подтверждается кодом |

Начинайте с карты, rg и Git. При повторяющихся пропусках зависимостей сравните оба способа на возврате, синхронизации и себестоимости. Сравните время поиска, пропущенные связи и актуальность после изменения файла. Для нового индекса или инфраструктуры сначала согласуйте объём и ограничения доступа.

## Примеры будущих задач

- **«Возврат Яндекса исчез, склад не вырос».** Пройти pending → receive → учёт Яндекса → inventory → карточка. Проверить разницу между выдачей продавцу и складом МП, затем тесты очереди, учёта и повторного импорта. Для факта о конкретном заказе нужна разрешённая сверка рабочего состояния.
- **«Исправь сумму закупки».** Сверить quote, edit_token, ограничения приёмки, сторно, cash_view и FIFO-стоимость. Проверить повтор команды и историческую оплату при закрытой поставке.
- **«Этикетка не печатается».** Проверить экран, статус заказа, prepare/finish, билет и получение PDF. Использовать тестовые ответы API. Приёмку печати проводить на устройстве пользователя по согласованному сценарию.
