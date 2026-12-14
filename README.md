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
