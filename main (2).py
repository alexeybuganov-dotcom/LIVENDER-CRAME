import asyncio
import json
import logging
import os
import secrets
import sqlite3
import msvcrt
import sys
import subprocess
import urllib.request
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

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

BASE_DIR = Path(__file__).resolve().parent
VERSION_FILE = BASE_DIR / "version.json"
DB_FILE = BASE_DIR / "livender.db"
LOCK_FILE = BASE_DIR / "livender.lock"
UPDATE_DIR = BASE_DIR / ".update"
BACKUP_DIR = BASE_DIR / "backups"

GITHUB_USER = "alexeybuganov-dotcom"
GITHUB_REPO = "LIVENDER-CRAME"
GITHUB_BRANCH = "main"
RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_USER}/{GITHUB_REPO}/{GITHUB_BRANCH}"
REMOTE_MAIN_URL = f"{RAW_BASE}/main.py"
REMOTE_VERSION_URL = f"{RAW_BASE}/version.json"

UPDATE_DELAY = 180
VERSION_CHECK_INTERVAL = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

if not BOT_TOKEN:
    raise RuntimeError(
        "Не задан BOT_TOKEN. В PowerShell выполните: "
        '$env:BOT_TOKEN="НОВЫЙ_ТОКЕН"'
    )

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
INSTANCE_LOCK = None
UPDATE_IN_PROGRESS = False


# =====================================
# DATABASE
# =====================================

db = sqlite3.connect(DB_FILE, timeout=30)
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
columns = {row[1] for row in db.execute("PRAGMA table_info(players)")}
if "passport_number" not in columns:
    db.execute("ALTER TABLE players ADD COLUMN passport_number TEXT")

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
db.execute("""
CREATE TABLE IF NOT EXISTS update_deliveries (
    user_id INTEGER NOT NULL,
    version TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    sent INTEGER DEFAULT 0,
    PRIMARY KEY(user_id, version)
)
""")
db.commit()


# =====================================
# ORGANIZATIONS
# =====================================

ORGANIZATIONS = {
    "🚔 МВД": ("Министерство внутренних дел", "Охрана общественного порядка и безопасность граждан.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие медицинской карты", "Среднее образование"]),
    "🚦 ГИБДД": ("Государственная инспекция безопасности дорожного движения", "Контроль дорожного движения и безопасность на дорогах.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие водительского удостоверения", "Наличие медицинской карты"]),
    "🛡️ ФСБ": ("Федеральная служба безопасности", "Государственная безопасность и защита интересов государства.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие медицинской карты", "Среднее или высшее образование"]),
    "🚒 МЧС": ("Министерство чрезвычайных ситуаций", "Спасение граждан и ликвидация чрезвычайных ситуаций.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие медицинской карты", "Среднее образование"]),
    "🎖️ Армия": ("Вооружённые силы", "Военная служба и защита государства.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие медицинской карты", "Среднее образование"]),
    "⚖️ Прокуратура": ("Прокуратура", "Надзор за соблюдением законов.", ["Возраст от 18 лет", "Наличие паспорта", "Высшее образование", "Справка о несудимости"]),
    "🏛️ Суд": ("Судебная система", "Рассмотрение дел и принятие решений.", ["Возраст от 21 года", "Наличие паспорта", "Высшее образование", "Справка о несудимости"]),
    "🏥 Минздрав": ("Министерство здравоохранения", "Организация медицинской помощи.", ["Возраст от 18 лет", "Наличие паспорта", "Наличие медицинской карты", "Медицинское образование"]),
    "📚 Минобразования": ("Министерство образования", "Развитие образования.", ["Возраст от 18 лет", "Наличие паспорта", "Среднее или высшее образование"]),
    "🏢 Правительство": ("Правительство LIVENDER-CRAME", "Управление государством.", ["Возраст от 21 года", "Наличие паспорта", "Высшее образование", "Справка о несудимости"]),
}


