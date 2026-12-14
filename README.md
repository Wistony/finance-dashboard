# finance-dashboard

Особистий фінансовий дашборд на основі експортів Spendee (Dash, запускається локально).

Особисті дані **не** зберігаються в репозиторії: експорти, курси і довідники лежать у `data/`
(разом з `cache/` і `config.yaml` ігнорується git).

## Налаштування на Windows (PowerShell)

```powershell
cd <шлях-до>\finance-dashboard
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item config.example.yaml config.yaml
```

Відкрий `config.yaml` і вкажи шляхи до експортів Spendee, файлу курсів НБУ і папки з довідниками.
