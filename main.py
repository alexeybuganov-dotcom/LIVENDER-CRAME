
import asyncio
import json
import logging
import os
import secrets
import sqlite3
import msvcrt

from pathlib import Path
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage


# =====================================
# LIVENDER-CRAME CONFIG
# =====================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_НОВЫЙ_ТОКЕН")

BASE_DIR = Path(__file__).resolve().parent
VERSION_FILE = BASE_DIR / "version.json"
DB_FILE = BASE_DIR / "livender.db"
LOCK_FILE = BASE_DIR / "livender.lock"

UPDATE_DELAY = 180
VERSION_CHECK_INTERVAL = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

INSTANCE_LOCK = None


# =====================================
# DATABASE
# =====================================

db = sqlite3.connect(
    DB_FILE,
    timeout=30
)

db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA foreign_keys=ON")


db.execute("""
CREATE TABLE IF NOT EXISTS players (
    user_id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    age INTEGER NOT NULL,
    citizenship TEXT NOT NULL,
    balance INTEGER DEFAULT 1000
)
""")

columns = [
    row[1]
    for row in db.execute(
        "PRAGMA table_info(players)"
    ).fetchall()
]

if "passport_number" not in columns:
    db.execute(
        "ALTER TABLE players ADD COLUMN passport_number TEXT"
    )


db.execute("""
CREATE TABLE IF NOT EXISTS bot_settings (
    setting TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
""")


db.execute("""
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    organization TEXT NOT NULL,
    education TEXT NOT NULL,
    reason TEXT NOT NULL,
    experience TEXT NOT NULL,
    status TEXT DEFAULT 'На рассмотрении',
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES players(user_id)
)
""")


db.execute("""
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    document_type TEXT NOT NULL,
    document_number TEXT NOT NULL,
    details TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    UNIQUE(user_id, document_type),
    FOREIGN KEY(user_id) REFERENCES players(user_id)
)
""")


# Очередь уведомлений об обновлениях.
# Каждое уведомление хранится отдельно для каждого игрока.

db.execute("""
CREATE TABLE IF NOT EXISTS update_deliveries (
    user_id INTEGER NOT NULL,
    version TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    sent INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, version)
)
""")

# Миграция старой таблицы, если она уже существовала.

delivery_columns = [
    row[1]
    for row in db.execute(
        "PRAGMA table_info(update_deliveries)"
    ).fetchall()
]

if "title" not in delivery_columns:
    db.execute(
        "ALTER TABLE update_deliveries ADD COLUMN title TEXT NOT NULL DEFAULT ''"
    )

if "description" not in delivery_columns:
    db.execute(
        "ALTER TABLE update_deliveries ADD COLUMN description TEXT NOT NULL DEFAULT ''"
    )

db.commit()


# =====================================
# ORGANIZATIONS
# =====================================

ORGANIZATIONS = {
    "🚔 МВД": {
        "name": "Министерство внутренних дел",
        "description": "Охрана общественного порядка и безопасность граждан.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие медицинской карты",
            "Среднее образование"
        ]
    },

    "🚦 ГИБДД": {
        "name": "Государственная инспекция безопасности дорожного движения",
        "description": "Контроль дорожного движения и безопасность на дорогах.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие водительского удостоверения",
            "Наличие медицинской карты"
        ]
    },

    "🛡️ ФСБ": {
        "name": "Федеральная служба безопасности",
        "description": "Государственная безопасность и защита интересов государства.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие медицинской карты",
            "Среднее или высшее образование"
        ]
    },

    "🚒 МЧС": {
        "name": "Министерство чрезвычайных ситуаций",
        "description": "Спасение граждан и ликвидация чрезвычайных ситуаций.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие медицинской карты",
            "Среднее образование"
        ]
    },

    "🎖️ Армия": {
        "name": "Вооружённые силы",
        "description": "Военная служба и защита государства.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие медицинской карты",
            "Среднее образование"
        ]
    },

    "⚖️ Прокуратура": {
        "name": "Прокуратура",
        "description": "Надзор за соблюдением законов.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Высшее образование",
            "Справка о несудимости"
        ]
    },

    "🏛️ Суд": {
        "name": "Судебная система",
        "description": "Рассмотрение дел и принятие судебных решений.",
        "requirements": [
            "Возраст от 21 года",
            "Наличие паспорта",
            "Высшее образование",
            "Справка о несудимости"
        ]
    },

    "🏥 Минздрав": {
        "name": "Министерство здравоохранения",
        "description": "Организация медицинской помощи населению.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Наличие медицинской карты",
            "Медицинское образование"
        ]
    },

    "📚 Минобразования": {
        "name": "Министерство образования",
        "description": "Развитие образования и контроль учебных учреждений.",
        "requirements": [
            "Возраст от 18 лет",
            "Наличие паспорта",
            "Среднее или высшее образование"
        ]
    },

    "🏢 Правительство": {
        "name": "Правительство LIVENDER-CRAME",
        "description": "Управление государством и развитие государственных структур.",
        "requirements": [
            "Возраст от 21 года",
            "Наличие паспорта",
            "Высшее образование",
            "Справка о несудимости"
        ]
    }
}