# =====================================
# FSM STATES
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
    return db.execute("SELECT * FROM players WHERE user_id=?", (user_id,)).fetchone()


def has_document(user_id, document_type):
    return db.execute(
        "SELECT document_number FROM documents WHERE user_id=? AND document_type=?",
        (user_id, document_type)
    ).fetchone()


def issue_document(user_id, document_type, prefix, details):
    number = generate_number(prefix)
    db.execute("""
        INSERT INTO documents(user_id, document_type, document_number, details, issued_at)
        VALUES(?,?,?,?,?)
        ON CONFLICT(user_id, document_type) DO UPDATE SET
        document_number=excluded.document_number,
        details=excluded.details,
        issued_at=excluded.issued_at
    """, (user_id, document_type, number, json.dumps(details, ensure_ascii=False), get_time()))
    db.commit()
    return number


def get_document_details(user_id, document_type):
    row = db.execute(
        "SELECT details FROM documents WHERE user_id=? AND document_type=?",
        (user_id, document_type)
    ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return {}


def get_installed_version():
    try:
        data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
        return str(data["version"])
    except Exception:
        return "0.0"


def setting(key):
    row = db.execute("SELECT value FROM bot_settings WHERE setting=?", (key,)).fetchone()
    return row[0] if row else None


def set_setting(key, value):
    db.execute("""
        INSERT INTO bot_settings(setting, value) VALUES(?,?)
        ON CONFLICT(setting) DO UPDATE SET value=excluded.value
    """, (key, str(value)))
    db.commit()


def initialize_version():
    installed = get_installed_version()
    if setting("bot_version") is None:
        set_setting("bot_version", installed)
    elif setting("bot_version") != installed:
        set_setting("bot_version", installed)
    if setting("notified_version") == installed:
        set_setting("notified_version", "")
    logging.info("Установленная версия: %s", installed)


# =====================================
# SINGLE INSTANCE LOCK (WINDOWS)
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
        msvcrt.locking(INSTANCE_LOCK.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError as error:
        logging.error("Бот уже запущен или блокировка недоступна: %s", error)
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
        msvcrt.locking(INSTANCE_LOCK.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    INSTANCE_LOCK.close()
    INSTANCE_LOCK = None


# =====================================
# REMOTE UPDATE SYSTEM
# =====================================

def _http_get(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "LIVENDER-CRAME-Updater"}
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read()


async def get_remote_version():
    try:
        raw = await asyncio.to_thread(_http_get, REMOTE_VERSION_URL)
        info = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(info, dict) or not str(info.get("version", "")).strip():
            return None
        return info
    except Exception as error:
        logging.warning("Не удалось проверить GitHub: %s", error)
        return None


async def deliver_pending_updates():
    rows = db.execute("""
        SELECT user_id, version, title, description
        FROM update_deliveries WHERE sent=0 LIMIT 100
    """).fetchall()

    for user_id, version, title, description in rows:
        try:
            await bot.send_message(
                user_id,
                "🌆 LIVENDER-CRAME\n\n"
                "🆕 ДОСТУПНО ОБНОВЛЕНИЕ!\n\n"
                f"Версия: {version}\n"
                f"📢 {title or 'LIVENDER-CRAME'}\n"
                f"📝 {description or 'Новое обновление!'}\n\n"
                "Установка общей версии выполняется администратором бота.",
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[[KeyboardButton(text="↻ Обновить бота")]],
                    resize_keyboard=True
                )
            )
            db.execute(
                "UPDATE update_deliveries SET sent=1 WHERE user_id=? AND version=?",
                (user_id, version)
            )
            db.commit()
            await asyncio.sleep(0.05)
        except Exception as error:
            logging.warning("Не отправлено уведомление %s: %s", user_id, error)


async def send_update_notifications():
    logging.info("Проверка обновлений GitHub запущена.")
    while True:
        try:
            await asyncio.sleep(VERSION_CHECK_INTERVAL)
            remote = await get_remote_version()
            if not remote:
                await deliver_pending_updates()
                continue

            remote_version = str(remote["version"])
            installed = setting("bot_version") or get_installed_version()
            notified = setting("notified_version") or ""

            if remote_version != installed and remote_version != notified:
                logging.info("Новая версия %s. Ждём %s секунд.", remote_version, UPDATE_DELAY)
                await asyncio.sleep(UPDATE_DELAY)

                confirmed = await get_remote_version()
                if not confirmed or str(confirmed.get("version")) != remote_version:
                    continue

                title = str(confirmed.get("title", "LIVENDER-CRAME"))[:150]
                description = str(confirmed.get("description", "Новое обновление!"))[:700]

                recipients = {row[0] for row in db.execute("SELECT user_id FROM players").fetchall()}
                if ADMIN_ID:
                    recipients.add(ADMIN_ID)

                for user_id in recipients:
                    db.execute("""
                        INSERT OR IGNORE INTO update_deliveries
                        (user_id, version, title, description, sent)
                        VALUES(?,?,?,?,0)
                    """, (user_id, remote_version, title, description))

                db.commit()
                set_setting("notified_version", remote_version)
                logging.info("Уведомления для версии %s поставлены в очередь.", remote_version)

            await deliver_pending_updates()

        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("Ошибка цикла обновлений.")
            await asyncio.sleep(10)


def create_windows_updater(staged_main, staged_version):
    """Создаёт BAT, который ждёт завершения текущего процесса, заменяет файлы и запускает бота."""
    pid = os.getpid()
    python_exe = sys.executable
    bat_path = BASE_DIR / "apply_update.bat"

    content = f"""@echo off
setlocal
cd /d "{BASE_DIR}"
:wait_for_bot
tasklist /FI "PID eq {pid}" 2>NUL | findstr /R /C:"[ ]{pid}[ ]" >NUL
if not errorlevel 1 (
  timeout /t 2 /nobreak >NUL
  goto wait_for_bot
)
if not exist "{staged_main}" exit /b 10
if not exist "{staged_version}" exit /b 11
copy /Y "{staged_main}" "{BASE_DIR / 'main.py'}" >NUL
if errorlevel 1 exit /b 12
copy /Y "{staged_version}" "{VERSION_FILE}" >NUL
if errorlevel 1 exit /b 13
start "" "{python_exe}" "{BASE_DIR / 'main.py'}"
exit /b 0
"""
    bat_path.write_text(content, encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
    subprocess.Popen(
        ["cmd.exe", "/c", "start", "", "/min", "cmd.exe", "/c", str(bat_path)],
        cwd=str(BASE_DIR),
        creationflags=flags
    )


async def install_remote_update():
    global UPDATE_IN_PROGRESS
    if UPDATE_IN_PROGRESS:
        return False, "Установка уже выполняется."

    UPDATE_IN_PROGRESS = True
    try:
        remote_info = await get_remote_version()
        if not remote_info:
            return False, "Не удалось получить version.json с GitHub."

        new_version = str(remote_info["version"])
        if new_version == get_installed_version():
            return False, "Уже установлена эта версия."

        main_bytes, version_bytes = await asyncio.gather(
            asyncio.to_thread(_http_get, REMOTE_MAIN_URL),
            asyncio.to_thread(_http_get, REMOTE_VERSION_URL)
        )

        main_text = main_bytes.decode("utf-8-sig")
        version_text = version_bytes.decode("utf-8-sig")
        version_info = json.loads(version_text)

        if str(version_info.get("version")) != new_version:
            return False, "Версии main.py и version.json не совпали."

        compile(main_text, "main.py", "exec")

        UPDATE_DIR.mkdir(exist_ok=True)
        BACKUP_DIR.mkdir(exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        current_main = BASE_DIR / "main.py"
        if current_main.exists():
            (BACKUP_DIR / f"main_{stamp}.py").write_bytes(current_main.read_bytes())
        if VERSION_FILE.exists():
            (BACKUP_DIR / f"version_{stamp}.json").write_bytes(VERSION_FILE.read_bytes())

        staged_main = UPDATE_DIR / "main.py"
        staged_version = UPDATE_DIR / "version.json"
        staged_main.write_bytes(main_bytes)
        staged_version.write_bytes(version_bytes)

        # Убедимся, что файлы на диске читаются и проходят проверку.
        compile(staged_main.read_text(encoding="utf-8-sig"), "main.py", "exec")
        json.loads(staged_version.read_text(encoding="utf-8-sig"))

        create_windows_updater(staged_main, staged_version)
        return True, f"Обновление {new_version} загружено. Бот сейчас перезапустится."

    except Exception as error:
        logging.exception("Ошибка установки обновления")
        UPDATE_IN_PROGRESS = False
        return False, f"Ошибка установки: {error}"


# =====================================
# KEYBOARDS
# =====================================

def main_menu():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🛂 Паспорт")],
        [KeyboardButton(text="💼 Работа"), KeyboardButton(text="🏦 Банк")],
        [KeyboardButton(text="🏙️ Город"), KeyboardButton(text="🏢 Бизнес")],
        [KeyboardButton(text="🏛️ Правительство")]
    ], resize_keyboard=True)


def work_menu():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="🚔 МВД"), KeyboardButton(text="🚦 ГИБДД")],
        [KeyboardButton(text="🛡️ ФСБ"), KeyboardButton(text="🚒 МЧС")],
        [KeyboardButton(text="🎖️ Армия"), KeyboardButton(text="⚖️ Прокуратура")],
        [KeyboardButton(text="🏛️ Суд"), KeyboardButton(text="🏥 Минздрав")],
        [KeyboardButton(text="📚 Минобразования"), KeyboardButton(text="🏢 Правительство")],
        [KeyboardButton(text="📨 Мои заявления")],
        [KeyboardButton(text="⬅️ Главное меню")]
    ], resize_keyboard=True)


