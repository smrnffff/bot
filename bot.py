import asyncio
import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from telegram import ReplyKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

DATABASE = Path(__file__).with_name("settings.sqlite3")
MENU = ReplyKeyboardMarkup([["Поиск патентов", "Настройки"]], resize_keyboard=True)
HELP = (
    "Отправь название изобретения или номер публикации, например US8110241B2.\n"
    "/search solar battery — поиск по теме\n"
    "/limit 3 — сохраняет число результатов (от 1 до 5)\n"
    "/settings — показывает настройки"
)


def user_limit(user_id, new_limit=None):
    with closing(sqlite3.connect(DATABASE)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS settings "
                "(user_id INTEGER PRIMARY KEY, result_limit INTEGER NOT NULL)"
            )
            if new_limit is not None:
                connection.execute(
                    "INSERT INTO settings VALUES (?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET result_limit = excluded.result_limit",
                    (user_id, new_limit),
                )
            row = connection.execute(
                "SELECT result_limit FROM settings WHERE user_id = ?", (user_id,)
            ).fetchone()
            return row[0] if row else 3


def find_patents(query, limit, api_key):
    number = re.sub(r"[\s-]", "", query).upper()
    by_number = re.fullmatch(r"[A-Z]{2}\d{4,}[A-Z]\d{0,2}", number)
    params = {
        "engine": "google_patents",
        "api_key": api_key,
        "q": number if by_number else query,
    }

    try:
        with urlopen("https://serpapi.com/search.json?" + urlencode(params), timeout=15) as response:
            data = json.load(response)
        if data.get("error"):
            if data.get("search_information", {}).get("total_results") == 0:
                return []
            raise RuntimeError("Сервис патентов не смог выполнить запрос.")
        results = data.get("organic_results", [])
        if not isinstance(results, list):
            raise ValueError("Некорректный список результатов")
        results = [item for item in results if isinstance(item, dict) and item.get("patent_id")]
        if by_number:
            results = [item for item in results if item.get("publication_number") == number]
        return results[:limit]
    except HTTPError as error:
        messages = {
            401: "Проверь ключ SerpApi.",
            403: "Сервис отклонил доступ. Проверь ключ SerpApi.",
            429: "Лимит запросов SerpApi исчерпан. Попробуй позже.",
        }
        raise RuntimeError(messages.get(error.code, "Ошибка сервиса патентов.")) from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Сервис патентов недоступен. Попробуй позже.") from None
    except (ValueError, AttributeError, TypeError):
        raise RuntimeError("Сервис вернул данные в неожиданном формате.") from None


def patent_card(item):
    title = str(item.get("title") or "Без названия")[:250]
    number = item.get("publication_number") or "—"
    date = item.get("publication_date") or "—"
    inventor = str(item.get("inventor") or "—")[:160]
    link = item.get("patent_link") or ""
    return f"{title}\nНомер — {number}\nДата — {date}\nАвтор — {inventor}\n{link}"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP, reply_markup=MENU)


async def settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    limit = user_limit(update.effective_user.id)
    await update.message.reply_text(f"Результатов за один запрос — {limit}. Изменить можно командой /limit 1–5.")


async def set_limit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) != 1 or context.args[0] not in ("1", "2", "3", "4", "5"):
        await update.message.reply_text("Укажи целое число от 1 до 5. Например, /limit 2.")
        return
    limit = user_limit(update.effective_user.id, int(context.args[0]))
    await update.message.reply_text(f"Сохранено. Результатов за один запрос — {limit}.")


async def send_search(update, context, query):
    query = query.strip()
    if not 2 <= len(query) <= 120:
        await update.message.reply_text("Введи запрос длиной от 2 до 120 символов.")
        return
    limit = user_limit(update.effective_user.id)
    try:
        patents = await asyncio.to_thread(find_patents, query, limit, context.bot_data["api_key"])
        cards = [patent_card(patent) for patent in patents]
    except RuntimeError as error:
        await update.message.reply_text(str(error))
        return
    if not cards:
        await update.message.reply_text("Публикации не найдены. Проверь запрос или попробуй другие слова.")
        return
    for card in cards:
        await update.message.reply_text(card, disable_web_page_preview=True)


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_search(update, context, " ".join(context.args))


async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.message.text
    if query == "Поиск патентов":
        await update.message.reply_text("Введи название изобретения или номер публикации.")
    elif query == "Настройки":
        await settings(update, context)
    else:
        await send_search(update, context, query)


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Неизвестная команда. Список команд — /help.")


async def handle_error(update, context):
    logging.error("Ошибка обработчика: %s", type(context.error).__name__)
    if isinstance(update, Update) and update.message:
        await update.message.reply_text("Не удалось обработать запрос. Попробуй ещё раз.")


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not token or not api_key:
        raise SystemExit("Задай TELEGRAM_BOT_TOKEN и SERPAPI_KEY перед запуском.")

    app = Application.builder().token(token).build()
    app.bot_data["api_key"] = api_key
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("settings", settings))
    app.add_handler(CommandHandler("limit", set_limit))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_message))
    app.add_error_handler(handle_error)
    app.run_polling()


if __name__ == "__main__":
    main()
