# finance-dashboard

Особистий фінансовий дашборд на основі експортів Spendee (Dash, запускається локально).

Стан: етап 2 стратегії - шар даних. Сторінки дашборда будуть наступним етапом.

## Що робить шар даних

- Читає всі експорти Spendee (`*.csv`, один файл на гаманець) з локальної папки.
- Очищає дані: обрізає зайві пробіли в назвах гаманців, категорій і міток (`"Coffee ,Taxi"` -> `Coffee`, `Taxi`)
  і переводить час UTC у київську дату.
- Конвертує кожну суму в UAH і USD за курсом НБУ на дату транзакції.
  Якщо на дату немає курсу, бере найближчу дату (при рівній відстані - попередню) і попереджає, перелічуючи дати.
  Валюту, якої немає у файлі курсів, не конвертує і показує як помилку.
- Знаходить пари переказів між власними гаманцями (вони ніколи не рахуються як доходи чи витрати)
  і рахує втрати на обміні валют порівняно з курсом НБУ.
- Позначає разові витрати з локального довідника `one_offs.yaml`.
- Друкує звіт про якість даних.

Особисті дані **не** зберігаються в репозиторії: експорти, курси і довідники лежать у `data/` (разом з `cache/` і `config.yaml` ігнорується git).

## Налаштування на Windows (PowerShell)

```powershell
cd <шлях-до>\finance-dashboard
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item config.example.yaml config.yaml
```

Відкрий `config.yaml` і вкажи шляхи до даних. Якщо репозиторій лежить поруч із папкою `data`
(`Finance Dash\finance-dashboard` і `Finance Dash\data`), то так:

```yaml
spendee_dir: ../data/spendee
rates_file: ../data/nbu_rates_usd_eur.csv
reference_dir: ../data/reference
cache_dir: cache
timezone: Europe/Kyiv
```

## Зібрати дані і подивитись звіт про якість

```powershell
$env:PYTHONPATH = "src"
python -m findash summary
```

Чисті таблиці зберігаються в `cache/` (Parquet), повний звіт - у `cache/quality_report.txt`.

## Запустити дашборд

```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "src"
python -m findash.dashboard
```

Відкрий http://127.0.0.1:8050 у браузері. Зупинити - `Ctrl+C`.

## Тести

```powershell
python -m pytest
```

`tests/test_real_data.py` запускається лише тоді, коли `config.yaml` вказує на справжні експорти.

## Довідники (локальні, редагуються вручну)

Лежать у папці `reference_dir` з `config.yaml` (за замовчуванням `data/reference`). Шаблони з вигаданими прикладами - у `config/examples`.

| Файл | Що в ньому |
| --- | --- |
| `wallets.csv` | валюта і роль гаманця (card, cash, savings, business, loan) |
| `labels.csv` | словник міток: тип (subcategory, subscription, person, merchant, trip, event, income_source, cashback), зрозуміла назва, дати поїздок. Мітки з однаковою назвою рахуються як одна поїздка чи подія |
| `one_offs.yaml` | разові витрати, які показуються біля перемикача "без разових витрат" |

## Виписки Mono (необов'язково)

Якщо покласти CSV-виписки картки Mono в папку `mono_statements_dir` (за замовчуванням `data/mono-statements`),
кожна транзакція гаманця `mono_wallet` отримує продавця, MCC і банківський час. Транзакція Spendee
зіставляється з рядком виписки з тією самою сумою в UAH і найближчим часом: банківський час може бути
від 72 годин раніше до 24 годин пізніше за час у Spendee. Кожен рядок виписки використовується один раз.
Скільки транзакцій знайдено, видно у звіті про якість.

## Сторінки дашборда

Каркас (`src/findash/dashboard/app.py`) малює бічне меню, панель глобальних фільтрів і підставляє сторінку за адресою.
Кожна сторінка - окремий модуль у `src/findash/dashboard/pages/`, зареєстрований у `pages/__init__.py` (`PAGES`).
Сторінки не залежать одна від одної, тож їх можна робити паралельно.

Що має модуль сторінки:

| Ім'я | Що робить |
| --- | --- |
| `TITLE` | назва в меню |
| `layout()` | статична розмітка сторінки (без даних). Усі `id` елементів починаються з назви сторінки, напр. `expenses-...` |
| `register(app, data)` | реєструє callbacks сторінки. `data` - `Dataset` з `findash.pipeline` |

Що сторінка отримує:

- Глобальні фільтри - `Input("filters", "data")`. Перетвори на об'єкт: `f = Filters.from_store(store)` (`dashboard/filters.py`).
  Поля: `start`, `end` (дати за Києвом, цілі місяці для пресетів), `categories`, `wallets` (порожньо = усі),
  `currency` (`"uah"` або `"usd"`), `exclude_one_offs`. У сховищі є ще `last_date` - остання дата в даних (щоб позначити неповний місяць).
- Рядки: `f.rows(data.transactions)` - доходи й витрати за фільтрами, перекази вже виключені;
  `f.previous_rows(...)` - той самий вибір за попередній період такої ж довжини.
- Розрахунки - лише з `findash.metrics` (`totals`, `monthly`, `by_category`, `category_change`, `category_month`, `yearly_summary`),
  щоб усі сторінки рахували однаково. Суми додатні, колонка суми - `amount_uah` або `amount_usd`.
- Формат чисел - `dashboard/fmt.py` (`money`, `percent`, `currency_label`).

Сторінка не змінює глобальні фільтри і не читає файли напряму.