def government_menu():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="🏥 Получить медкарту")],
        [KeyboardButton(text="🚗 Получить водительские права")],
        [KeyboardButton(text="🎓 Получить документ об образовании")],
        [KeyboardButton(text="📄 Справка о несудимости")],
        [KeyboardButton(text="📂 Мои документы")],
        [KeyboardButton(text="⬅️ Главное меню")]
    ], resize_keyboard=True)


# =====================================
# REGISTRATION
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    player = get_player(message.from_user.id)
    if player:
        await message.answer("🌆 LIVENDER-CRAME\n\nС возвращением, гражданин!", reply_markup=main_menu())
        return
    await state.set_state(Registration.first_name)
    await message.answer("🌆 LIVENDER-CRAME\n\n📝 РЕГИСТРАЦИЯ ГРАЖДАНИНА\n\nВведите имя персонажа:")


@dp.message(Registration.first_name)
async def register_name(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 30:
        await message.answer("Введите имя до 30 символов.")
        return
    await state.update_data(first_name=value)
    await state.set_state(Registration.last_name)
    await message.answer("Введите фамилию персонажа:")


@dp.message(Registration.last_name)
async def register_last_name(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 30:
        await message.answer("Введите фамилию до 30 символов.")
        return
    await state.update_data(last_name=value)
    await state.set_state(Registration.age)
    await message.answer("🎂 Укажите возраст персонажа (14–100):")


@dp.message(Registration.age)
async def register_age(message: Message, state: FSMContext):
    if not message.text or not message.text.isdigit() or not 14 <= int(message.text) <= 100:
        await message.answer("Введите возраст числом от 14 до 100.")
        return
    await state.update_data(age=int(message.text))
    await state.set_state(Registration.citizenship)
    await message.answer("🌍 Укажите гражданство персонажа:")


@dp.message(Registration.citizenship)
async def register_citizenship(message: Message, state: FSMContext):
    citizenship = (message.text or "").strip()
    if not citizenship or len(citizenship) > 40:
        await message.answer("Введите гражданство до 40 символов.")
        return
    data = await state.get_data()
    passport_number = generate_number("LC")
    db.execute("""
        INSERT INTO players(user_id, first_name, last_name, age, citizenship, balance, passport_number)
        VALUES(?,?,?,?,?,?,?)
    """, (message.from_user.id, data["first_name"], data["last_name"], data["age"], citizenship, 1000, passport_number))
    db.commit()
    await state.clear()
    await message.answer(
        "🎉 ГРАЖДАНСТВО ПОЛУЧЕНО!\n\n"
        f"👤 {data['first_name']} {data['last_name']}\n"
        f"🎂 Возраст: {data['age']}\n🌍 Гражданство: {citizenship}\n"
        f"🛂 Паспорт: {passport_number}\n💵 Баланс: $1000",
        reply_markup=main_menu()
    )


# =====================================
# PROFILE / PASSPORT / BANK / CITY / BUSINESS
# =====================================

@dp.message(F.text == "👤 Профиль")
async def profile(message: Message):
    p = get_player(message.from_user.id)
    if not p:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    await message.answer(
        "👤 ВАШ ПРОФИЛЬ\n\n"
        f"Имя: {p[1]}\nФамилия: {p[2]}\nВозраст: {p[3]}\n"
        f"Гражданство: {p[4]}\nБаланс: ${p[5]}"
    )


@dp.message(F.text == "🛂 Паспорт")
async def passport(message: Message):
    p = get_player(message.from_user.id)
    if not p:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    number = p[6]
    if not number:
        number = generate_number("LC")
        db.execute("UPDATE players SET passport_number=? WHERE user_id=?", (number, message.from_user.id))
        db.commit()
    await message.answer(
        "━━━━━━━━━━━━━━━━━━━━\n🌆 LIVENDER-CRAME\n🛂 ПАСПОРТ ГРАЖДАНИНА\n━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 Имя: {p[1]}\n👤 Фамилия: {p[2]}\n🎂 Возраст: {p[3]}\n"
        f"🌍 Гражданство: {p[4]}\n\n🏛 Государство: LIVENDER-CRAME\n"
        f"🔢 Номер паспорта: {number}\n\n🟢 Статус: Действующий гражданин"
    )


@dp.message(F.text == "🏦 Банк")
async def bank(message: Message):
    p = get_player(message.from_user.id)
    if not p:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    await message.answer(f"🏦 ГОСУДАРСТВЕННЫЙ БАНК\n\n💵 Ваш счёт: ${p[5]}\nБанковская система находится в разработке.")


@dp.message(F.text == "🏙️ Город")
async def city(message: Message):
    await message.answer("🏙️ ГОРОД LIVENDER-CRAME\n\nГородская система находится в разработке.")


@dp.message(F.text == "🏢 Бизнес")
async def business(message: Message):
    await message.answer("🏢 БИЗНЕС-ЦЕНТР\n\nПокупка и управление бизнесом скоро появятся!")


# =====================================
# WORK / APPLICATIONS
# =====================================

@dp.message(F.text == "💼 Работа")
async def work(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💼 ЦЕНТР ТРУДОУСТРОЙСТВА\n\nВыберите государственную организацию.", reply_markup=work_menu())


@dp.message(F.text.in_(list(ORGANIZATIONS.keys())))
async def organization_details(message: Message, state: FSMContext):
    await state.clear()
    name, description, requirements = ORGANIZATIONS[message.text]
    await state.update_data(organization=message.text)
    await message.answer(
        f"{message.text}\n{name}\n\n📋 Описание:\n{description}\n\n📌 Требования:\n"
        + "\n".join(f"• {x}" for x in requirements)
        + "\n\nДля подачи заявления нажмите кнопку ниже.",
        reply_markup=ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text="📋 Подать заявление")],
            [KeyboardButton(text="⬅️ Назад к организациям")]
        ], resize_keyboard=True)
    )