# =====================================
# STATES
# =====================================

class Registration(StatesGroup):
    first_name = State()
    last_name = State()
    age = State()
    citizenship = State()


class Application(StatesGroup):
    education = State()
    reason = State()
    experience = State()


class DocumentForm(StatesGroup):
    health = State()
    education = State()
    license = State()


# =====================================
# HELPERS
# =====================================

def get_time():
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def generate_number(prefix):
    return f"{prefix}-{secrets.randbelow(90000000) + 10000000}"


def get_player(user_id):
    return db.execute(
        "SELECT * FROM players WHERE user_id = ?",
        (user_id,)
    ).fetchone()


def has_document(user_id, document_type):
    return db.execute(
        """
        SELECT document_number FROM documents
        WHERE user_id = ? AND document_type = ?
        """,
        (user_id, document_type)
    ).fetchone()


def issue_document(user_id, document_type, prefix, details):
    number = generate_number(prefix)

    db.execute(
        """
        INSERT INTO documents (
            user_id,
            document_type,
            document_number,
            details,
            issued_at
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, document_type)
        DO UPDATE SET
            document_number = excluded.document_number,
            details = excluded.details,
            issued_at = excluded.issued_at
        """,
        (
            user_id,
            document_type,
            number,
            json.dumps(details, ensure_ascii=False),
            get_time()
        )
    )

    db.commit()
    return number


def get_document_details(user_id, document_type):
    row = db.execute(
        """
        SELECT details FROM documents
        WHERE user_id = ? AND document_type = ?
        """,
        (user_id, document_type)
    ).fetchone()

    if not row:
        return None

    try:
        return json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return {}


# =====================================
# VERSION SYSTEM
# =====================================

def get_update_info():
    try:
        with VERSION_FILE.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, dict):
            raise ValueError("Неверный формат version.json")

        version = data.get("version")

        if not isinstance(version, str) or not version.strip():
            raise ValueError("Не указана версия")

        return data

    except Exception as error:
        logging.error(f"Ошибка version.json: {error}")
        return None


def get_bot_version():
    info = get_update_info()

    if not info:
        return "0.0"

    return str(info["version"])


def initialize_version():
    current_version = get_bot_version()

    saved = db.execute(
        """
        SELECT value FROM bot_settings
        WHERE setting = ?
        """,
        ("bot_version",)
    ).fetchone()

    if saved is None:
        db.execute(
            """
            INSERT INTO bot_settings (setting, value)
            VALUES (?, ?)
            """,
            ("bot_version", current_version)
        )

        db.commit()

    logging.info(
        f"Контроль версии инициализирован: {current_version}"
    )


# =====================================
# SINGLE INSTANCE LOCK
# =====================================

def acquire_instance_lock():
    global INSTANCE_LOCK

    try:
        INSTANCE_LOCK = open(LOCK_FILE, "a+b")

        INSTANCE_LOCK.seek(0, os.SEEK_END)

        if INSTANCE_LOCK.tell() == 0:
            INSTANCE_LOCK.write(b"0")
            INSTANCE_LOCK.flush()

        INSTANCE_LOCK.seek(0)

        msvcrt.locking(
            INSTANCE_LOCK.fileno(),
            msvcrt.LK_NBLCK,
            1
        )

        logging.info("Блокировка экземпляра получена.")
        return True

    except OSError as error:
        logging.error(f"Не удалось получить блокировку: {error}")

        if INSTANCE_LOCK:
            INSTANCE_LOCK.close()
            INSTANCE_LOCK = None

        return False


def release_instance_lock():
    global INSTANCE_LOCK

    if INSTANCE_LOCK is None:
        return

    try:
        INSTANCE_LOCK.seek(0)

        msvcrt.locking(
            INSTANCE_LOCK.fileno(),
            msvcrt.LK_UNLCK,
            1
        )

    except OSError as error:
        logging.warning(
            f"Ошибка освобождения блокировки: {error}"
        )

    finally:
        INSTANCE_LOCK.close()
        INSTANCE_LOCK = None

        logging.info("Блокировка экземпляра освобождена.")


# =====================================
# UPDATE SYSTEM
# =====================================

