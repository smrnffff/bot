import logging
import os
import sqlite3
from dataclasses import dataclass
from typing import Optional

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

DB_PATH = os.getenv("DB_PATH", "dating_bot.db")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
MODERATOR_SECRET = os.getenv("MODERATOR_SECRET", "super_secret_mod_code")

(
    PROFILE_NAME,
    PROFILE_AGE,
    PROFILE_COURSE,
    PROFILE_PHOTO,
    MESSAGE_TEXT,
) = range(5)

MAIN_MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton("📝 Создать анкету"), KeyboardButton("👤 Моя анкета")],
        [KeyboardButton("🔎 Смотреть анкеты"), KeyboardButton("❓ Помощь")],
    ],
    resize_keyboard=True,
)


@dataclass
class Profile:
    user_id: int
    name: str
    age: int
    course: str
    photo_file_id: str
    active: int


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                name TEXT,
                age INTEGER,
                course TEXT,
                photo_file_id TEXT,
                active INTEGER DEFAULT 1,
                is_admin INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS likes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_user_id INTEGER NOT NULL,
                to_user_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(from_user_id, to_user_id)
            );
            """
        )


def upsert_user_meta(user_id: int, username: Optional[str]) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users(user_id, username)
            VALUES(?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username=excluded.username
            """,
            (user_id, username),
        )


def save_profile(
    user_id: int,
    username: Optional[str],
    name: str,
    age: int,
    course: str,
    photo_file_id: str,
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users(user_id, username, name, age, course, photo_file_id, active)
            VALUES(?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                name=excluded.name,
                age=excluded.age,
                course=excluded.course,
                photo_file_id=excluded.photo_file_id,
                active=1
            """,
            (user_id, username, name, age, course, photo_file_id),
        )


def get_profile(user_id: int) -> Optional[Profile]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id, name, age, course, photo_file_id, active FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not row or not row["name"]:
            return None
        return Profile(**row)


def get_username(user_id: int) -> Optional[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT username FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return None
        return row["username"]


def get_profiles_for_browse(user_id: int) -> list[Profile]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT user_id, name, age, course, photo_file_id, active
            FROM users
            WHERE user_id != ? AND active = 1 AND name IS NOT NULL AND photo_file_id IS NOT NULL
            ORDER BY created_at DESC
            """,
            (user_id,),
        ).fetchall()
        return [Profile(**row) for row in rows]


def add_like(from_user_id: int, to_user_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO likes(from_user_id, to_user_id) VALUES(?, ?)",
            (from_user_id, to_user_id),
        )
        return cur.rowcount > 0


def has_like(from_user_id: int, to_user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM likes WHERE from_user_id = ? AND to_user_id = ?",
            (from_user_id, to_user_id),
        ).fetchone()
        return bool(row)


def is_admin(user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT is_admin FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return bool(row and row["is_admin"] == 1)


def promote_admin(user_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users(user_id, is_admin)
            VALUES(?, 1)
            ON CONFLICT(user_id) DO UPDATE SET is_admin=1
            """,
            (user_id,),
        )


def get_all_profiles() -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT user_id, username, name, age, course, active, created_at
            FROM users
            WHERE name IS NOT NULL
            ORDER BY created_at DESC
            """
        ).fetchall()


def toggle_active(user_id: int) -> Optional[int]:
    with get_conn() as conn:
        row = conn.execute("SELECT active FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return None
        new_value = 0 if row["active"] == 1 else 1
        conn.execute("UPDATE users SET active = ? WHERE user_id = ?", (new_value, user_id))
        return new_value


def profile_caption(profile: Profile) -> str:
    return f"{profile.name}, {profile.age}\nКурс: {profile.course}"


def browse_keyboard(target_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("👍", callback_data=f"like:{target_id}"),
                InlineKeyboardButton("👎", callback_data=f"dislike:{target_id}"),
                InlineKeyboardButton("✉️", callback_data=f"message:{target_id}"),
                InlineKeyboardButton("↩️", callback_data="back"),
            ]
        ]
    )


def notification_keyboard(target_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("👍 Оценить в ответ", callback_data=f"like:{target_id}"),
                InlineKeyboardButton("👎", callback_data=f"dislike:{target_id}"),
                InlineKeyboardButton("✉️ Написать", callback_data=f"message:{target_id}"),
            ]
        ]
    )


def tg_link(user_id: int, username: Optional[str], name: str) -> str:
    if username:
        return f"https://t.me/{username}"
    safe_name = name.replace("<", "").replace(">", "")
    return f"tg://user?id={user_id} ({safe_name})"