@dp.message(F.text == "📋 Подать заявление")
async def apply_start(message: Message, state: FSMContext):
    p = get_player(message.from_user.id)
    if not p:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    data = await state.get_data()
    org = data.get("organization")
    if org not in ORGANIZATIONS:
        await message.answer("Сначала выберите организацию.", reply_markup=work_menu())
        return

    requirements = ORGANIZATIONS[org][2]
    if "Возраст от 18 лет" in requirements and p[3] < 18:
        await message.answer("❌ Для этой организации нужен возраст от 18 лет.")
        return
    if "Возраст от 21 года" in requirements and p[3] < 21:
        await message.answer("❌ Для этой организации нужен возраст от 21 года.")
        return

    missing = []
    for req in requirements:
        if req == "Наличие паспорта" and not p[6]:
            missing.append(req)
        elif req == "Наличие медицинской карты" and not has_document(message.from_user.id, "Медицинская карта"):
            missing.append(req)
        elif req == "Наличие водительского удостоверения" and not has_document(message.from_user.id, "Водительское удостоверение"):
            missing.append(req)
        elif req == "Справка о несудимости" and not has_document(message.from_user.id, "Справка о несудимости"):
            missing.append(req)
        elif req in ("Медицинское образование", "Высшее образование", "Среднее образование", "Среднее или высшее образование"):
            details = get_document_details(message.from_user.id, "Образование") or {}
            level = details.get("level")
            allowed = {
                "Медицинское образование": ["Медицинское"],
                "Высшее образование": ["Высшее"],
                "Среднее образование": ["Среднее", "Высшее", "Медицинское"],
                "Среднее или высшее образование": ["Среднее", "Высшее", "Медицинское"]
            }
            if level not in allowed[req]:
                missing.append(req)

    if missing:
        await message.answer("❌ Не хватает документов:\n" + "\n".join(f"• {x}" for x in missing) + "\n\nПерейдите в раздел 🏛️ Правительство.")
        return

    await state.set_state(Application.education)
    await message.answer(f"📋 ЗАЯВЛЕНИЕ НА ТРУДОУСТРОЙСТВО\n\nОрганизация: {org}\n\nУкажите ваше образование:")