async def deliver_pending_updates():
    pending = db.execute(
        """
        SELECT user_id, version, title, description
        FROM update_deliveries
        WHERE sent = 0
        ORDER BY version
        LIMIT 100
        """
    ).fetchall()

    for user_id, version, title, description in pending:
        try:
            await bot.send_message(
                user_id,
                "🌆 LIVENDER-CRAME\n\n"
                "🆕 ДОСТУПНО ОБНОВЛЕНИЕ!\n\n"
                f"Версия: {version}\n\n"
                f"📢 {title or 'LIVENDER-CRAME'}\n"
                f"📝 {description or 'Новое обновление!'}\n\n"
                "Нажмите кнопку ниже, чтобы подтвердить обновление.",
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[
                        [
                            KeyboardButton(
                                text="↻ Обновить бота"
                            )
                        ]
                    ],
                    resize_keyboard=True
                )
            )

            db.execute(
                """
                UPDATE update_deliveries
                SET sent = 1
                WHERE user_id = ? AND version = ?
                """,
                (user_id, version)
            )

            db.commit()

            logging.info(
                f"Уведомление {version} отправлено игроку {user_id}"
            )

            await asyncio.sleep(0.05)

        except Exception as error:
            logging.warning(
                f"Не удалось отправить обновление игроку "
                f"{user_id}: {error}. Повторим позже."
            )


async def send_update_notifications():
    logging.info("Система обновлений запущена.")

    while True:
        try:
            await asyncio.sleep(VERSION_CHECK_INTERVAL)

            info = get_update_info()

            if not info:
                continue

            current_version = str(info["version"])

            saved = db.execute(
                """
                SELECT value FROM bot_settings
                WHERE setting = ?
                """,
                ("bot_version",)
            ).fetchone()

            if not saved:
                initialize_version()
                continue

            old_version = saved[0]

            # Проверка изменения версии.
            # Хеш main.py больше не используется.

            if current_version != old_version:
                logging.info(
                    f"Обнаружено обновление: "
                    f"{old_version} -> {current_version}"
                )

                logging.info(
                    f"Ожидание {UPDATE_DELAY} секунд перед рассылкой."
                )

                await asyncio.sleep(UPDATE_DELAY)

                # Проверяем, не изменили ли версию
                # повторно во время ожидания.

                confirmed_info = get_update_info()

                if not confirmed_info:
                    continue

                confirmed_version = str(
                    confirmed_info["version"]
                )

                if confirmed_version != current_version:
                    logging.warning(
                        "Версия изменилась во время ожидания. "
                        "Проверка будет повторена."
                    )
                    continue

                title = str(
                    confirmed_info.get(
                        "title",
                        "LIVENDER-CRAME"
                    )
                )

                description = str(
                    confirmed_info.get(
                        "description",
                        "Новое обновление!"
                    )
                )

                players = db.execute(
                    "SELECT user_id FROM players"
                ).fetchall()

                # Добавляем игрокам уведомления в очередь.

                for player in players:
                    db.execute(
                        """
                        INSERT OR IGNORE INTO update_deliveries
                        (user_id, version, title, description, sent)
                        VALUES (?, ?, ?, ?, 0)
                        """,
                        (
                            player[0],
                            current_version,
                            title,
                            description
                        )
                    )

                # Запоминаем новую версию.
                # Даже если отдельный игрок недоступен,
                # его уведомление останется в очереди.

                db.execute(
                    """
                    INSERT INTO bot_settings (setting, value)
                    VALUES (?, ?)
                    ON CONFLICT(setting)
                    DO UPDATE SET value = excluded.value
                    """,
                    ("bot_version", current_version)
                )

                db.commit()

                logging.info(
                    f"Обновление {current_version} "
                    f"добавлено в очередь для {len(players)} игроков."
                )

            # Повторно отправляем не доставленные уведомления.
            # Это работает и после перезапуска бота.

            await deliver_pending_updates()

        except asyncio.CancelledError:
            raise

        except Exception:
            logging.exception(
                "Ошибка системы обновлений. Повтор через 5 секунд."
            )

            await asyncio.sleep(5)


# =====================================
# MAIN MENU
# =====================================

def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="👤 Профиль"),
                KeyboardButton(text="🛂 Паспорт")
            ],
            [
                KeyboardButton(text="💼 Работа"),
                KeyboardButton(text="🏦 Банк")
            ],
            [
                KeyboardButton(text="🏙️ Город"),
                KeyboardButton(text="🏢 Бизнес")
            ],
            [
                KeyboardButton(text="🏛️ Правительство")
            ]
        ],
        resize_keyboard=True
    )