async def notify_mutual_like(
    context: ContextTypes.DEFAULT_TYPE,
    user_a: Profile,
    user_b: Profile,
) -> None:
    user_a_username = get_username(user_a.user_id)
    user_b_username = get_username(user_b.user_id)

    a_link = tg_link(user_a.user_id, user_a_username, user_a.name)
    b_link = tg_link(user_b.user_id, user_b_username, user_b.name)

    await context.bot.send_message(
        chat_id=user_a.user_id,
        text=(
            "💘 Взаимный лайк!\n"
            f"Вы понравились друг другу с {user_b.name}.\n"
            f"Ссылка на Telegram: {b_link}"
        ),
    )
    await context.bot.send_message(
        chat_id=user_b.user_id,
        text=(
            "💘 Взаимный лайк!\n"
            f"Вы понравились друг другу с {user_a.name}.\n"
            f"Ссылка на Telegram: {a_link}"
        ),
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    upsert_user_meta(user.id, user.username)
    await update.message.reply_text(
        "Привет! Я бот знакомств. Создай анкету и начинай листать профили 👇",
        reply_markup=MAIN_MENU,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Как пользоваться:\n"
        "1) Нажми «📝 Создать анкету» и введи имя, возраст, курс, фото.\n"
        "2) Нажми «🔎 Смотреть анкеты».\n"
        "3) Под анкетой есть кнопки: лайк, дизлайк, написать, назад.\n"
        "4) «👤 Моя анкета» — посмотреть свою анкету.\n\n"
        "Скрытая модерация: /mod <секретный_код>."
    )
    await update.message.reply_text(text, reply_markup=MAIN_MENU)


async def show_my_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    p = get_profile(update.effective_user.id)
    if not p:
        await update.message.reply_text("У вас еще нет анкеты. Нажмите «📝 Создать анкету».", reply_markup=MAIN_MENU)
        return
    await update.message.reply_photo(photo=p.photo_file_id, caption=profile_caption(p), reply_markup=MAIN_MENU)


async def create_profile_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Введите ваше имя:", reply_markup=ReplyKeyboardRemove())
    return PROFILE_NAME


async def set_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["new_name"] = update.message.text.strip()
    await update.message.reply_text("Введите возраст (числом):")
    return PROFILE_AGE


async def set_age(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if not text.isdigit() or not (16 <= int(text) <= 99):
        await update.message.reply_text("Возраст должен быть числом от 16 до 99. Попробуйте снова:")
        return PROFILE_AGE
    context.user_data["new_age"] = int(text)
    await update.message.reply_text("Введите курс только цифрой (например: 1, 2, 3, 4):")
    return PROFILE_COURSE


async def set_course(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    course = update.message.text.strip()
    if not course.isdigit():
        await update.message.reply_text("Курс должен содержать только цифру(ы). Например: 2")
        return PROFILE_COURSE

    context.user_data["new_course"] = course
    await update.message.reply_text("Отправьте вашу фотографию:")
    return PROFILE_PHOTO


async def set_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.message.photo:
        await update.message.reply_text("Нужна именно фотография. Отправьте фото:")
        return PROFILE_PHOTO

    user = update.effective_user
    photo_id = update.message.photo[-1].file_id
    save_profile(
        user_id=user.id,
        username=user.username,
        name=context.user_data["new_name"],
        age=context.user_data["new_age"],
        course=context.user_data["new_course"],
        photo_file_id=photo_id,
    )
    await update.message.reply_text("Анкета сохранена ✅", reply_markup=MAIN_MENU)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("message_target", None)
    await update.message.reply_text("Отменено.", reply_markup=MAIN_MENU)
    return ConversationHandler.END


async def browse_profiles(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    my_profile = get_profile(user_id)
    if not my_profile:
        await update.message.reply_text("Сначала создайте анкету через «📝 Создать анкету».", reply_markup=MAIN_MENU)
        return

    profiles = get_profiles_for_browse(user_id)
    context.user_data["browse_profiles"] = profiles
    context.user_data["browse_index"] = 0
    if not profiles:
        await update.message.reply_text("Пока нет доступных анкет 🙌", reply_markup=MAIN_MENU)
        return

    await send_current_profile(update, context, from_message=True)


async def send_current_profile(update: Update, context: ContextTypes.DEFAULT_TYPE, from_message: bool = False) -> None:
    profiles: list[Profile] = context.user_data.get("browse_profiles", [])
    idx = context.user_data.get("browse_index", 0)
    target = update.message if from_message else update.callback_query.message

    if idx >= len(profiles):
        await target.reply_text("Анкеты закончились. Возвращайтесь позже 👀", reply_markup=MAIN_MENU)
        return

    p = profiles[idx]
    await target.reply_photo(photo=p.photo_file_id, caption=profile_caption(p), reply_markup=browse_keyboard(p.user_id))


def is_callback_from_browse(context: ContextTypes.DEFAULT_TYPE, target_id: int) -> bool:
    profiles: list[Profile] = context.user_data.get("browse_profiles", [])
    idx = context.user_data.get("browse_index", 0)
    if not profiles or idx >= len(profiles):
        return False
    return profiles[idx].user_id == target_id


async def process_like(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    from_user_id: int,
    to_user_id: int,
) -> None:
    created = add_like(from_user_id, to_user_id)
    sender = get_profile(from_user_id)
    target = get_profile(to_user_id)

    if not sender:
        await update.callback_query.message.reply_text("Сначала создайте свою анкету.", reply_markup=MAIN_MENU)
        return

    if created:
        await context.bot.send_photo(
            chat_id=to_user_id,
            photo=sender.photo_file_id,
            caption=(
                "Вам поставили лайк ❤️\n\n"
                f"{profile_caption(sender)}"
            ),
            reply_markup=notification_keyboard(sender.user_id),
        )

    if target and has_like(to_user_id, from_user_id):
        await notify_mutual_like(context, sender, target)


async def on_browse_action(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Optional[int]:
    query = update.callback_query
    await query.answer()

    action, target_id_raw = query.data.split(":") if ":" in query.data else (query.data, None)
    user = update.effective_user

    if action == "back":
        await query.message.reply_text("Главное меню", reply_markup=MAIN_MENU)
        return ConversationHandler.END

    if not target_id_raw:
        return ConversationHandler.END

    target_id = int(target_id_raw)
    from_browse = is_callback_from_browse(context, target_id)

    if action == "like":
        await process_like(update, context, user.id, target_id)
        await query.message.reply_text("Лайк отправлен ✅")

    elif action == "dislike":
        await query.message.reply_text("Пропущено 👌")

    elif action == "message":
        context.user_data["message_target"] = target_id
        await query.message.reply_text("Введите сообщение для пользователя:")
        return MESSAGE_TEXT

    if from_browse and action in {"like", "dislike"}:
        context.user_data["browse_index"] = context.user_data.get("browse_index", 0) + 1
        await send_current_profile(update, context)

    return ConversationHandler.END


async def message_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    target_id = context.user_data.get("message_target")
    if not target_id:
        await update.message.reply_text("Не выбран получатель.", reply_markup=MAIN_MENU)
        return ConversationHandler.END

    sender = get_profile(update.effective_user.id)
    msg = update.message.text.strip()
    text = "Вам написал пользователь из ленты знакомств 💬\n"
    if sender:
        text += f"От: {sender.name}, {sender.age} (курс: {sender.course})\n"
    text += f"Сообщение: {msg}"
    await context.bot.send_message(chat_id=target_id, text=text)
    await update.message.reply_text("Сообщение отправлено ✅", reply_markup=MAIN_MENU)
    context.user_data.pop("message_target", None)
    return ConversationHandler.END


async def mod_login(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Использование: /mod <секретный_код>")
        return
    if context.args[0] != MODERATOR_SECRET:
        await update.message.reply_text("Неверный код.")
        return

    user = update.effective_user
    promote_admin(user.id)
    await update.message.reply_text(
        "Режим модератора активирован. Команды:\n/mod_profiles — посмотреть анкеты\n/mod_toggle <user_id> — скрыть/вернуть анкету"
    )


async def mod_profiles(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("Нет доступа.")
        return

    profiles = get_all_profiles()
    if not profiles:
        await update.message.reply_text("Анкет нет.")
        return

    for p in profiles:
        await update.message.reply_text(
            f"ID: {p['user_id']}\n"
            f"Username: @{p['username'] or '-'}\n"
            f"Имя: {p['name']}\n"
            f"Возраст: {p['age']}\n"
            f"Курс: {p['course']}\n"
            f"Активна: {'Да' if p['active'] else 'Нет'}\n"
            f"Создана: {p['created_at']}"
        )


async def mod_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("Нет доступа.")
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Использование: /mod_toggle <user_id>")
        return

    target_id = int(context.args[0])
    new_value = toggle_active(target_id)
    if new_value is None:
        await update.message.reply_text("Пользователь не найден.")
    else:
        await update.message.reply_text("Готово: анкета активна." if new_value == 1 else "Готово: анкета скрыта.")


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Укажите BOT_TOKEN в переменных окружения")

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    profile_conv = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex("^📝 Создать анкету$"), create_profile_entry)],
        states={
            PROFILE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_name)],
            PROFILE_AGE: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_age)],
            PROFILE_COURSE: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_course)],
            PROFILE_PHOTO: [MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), set_photo)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    msg_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(on_browse_action, pattern=r"^message:\d+$")],
        states={
            MESSAGE_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, message_to_user)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        map_to_parent={ConversationHandler.END: ConversationHandler.END},
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(MessageHandler(filters.Regex("^❓ Помощь$"), help_cmd))
    app.add_handler(profile_conv)
    app.add_handler(MessageHandler(filters.Regex("^👤 Моя анкета$"), show_my_profile))
    app.add_handler(MessageHandler(filters.Regex("^🔎 Смотреть анкеты$"), browse_profiles))
    app.add_handler(CallbackQueryHandler(on_browse_action, pattern=r"^(like|dislike):\d+$|^back$"))
    app.add_handler(msg_conv)

    app.add_handler(CommandHandler("mod", mod_login))
    app.add_handler(CommandHandler("mod_profiles", mod_profiles))
    app.add_handler(CommandHandler("mod_toggle", mod_toggle))

    app.run_polling()


if __name__ == "__main__":
    main()
