# Лабораторная работа № 4. Патенты

Telegram-бот ищет патентные публикации через [SerpApi](https://serpapi.com/google-patents-api) по словам или номеру публикации. Число результатов для каждого пользователя хранится в SQLite.

## Запуск в PowerShell

Нужен Python 3.11 или новее, токен бота от [@BotFather](https://t.me/BotFather) и ключ из личного кабинета [SerpApi](https://serpapi.com/manage-api-key).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:TELEGRAM_BOT_TOKEN = 'токен от BotFather'
$env:SERPAPI_KEY = 'ключ SerpApi'
.\.venv\Scripts\python.exe bot.py
```

- `/start` открывает меню.
- `/search solar battery` ищет по словам. Можно отправить тот же текст отдельным сообщением.
- `US8110241B2` ищет конкретную публикацию. Допускаются пробелы и дефисы внутри номера.
- `/limit 2` сохраняет настройку. `/settings` показывает текущее значение.

## Анализ данных

```powershell
.\.venv\Scripts\python.exe analysis.py
```

Скрипт читает локальный CSV, печатает результат теста и создаёт `patent_applications.png`. Источники данных за 2024 год — показатели Всемирного банка [IP.PAT.RESD](https://data.worldbank.org/indicator/IP.PAT.RESD) и [IP.PAT.NRES](https://data.worldbank.org/indicator/IP.PAT.NRES), исходный поставщик данных — WIPO. В CSV включены восемь выбранных стран с доступными значениями по обоим показателям.

В выборке из восьми стран ρ Спирмена = 0,3810, двустороннее p-значение = 0,3599. На уровне 0,05 оснований отвергнуть нулевую гипотезу нет.