def work_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🚔 МВД"),
                KeyboardButton(text="🚦 ГИБДД")
            ],
            [
                KeyboardButton(text="🛡️ ФСБ"),
                KeyboardButton(text="🚒 МЧС")
            ],
            [
                KeyboardButton(text="🎖️ Армия"),
                KeyboardButton(text="⚖️ Прокуратура")
            ],
            [
                KeyboardButton(text="🏛️ Суд"),
                KeyboardButton(text="🏥 Минздрав")
            ],
            [
                KeyboardButton(text="📚 Минобразования"),
                KeyboardButton(text="🏢 Правительство")
            ],
            [
                KeyboardButton(text="📨 Мои заявления")
            ],
            [
                KeyboardButton(text="⬅️ Главное меню")
            ]
        ],
        resize_keyboard=True
    )


def government_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🏥 Получить медкарту")
            ],
            [
                KeyboardButton(text="🚗 Получить водительские права")
            ],
            [
                KeyboardButton(text="🎓 Получить документ об образовании")
            ],
            [
                KeyboardButton(text="📄 Справка о несудимости")
            ],
            [
                KeyboardButton(text="📂 Мои документы")
            ],
            [
                KeyboardButton(text="⬅️ Главное меню")
            ]
        ],
        resize_keyboard=True
    )


# =====================================
# REGISTRATION
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    player = get_player(message.from_user.id)

    if player:
        await message.answer(
            "🌆 LIVENDER-CRAME\n\n"
            "С возвращением, гражданин!",
            reply_markup=main_menu()
        )
        return

    await state.set_state(Registration.first_name)

    await message.answer(
        "🌆 LIVENDER-CRAME\n\n"
        "Добро пожаловать в виртуальное государство!\n\n"
        "📝 РЕГИСТРАЦИЯ ГРАЖДАНИНА\n\n"
        "Введите имя персонажа:"
    )


@dp.message(Registration.first_name)
async def register_name(message: Message, state: FSMContext):
    name = message.text.strip() if message.text else ""

    if not name or len(name) > 30:
        await message.answer("❌ Введите имя до 30 символов.")
        return

    await state.update_data(first_name=name)
    await state.set_state(Registration.last_name)

    await message.answer("Введите фамилию персонажа:")


@dp.message(Registration.last_name)
async def register_last_name(message: Message, state: FSMContext):
    name = message.text.strip() if message.text else ""

    if not name or len(name) > 30:
        await message.answer("❌ Введите фамилию до 30 символов.")
        return

    await state.update_data(last_name=name)
    await state.set_state(Registration.age)

    await message.answer("🎂 Укажите возраст персонажа (14–100):")


@dp.message(Registration.age)
async def register_age(message: Message, state: FSMContext):
    if not message.text or not message.text.isdigit():
        await message.answer("Введите возраст числом.")
        return

    age = int(message.text)

    if not 14 <= age <= 100:
        await message.answer("Возраст должен быть от 14 до 100.")
        return

    await state.update_data(age=age)
    await state.set_state(Registration.citizenship)

    await message.answer("🌍 Укажите гражданство персонажа:")