@dp.message(Application.education)
async def application_education(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 100:
        await message.answer("Укажите образование (до 100 символов).")
        return
    await state.update_data(education=value)
    await state.set_state(Application.reason)
    await message.answer("Почему вы хотите работать в этой организации?")


@dp.message(Application.reason)
async def application_reason(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 500:
        await message.answer("Ответ должен содержать до 500 символов.")
        return
    await state.update_data(reason=value)
    await state.set_state(Application.experience)
    await message.answer("Есть ли у вас опыт работы? Опишите его или напишите «Нет».")


@dp.message(Application.experience)
async def application_experience(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 500:
        await message.answer("Ответ должен содержать до 500 символов.")
        return
    data = await state.get_data()
    if not get_player(message.from_user.id):
        await state.clear()
        await message.answer("Аккаунт не найден. Используйте /start.")
        return
    db.execute("""
        INSERT INTO applications(user_id, organization, education, reason, experience, status, created_at)
        VALUES(?,?,?,?,?,?,?)
    """, (message.from_user.id, data["organization"], data["education"], data["reason"], value, "На рассмотрении", get_time()))
    db.commit()
    app_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    await state.clear()
    await message.answer(
        f"✅ ЗАЯВЛЕНИЕ ОТПРАВЛЕНО!\n\nНомер: №{app_id}\nОрганизация: {data['organization']}\n"
        f"Образование: {data['education']}\n📨 Статус: На рассмотрении",
        reply_markup=work_menu()
    )


@dp.message(F.text == "📨 Мои заявления")
async def my_applications(message: Message):
    rows = db.execute("""
        SELECT id, organization, status, created_at FROM applications
        WHERE user_id=? ORDER BY id DESC LIMIT 20
    """, (message.from_user.id,)).fetchall()
    if not rows:
        await message.answer("📨 У вас пока нет заявлений.")
        return
    text = "📨 МОИ ЗАЯВЛЕНИЯ\n\n"
    for row in rows:
        text += f"№{row[0]}\nОрганизация: {row[1]}\nСтатус: {row[2]}\nДата: {row[3]}\n\n"
    await message.answer(text, reply_markup=work_menu())


# =====================================
# GOVERNMENT DOCUMENTS
# =====================================

@dp.message(F.text == "🏛️ Правительство")
async def government(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🏛️ ПРАВИТЕЛЬСТВО LIVENDER-CRAME\n\nГосударственный центр игровых документов.", reply_markup=government_menu())


@dp.message(F.text == "🏥 Получить медкарту")
async def medical_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    existing = has_document(message.from_user.id, "Медицинская карта")
    if existing:
        await message.answer(f"🏥 Медкарта уже оформлена.\nНомер: {existing[0]}")
        return
    await state.set_state(DocumentForm.health)
    await message.answer("🏥 Игровая медицинская карта.\nУкажите группу здоровья: I, II или III.")


@dp.message(DocumentForm.health)
async def medical_finish(message: Message, state: FSMContext):
    value = (message.text or "").strip().upper()
    if value not in ("I", "II", "III"):
        await message.answer("Введите I, II или III.")
        return
    number = issue_document(message.from_user.id, "Медицинская карта", "MED", {"health_group": value})
    await state.clear()
    await message.answer(f"✅ МЕДКАРТА ОФОРМЛЕНА\nНомер: {number}\nГруппа: {value}\nДата: {get_time()}")


@dp.message(F.text == "🎓 Получить документ об образовании")
async def education_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    existing = has_document(message.from_user.id, "Образование")
    if existing:
        await message.answer(f"🎓 Документ уже оформлен.\nНомер: {existing[0]}")
        return
    await state.set_state(DocumentForm.education)
    await message.answer("🎓 Выберите образование: Среднее, Высшее или Медицинское.")


@dp.message(DocumentForm.education)
async def education_finish(message: Message, state: FSMContext):
    value = (message.text or "").strip().capitalize()
    if value not in ("Среднее", "Высшее", "Медицинское"):
        await message.answer("Выберите: Среднее, Высшее или Медицинское.")
        return
    number = issue_document(message.from_user.id, "Образование", "EDU", {"level": value})
    await state.clear()
    await message.answer(f"✅ ДОКУМЕНТ ОБ ОБРАЗОВАНИИ ОФОРМЛЕН\nНомер: {number}\nУровень: {value}\nДата: {get_time()}")


@dp.message(F.text == "🚗 Получить водительские права")
async def license_start(message: Message, state: FSMContext):
    if not get_player(message.from_user.id):
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    if not has_document(message.from_user.id, "Медицинская карта"):
        await message.answer("❌ Сначала нужна медицинская карта.")
        return
    existing = has_document(message.from_user.id, "Водительское удостоверение")
    if existing:
        await message.answer(f"🚗 Права уже оформлены.\nНомер: {existing[0]}")
        return
    await state.set_state(DocumentForm.license)
    await message.answer("🚗 Выберите категорию водительских прав: A, B или C.")


@dp.message(DocumentForm.license)
async def license_finish(message: Message, state: FSMContext):
    value = (message.text or "").strip().upper()
    if value not in ("A", "B", "C"):
        await message.answer("Доступные категории: A, B, C.")
        return
    number = issue_document(message.from_user.id, "Водительское удостоверение", "DRV", {"category": value})
    await state.clear()
    await message.answer(f"✅ ВОДИТЕЛЬСКОЕ УДОСТОВЕРЕНИЕ ОФОРМЛЕНО\nНомер: {number}\nКатегория: {value}\nДата: {get_time()}")


@dp.message(F.text == "📄 Справка о несудимости")
async def criminal_certificate(message: Message, state: FSMContext):
    await state.clear()
    if not get_player(message.from_user.id):
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    existing = has_document(message.from_user.id, "Справка о несудимости")
    if existing:
        await message.answer(f"📄 Справка уже оформлена.\nНомер: {existing[0]}")
        return
    number = issue_document(message.from_user.id, "Справка о несудимости", "CR", {"status": "Не судим (игровой статус)"})
    await message.answer(f"✅ СПРАВКА ВЫДАНА\nНомер: {number}\nСтатус: Не судим (игровой статус)\nДата: {get_time()}")


@dp.message(F.text == "📂 Мои документы")
async def my_documents(message: Message):
    p = get_player(message.from_user.id)
    if not p:
        await message.answer("Сначала зарегистрируйтесь через /start.")
        return
    rows = db.execute("""
        SELECT document_type, document_number, details, issued_at
        FROM documents WHERE user_id=? ORDER BY id DESC
    """, (message.from_user.id,)).fetchall()
    result = f"📂 МОИ ДОКУМЕНТЫ\n\n🛂 Паспорт: {p[6] or 'Не оформлен'}\n\n"
    if not rows:
        result += "Дополнительных документов пока нет."
    else:
        for row in rows:
            try:
                details = json.loads(row[2])
            except Exception:
                details = {}
            result += f"📄 {row[0]}\nНомер: {row[1]}\nДанные: {json.dumps(details, ensure_ascii=False)}\nДата: {row[3]}\n\n"
    await message.answer(result, reply_markup=government_menu())


# =====================================
# UPDATE BUTTON — ADMIN ONLY
# =====================================

@dp.message(F.text == "↻ Обновить бота")
async def update_button(message: Message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        await message.answer(
            "ℹ️ Обновление устанавливает администратор бота. "
            "После перезапуска новая версия станет доступна всем игрокам.",
            reply_markup=main_menu()
        )
        return

    await message.answer("⏳ Проверяю GitHub и загружаю обновление...")
    success, result = await install_remote_update()
    await message.answer(result)
    if success:
        # BAT ждёт закрытия процесса, поэтому корректно останавливаем polling.
        await dp.stop_polling()


# =====================================
# NAVIGATION / CANCEL
# =====================================

@dp.message(F.text == "⬅️ Главное меню")
async def back_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🌆 LIVENDER-CRAME\n\nГлавное меню.", reply_markup=main_menu())


@dp.message(F.text == "⬅️ Назад к организациям")
async def back_work(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💼 ЦЕНТР ТРУДОУСТРОЙСТВА\n\nВыберите организацию.", reply_markup=work_menu())


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_menu())


@dp.message()
async def unknown(message: Message):
    await message.answer("Неизвестная команда.\nИспользуйте кнопки меню или /start.")


# =====================================
# RUN
# =====================================

async def main():
    if not BOT_TOKEN:
        logging.error('Не задан BOT_TOKEN. Установи переменную окружения BOT_TOKEN.')
        return
    if not ADMIN_ID:
        logging.warning('ADMIN_ID не задан. Установка обновлений будет недоступна.')

    if not acquire_instance_lock():
        print("❌ LIVENDER-CRAME УЖЕ ЗАПУЩЕН! Закрой предыдущую копию.")
        return

    update_task = None
    try:
        initialize_version()
        print(f"LIVENDER-CRAME запущен! Версия: {get_installed_version()}")
        update_task = asyncio.create_task(send_update_notifications())
        await dp.start_polling(bot)
    finally:
        if update_task:
            update_task.cancel()
            try:
                await update_task
            except asyncio.CancelledError:
                pass
        try:
            db.close()
        finally:
            await bot.session.close()
            release_instance_lock()
        logging.info("LIVENDER-CRAME остановлен.")


if __name__ == "__main__":
    asyncio.run(main())