@dp.message(Registration.citizenship)
async def register_citizenship(message: Message, state: FSMContext):
    citizenship = message.text.strip() if message.text else ""

    if not citizenship or len(citizenship) > 40:
        await message.answer("Введите гражданство до 40 символов.")
        return

    data = await state.get_data()

    passport_number = generate_number("LC")

    db.execute(
        """
        INSERT INTO players (
            user_id, first_name, last_name,
            age, citizenship, balance, passport_number
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            message.from_user.id,
            data["first_name"],
            data["last_name"],
            data["age"],
            citizenship,
            1000,
            passport_number
        )
    )

    db.commit()
    await state.clear()

    await message.answer(
        "🎉 ГРАЖДАНСТВО ПОЛУЧЕНО!\n\n"
        "🌆 LIVENDER-CRAME\n\n"
        f"👤 {data['first_name']} {data['last_name']}\n"
        f"🎂 Возраст: {data['age']}\n"
        f"🌍 Гражданство: {citizenship}\n"
        f"🛂 Паспорт: {passport_number}\n"
        "💵 Стартовый баланс: $1000\n\n"
        "Добро пожаловать в государство!",
        reply_markup=main_menu()
    )


# =====================================
# PROFILE
# =====================================

@dp.message(F.text == "👤 Профиль")
async def profile(message: Message):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return

    await message.answer(
        "👤 ВАШ ПРОФИЛЬ\n\n"
        f"Имя: {player[1]}\n"
        f"Фамилия: {player[2]}\n"
        f"Возраст: {player[3]}\n"
        f"Гражданство: {player[4]}\n"
        f"Баланс: ${player[5]}"
    )


# =====================================
# PASSPORT
# =====================================

@dp.message(F.text == "🛂 Паспорт")
async def passport(message: Message):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return

    passport_number = player[6]

    if not passport_number:
        passport_number = generate_number("LC")

        db.execute(
            """
            UPDATE players
            SET passport_number = ?
            WHERE user_id = ?
            """,
            (passport_number, message.from_user.id)
        )

        db.commit()

    await message.answer(
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🌆 LIVENDER-CRAME\n"
        "🛂 ПАСПОРТ ГРАЖДАНИНА\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 Имя: {player[1]}\n"
        f"👤 Фамилия: {player[2]}\n"
        f"🎂 Возраст: {player[3]}\n"
        f"🌍 Гражданство: {player[4]}\n\n"
        "🏛 Государство: LIVENDER-CRAME\n"
        f"🔢 Номер паспорта: {passport_number}\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "✍️ Государственная подпись:\n"
        "GGsLvCR\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "🟢 Статус: Действующий гражданин"
    )


# =====================================
# BANK
# =====================================

@dp.message(F.text == "🏦 Банк")
async def bank(message: Message):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return

    await message.answer(
        "🏦 ГОСУДАРСТВЕННЫЙ БАНК\n\n"
        f"💵 Ваш счёт: ${player[5]}\n"
        "Банковская система находится в разработке."
    )


# =====================================
# CITY
# =====================================

@dp.message(F.text == "🏙️ Город")
async def city(message: Message):
    await message.answer(
        "🏙️ ГОРОД LIVENDER-CRAME\n\n"
        "Городская система находится в разработке."
    )


# =====================================
# BUSINESS
# =====================================

@dp.message(F.text == "🏢 Бизнес")
async def business(message: Message):
    await message.answer(
        "🏢 БИЗНЕС-ЦЕНТР\n\n"
        "Покупка и управление бизнесом скоро появятся!"
    )


# =====================================
# WORK MENU
# =====================================

@dp.message(F.text == "💼 Работа")
async def work(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "💼 ЦЕНТР ТРУДОУСТРОЙСТВА\n\n"
        "Выберите государственную организацию.\n\n"
        "Для поступления необходимо заполнить заявление. "
        "Некоторые организации требуют дополнительные документы.",
        reply_markup=work_menu()
    )


# =====================================
# ORGANIZATION DETAILS
# =====================================

@dp.message(F.text.in_(list(ORGANIZATIONS.keys())))
async def organization_details(message: Message, state: FSMContext):
    await state.clear()

    organization = ORGANIZATIONS[message.text]

    requirements = "\n".join(
        f"• {item}"
        for item in organization["requirements"]
    )

    await state.update_data(
        organization=message.text
    )

    await message.answer(
        f"{message.text}\n"
        f"{organization['name']}\n\n"
        f"📋 Описание:\n{organization['description']}\n\n"
        f"📌 Требования:\n{requirements}\n\n"
        "Для подачи заявления нажмите кнопку ниже.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="📋 Подать заявление")],
                [KeyboardButton(text="⬅️ Назад к организациям")]
            ],
            resize_keyboard=True
        )
    )


# =====================================
# APPLY FOR JOB
# =====================================

@dp.message(F.text == "📋 Подать заявление")
async def apply_start(message: Message, state: FSMContext):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return

    data = await state.get_data()
    organization = data.get("organization")

    if not organization or organization not in ORGANIZATIONS:
        await message.answer(
            "Сначала выберите организацию в центре трудоустройства.",
            reply_markup=work_menu()
        )
        return

    requirements = ORGANIZATIONS[organization]["requirements"]

    if "Возраст от 18 лет" in requirements and player[3] < 18:
        await message.answer(
            "❌ Для этой организации нужен возраст от 18 лет."
        )
        return

    if "Возраст от 21 года" in requirements and player[3] < 21:
        await message.answer(
            "❌ Для этой организации нужен возраст от 21 года."
        )
        return

    missing = []

    for requirement in requirements:

        if requirement == "Наличие паспорта" and not player[6]:
            missing.append(requirement)

        elif requirement == "Наличие медицинской карты":
            if not has_document(
                message.from_user.id,
                "Медицинская карта"
            ):
                missing.append(requirement)

        elif requirement == "Наличие водительского удостоверения":
            if not has_document(
                message.from_user.id,
                "Водительское удостоверение"
            ):
                missing.append(requirement)

        elif requirement == "Справка о несудимости":
            if not has_document(
                message.from_user.id,
                "Справка о несудимости"
            ):
                missing.append(requirement)

        elif requirement == "Медицинское образование":
            details = get_document_details(
                message.from_user.id,
                "Образование"
            )

            if not details or details.get("level") != "Медицинское":
                missing.append(requirement)

        elif requirement == "Высшее образование":
            details = get_document_details(
                message.from_user.id,
                "Образование"
            )

            if not details or details.get("level") != "Высшее":
                missing.append(requirement)

        elif requirement in [
            "Среднее или высшее образование",
            "Среднее образование"
        ]:
            details = get_document_details(
                message.from_user.id,
                "Образование"
            )

            if not details or details.get("level") not in [
                "Среднее",
                "Высшее",
                "Медицинское"
            ]:
                missing.append(requirement)

    if missing:
        await message.answer(
            "❌ Ваша заявка пока недоступна.\n\n"
            "Не хватает документов:\n"
            + "\n".join(f"• {item}" for item in missing)
            + "\n\nПерейдите в раздел 🏛️ Правительство."
        )
        return

    await state.set_state(Application.education)

    await message.answer(
        "📋 ЗАЯВЛЕНИЕ НА ТРУДОУСТРОЙСТВО\n\n"
        f"Организация: {organization}\n\n"
        "Укажите ваше образование:"
    )


@dp.message(Application.education)
async def application_education(message: Message, state: FSMContext):
    value = message.text.strip() if message.text else ""

    if not value or len(value) > 100:
        await message.answer(
            "Укажите образование (до 100 символов)."
        )
        return

    await state.update_data(education=value)
    await state.set_state(Application.reason)

    await message.answer(
        "Почему вы хотите работать в этой организации?"
    )


@dp.message(Application.reason)
async def application_reason(message: Message, state: FSMContext):
    value = message.text.strip() if message.text else ""

    if not value or len(value) > 500:
        await message.answer(
            "Ответ должен содержать до 500 символов."
        )
        return

    await state.update_data(reason=value)
    await state.set_state(Application.experience)

    await message.answer(
        "Есть ли у вас опыт работы?\n"
        "Опишите его или напишите «Нет»."
    )


@dp.message(Application.experience)
async def application_experience(message: Message, state: FSMContext):
    value = message.text.strip() if message.text else ""

    if not value or len(value) > 500:
        await message.answer(
            "Ответ должен содержать до 500 символов."
        )
        return

    data = await state.get_data()
    player = get_player(message.from_user.id)

    if not player:
        await state.clear()
        await message.answer(
            "Аккаунт не найден. Используйте /start."
        )
        return

    db.execute(
        """
        INSERT INTO applications (
            user_id, organization, education,
            reason, experience, status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            message.from_user.id,
            data["organization"],
            data["education"],
            data["reason"],
            value,
            "На рассмотрении",
            get_time()
        )
    )

    db.commit()

    application_id = db.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    await state.clear()

    await message.answer(
        "✅ ЗАЯВЛЕНИЕ УСПЕШНО ОТПРАВЛЕНО!\n\n"
        f"Номер заявления: №{application_id}\n"
        f"Организация: {data['organization']}\n"
        f"Образование: {data['education']}\n\n"
        "📨 Статус: На рассмотрении\n\n"
        "Результат рассмотрения появится в разделе «Мои заявления».",
        reply_markup=work_menu()
    )


# =====================================
# MY APPLICATIONS
# =====================================

@dp.message(F.text == "📨 Мои заявления")
async def my_applications(message: Message):
    rows = db.execute(
        """
        SELECT id, organization, status, created_at
        FROM applications
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 20
        """,
        (message.from_user.id,)
    ).fetchall()

    if not rows:
        await message.answer("📨 У вас пока нет заявлений.")
        return

    result = "📨 МОИ ЗАЯВЛЕНИЯ\n\n"

    for row in rows:
        result += (
            f"№{row[0]}\n"
            f"Организация: {row[1]}\n"
            f"Статус: {row[2]}\n"
            f"Дата: {row[3]}\n\n"
        )

    await message.answer(
        result,
        reply_markup=work_menu()
    )


# =====================================
# GOVERNMENT MENU
# =====================================

@dp.message(F.text == "🏛️ Правительство")
async def government(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "🏛️ ПРАВИТЕЛЬСТВО LIVENDER-CRAME\n\n"
        "Государственный центр документов.\n\n"
        "Здесь можно оформить игровые документы, "
        "которые потребуются для трудоустройства.",
        reply_markup=government_menu()
    )


# =====================================
# MEDICAL CARD
# =====================================

@dp.message(F.text == "🏥 Получить медкарту")
async def medical_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer(
            "Сначала зарегистрируйтесь через /start."
        )
        return

    existing = has_document(
        message.from_user.id,
        "Медицинская карта"
    )

    if existing:
        await message.answer(
            "🏥 Медицинская карта уже оформлена.\n"
            f"Номер: {existing[0]}"
        )
        return

    await state.set_state(DocumentForm.health)

    await message.answer(
        "🏥 ОФОРМЛЕНИЕ МЕДИЦИНСКОЙ КАРТЫ\n\n"
        "Это игровой документ.\n"
        "Укажите группу здоровья персонажа:\n\n"
        "I, II или III"
    )


@dp.message(DocumentForm.health)
async def medical_finish(message: Message, state: FSMContext):
    value = message.text.strip().upper() if message.text else ""

    if value not in ["I", "II", "III"]:
        await message.answer("Введите I, II или III.")
        return

    number = issue_document(
        message.from_user.id,
        "Медицинская карта",
        "MED",
        {"health_group": value}
    )

    await state.clear()

    await message.answer(
        "✅ МЕДИЦИНСКАЯ КАРТА ОФОРМЛЕНА!\n\n"
        f"Номер: {number}\n"
        f"Группа здоровья: {value}\n"
        f"Дата выдачи: {get_time()}\n\n"
        "Документ сохранён в государственной базе."
    )


# =====================================
# EDUCATION DOCUMENT
# =====================================

@dp.message(F.text == "🎓 Получить документ об образовании")
async def education_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer(
            "Сначала зарегистрируйтесь через /start."
        )
        return

    existing = has_document(
        message.from_user.id,
        "Образование"
    )

    if existing:
        await message.answer(
            "🎓 Документ уже оформлен.\n"
            f"Номер: {existing[0]}"
        )
        return

    await state.set_state(DocumentForm.education)

    await message.answer(
        "🎓 ДОКУМЕНТ ОБ ОБРАЗОВАНИИ\n\n"
        "Выберите образование:\n\n"
        "Напишите один вариант:\n"
        "Среднее\n"
        "Высшее\n"
        "Медицинское"
    )


@dp.message(DocumentForm.education)
async def education_finish(message: Message, state: FSMContext):
    value = message.text.strip().capitalize() if message.text else ""

    allowed = [
        "Среднее",
        "Высшее",
        "Медицинское"
    ]

    if value not in allowed:
        await message.answer(
            "Выберите: Среднее, Высшее или Медицинское."
        )
        return

    number = issue_document(
        message.from_user.id,
        "Образование",
        "EDU",
        {"level": value}
    )

    await state.clear()

    await message.answer(
        "✅ ДОКУМЕНТ ОБ ОБРАЗОВАНИИ ОФОРМЛЕН!\n\n"
        f"Номер: {number}\n"
        f"Уровень: {value}\n"
        f"Дата: {get_time()}\n\n"
        "Документ сохранён в базе."
    )


# =====================================
# DRIVER LICENSE
# =====================================

@dp.message(F.text == "🚗 Получить водительские права")
async def license_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer(
            "Сначала зарегистрируйтесь через /start."
        )
        return

    if not has_document(
        message.from_user.id,
        "Медицинская карта"
    ):
        await message.answer(
            "❌ Для получения прав сначала нужна медицинская карта."
        )
        return

    existing = has_document(
        message.from_user.id,
        "Водительское удостоверение"
    )

    if existing:
        await message.answer(
            "🚗 Права уже оформлены.\n"
            f"Номер: {existing[0]}"
        )
        return

    await state.set_state(DocumentForm.license)

    await message.answer(
        "🚗 ОФОРМЛЕНИЕ ВОДИТЕЛЬСКОГО УДОСТОВЕРЕНИЯ\n\n"
        "Выберите категорию:\n"
        "A, B или C"
    )


@dp.message(DocumentForm.license)
async def license_finish(message: Message, state: FSMContext):
    value = message.text.strip().upper() if message.text else ""

    if value not in ["A", "B", "C"]:
        await message.answer(
            "Доступные категории: A, B, C."
        )
        return

    number = issue_document(
        message.from_user.id,
        "Водительское удостоверение",
        "DRV",
        {"category": value}
    )

    await state.clear()

    await message.answer(
        "✅ ВОДИТЕЛЬСКОЕ УДОСТОВЕРЕНИЕ ОФОРМЛЕНО!\n\n"
        f"Номер: {number}\n"
        f"Категория: {value}\n"
        f"Дата: {get_time()}\n\n"
        "Документ сохранён в базе."
    )


# =====================================
# CRIMINAL RECORD CERTIFICATE
# =====================================

@dp.message(F.text == "📄 Справка о несудимости")
async def criminal_certificate(message: Message, state: FSMContext):
    await state.clear()

    if not get_player(message.from_user.id):
        await message.answer(
            "Сначала зарегистрируйтесь через /start."
        )
        return

    existing = has_document(
        message.from_user.id,
        "Справка о несудимости"
    )

    if existing:
        await message.answer(
            "📄 Справка уже оформлена.\n"
            f"Номер: {existing[0]}"
        )
        return

    number = issue_document(
        message.from_user.id,
        "Справка о несудимости",
        "CR",
        {"status": "Не судим (игровой статус)"}
    )

    await message.answer(
        "✅ СПРАВКА О НЕСУДИМОСТИ ВЫДАНА!\n\n"
        f"Номер: {number}\n"
        "Статус: Не судим (игровой статус)\n"
        f"Дата: {get_time()}\n\n"
        "Документ сохранён в базе."
    )


# =====================================
# MY DOCUMENTS
# =====================================

@dp.message(F.text == "📂 Мои документы")
async def my_documents(message: Message):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer(
            "Сначала зарегистрируйтесь через /start."
        )
        return

    rows = db.execute(
        """
        SELECT document_type, document_number, details, issued_at
        FROM documents
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (message.from_user.id,)
    ).fetchall()

    result = (
        "📂 МОИ ГОСУДАРСТВЕННЫЕ ДОКУМЕНТЫ\n\n"
        f"🛂 Паспорт: {player[6] or 'Не оформлен'}\n\n"
    )

    if not rows:
        result += "Дополнительных документов пока нет."
    else:
        for row in rows:
            try:
                details = json.loads(row[2])
            except (TypeError, json.JSONDecodeError):
                details = {}

            result += (
                f"📄 {row[0]}\n"
                f"Номер: {row[1]}\n"
                f"Данные: {json.dumps(details, ensure_ascii=False)}\n"
                f"Дата выдачи: {row[3]}\n\n"
            )

    await message.answer(
        result,
        reply_markup=government_menu()
    )


# =====================================
# UPDATE BUTTON
# =====================================

@dp.message(F.text == "↻ Обновить бота")
async def update_button(message: Message):
    player = get_player(message.from_user.id)

    if not player:
        await message.answer(
            "❌ Аккаунт не найден. Используйте /start."
        )
        return

    info = get_update_info()
    version = info["version"] if info else get_bot_version()

    await message.answer(
        "🌆 LIVENDER-CRAME\n\n"
        "✅ ОБНОВЛЕНИЕ ПОДТВЕРЖДЕНО!\n\n"
        f"👤 Игрок: {player[1]}\n"
        f"🆕 Версия: {version}\n\n"
        "Ваш игровой аккаунт, паспорт, документы, "
        "заявления и баланс сохранены.\n\n"
        "Новая версия игрового кода устанавливается "
        "администратором на сервере.",
        reply_markup=main_menu()
    )


# =====================================
# NAVIGATION
# =====================================

@dp.message(F.text == "⬅️ Главное меню")
async def back_main(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "🌆 LIVENDER-CRAME\n\nГлавное меню.",
        reply_markup=main_menu()
    )


@dp.message(F.text == "⬅️ Назад к организациям")
async def back_work(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "💼 ЦЕНТР ТРУДОУСТРОЙСТВА\n\n"
        "Выберите организацию.",
        reply_markup=work_menu()
    )


# =====================================
# CANCEL
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Действие отменено.",
        reply_markup=main_menu()
    )


# =====================================
# UNKNOWN MESSAGE
# =====================================

@dp.message()
async def unknown(message: Message):
    await message.answer(
        "Неизвестная команда.\n"
        "Используйте кнопки главного меню или /start."
    )


# =====================================
# RUN
# =====================================

async def main():
    if not BOT_TOKEN or BOT_TOKEN == "ВСТАВЬ_НОВЫЙ_ТОКЕН":
        print(
            "❌ Укажи новый токен через переменную BOT_TOKEN."
        )
        return

    if not acquire_instance_lock():
        print(
            "❌ LIVENDER-CRAME УЖЕ ЗАПУЩЕН!\n"
            "Проверь, не работает ли другая копия бота."
        )
        return

    update_task = None

    try:
        initialize_version()

        print(
            "LIVENDER-CRAME запущен!\n"
            f"Версия: {get_bot_version()}"
        )

        update_task = asyncio.create_task(
            send_update_notifications()
        )

        await dp.start_polling(bot)

    finally:
        if update_task:
            update_task.cancel()

            try:
                await update_task
            except asyncio.CancelledError:
                pass

        db.close()

        await bot.session.close()

        release_instance_lock()

        logging.info("LIVENDER-CRAME остановлен.")


if __name__ == "__main__":
    asyncio.run(main())
