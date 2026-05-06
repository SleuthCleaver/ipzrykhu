# main.py
import asyncio
import logging
import time
import random
import json
import os
from typing import Tuple, Optional, Dict, List
import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat
from vkbottle import API, Bot, Keyboard, KeyboardButtonColor, Text
from vkbottle.bot import BotLabeler, Message

# ========== Настройки ==========
VK_TOKEN = "vk1.a.xBzNsZh-PzlFx88NV1k1dwZShmia-6-KjHkZTJ0GgjwTHNM3OBRo3DT8lu1KNa7bHiTm9pOlr-Nc3Wmv0Px2ZZw1PJEmTdpDZZO_UB9bMH6Bcxgr1zdoGLw_oZlWkUMYJ6Sd-Iof_KGq_YW8Asfy_myvjLPGTFwVDdyZGHVmX8x7SG63ihFcBamAdxtYcI-HnOcY_OX7Ypty-YHTgDxIJw"
ADMIN_IDS = [395753260]  # Список ID администраторов
DEFAULT_REGION = "RU"    # Регион по умолчанию для разбора номеров

# Техники / мастера — по умолчанию используем админов, можно расширить список
TECHNICIANS = ADMIN_IDS.copy()

# Параметры антиспама
SPAM_WINDOW_SECONDS = 30
SPAM_MAX_MSG_IN_WINDOW = 50
SPAM_WARN_THRESHOLD = 40
SPAM_BLOCK_SECONDS = 20 * 60
SPAM_DUPLICATE_LIMIT = 45
MAX_ATTACHMENTS_PER_MESSAGE = 10

# Параметры неактивности пользователя
USER_INACTIVITY_TIMEOUT = 10 * 60  # 10 минут в секундах

# Параметры постраничного вывода
PAGE_SIZE = 4  # заявок на страницу

# Время хранения выполненной заявки перед удалением (в секундах)
COMPLETED_RETENTION_SECONDS = 24 * 3600  # 24 часа

# ========== Напоминания для админов ==========
# Точки времени (в секундах) с момента создания заявки, когда шлём напоминания
REMINDER_SCHEDULE_SECS = [30 * 60, 60 * 60, 3 * 60 * 60]  # 30мин, 1ч, 3ч

# ========== Примеры устройств ==========
DEVICE_EXAMPLES = {
    "📱 Смартфон / Телефон": "Samsung Galaxy A53, iPhone 14, Xiaomi Redmi Note 12",
    "💻 Ноутбук / Компьютер": "ASUS X550L, Dell Inspiron 15, HP Pavilion",
    "🖨️ Принтер / МФУ": "HP LaserJet Pro, Canon imageCLASS, Xerox VersaLink",
    "📺 Телевизор / Монитор": "LG 43UN700, Samsung M7, BenQ EW2780U",
    "🎮 Игровая приставка": "PlayStation 5, Xbox Series X, Nintendo Switch"
}

# ========== Типовые проблемы по устройствам ==========
DEVICE_PROBLEMS = {
    "smartphone": [
        "📱 Разбит экран",
        "🔋 Не заряжается",
        "📶 Пропадает сеть / Сим-карта",
        "🔊 Нет звука",
        "❌ Не включается",
        "🔄 Другое"
    ],
    "computer": [
        "🧹 Требуется чистка / замена термопасты",
        "��� Установка / переустановка ОС",
        "💥 Синий / черный экран, ошибки",
        "🔊 Нет звука",
        "⚡ Проблемы с питанием / блок питания",
        "🔄 Другое"
    ],
    "printer": [
        "🖨️ Не печатает",
        "🧾 Засор / заедание бумаги",
        "🔌 Проблемы с подключением",
        "🧰 Проблемы с картриджем / печатающей головкой",
        "🔄 Другое"
    ],
    "tv_monitor": [
        "📺 Нет изображения",
        "🔊 Нет звука",
        "📺 Проблемы с входами (HDMI/AV)",
        "⚠️ Пятна / артефакты на экране",
        "�� Другое"
    ],
    "console": [
        "🎮 Не включается",
        "🔌 Проблемы с питанием",
        "🎮 Ошибки / зависания в играх",
        "📶 Проблемы с сетью",
        "🔄 Другое"
    ],
    "default": [
        "🔵 Нет изображения",
        "🔥 Перегревается",
        "⚫ Синий / Черный экран",
        "🔊 Нет звука",
        "🔋 Не включается",
        "🔄 Другое"
    ]
}

# ========== Статусы заявок ==========
REQUEST_STATUSES = {
    "🔴": "Новая",
    "🟡": "В работе",
    "🟠": "На согласовании",
    "🟢": "Выполненная",
    "🔵": "На гарантии"
}

# ========== Инициализация ==========
logging.basicConfig(level=logging.INFO)
bot = Bot(token=VK_TOKEN)
labeler = BotLabeler()

# ========== Хранилища (в памяти) ==========
user_silence = {}
user_state = {}
user_prev_state = {}
user_data = {}
requests_db: Dict[str, dict] = {}
request_counter = 0
user_disabled = {}  # uid -> True (отключенные пользователи)
admin_state = {}    # uid -> текущее состояние админа
user_last_activity = {}  # uid -> timestamp последней активности
warranty_timers = {}  # request_id -> asyncio.Task (таймеры гарантии)
completed_delete_timers = {}  # request_id -> asyncio.Task для удаления выполненных заявок

# Для назначений мастеров: master_id -> set(request_id)
master_assignments: Dict[int, set] = {m: set() for m in TECHNICIANS}

# Напоминания: request_id -> list[asyncio.Task]
reminder_timers: Dict[str, List[asyncio.Task]] = {}

# Антиспам (см. ниже обновлённую реализацию)
# (инициализация переменных будет выполнена в блоке АНТИСПАМ)

# Словарь для возможных обрезанных меток -> полные тексты (вспомогательный)
truncated_label_map: Dict[str, str] = {}

# ========== Постоянное хранилище ==========
REQUESTS_FILE = "requests_db.json"
storage_lock = asyncio.Lock()


def load_requests_db_from_file():
    """
    Загружает requests_db и request_counter из JSON-файла (если он существует).
    Выполняется синхронно при старте.
    """
    global requests_db, request_counter, master_assignments
    if not os.path.exists(REQUESTS_FILE):
        logging.info("Requests storage file not found; starting with empty DB.")
        requests_db = {}
        request_counter = 0
        return

    try:
        with open(REQUESTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            loaded_requests = data.get("requests", {})
            loaded_counter = data.get("request_counter", 0)
            # Ensure keys are strings
            requests_db = {str(k): v for k, v in loaded_requests.items()}
            request_counter = int(loaded_counter or 0)
            logging.info(f"Loaded {len(requests_db)} requests from {REQUESTS_FILE}. Counter={request_counter}")
    except Exception as e:
        logging.error(f"Failed to load requests DB from {REQUESTS_FILE}: {e}")
        requests_db = {}
        request_counter = 0

    # Восстановим master_assignments на основе загруженных заявок
    master_assignments = {m: set() for m in TECHNICIANS}
    for req_id, req in requests_db.items():
        assigned = req.get("assigned_master")
        if assigned and isinstance(assigned, int):
            if assigned not in master_assignments:
                master_assignments[assigned] = set()
            master_assignments[assigned].add(req_id)


async def save_requests_db_to_file():
    """
    Асинхронно сохраняет requests_db и request_counter в JSON-файл.
    Выполняется в отдельном потоке через asyncio.to_thread, защищено storage_lock.
    """
    global requests_db, request_counter
    async with storage_lock:
        data = {
            "request_counter": request_counter,
            "requests": requests_db
        }
        try:
            # Записываем атомарно: сначала в temp-файл, затем переименовываем
            def _write():
                tmp_path = REQUESTS_FILE + ".tmp"
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, REQUESTS_FILE)

            await asyncio.to_thread(_write)
            logging.debug(f"Requests DB saved to {REQUESTS_FILE} (count={len(requests_db)})")
        except Exception as e:
            logging.error(f"Failed to save requests DB to {REQUESTS_FILE}: {e}")


async def delete_completed_request_after_delay(req_id: str, delay_seconds: float):
    """
    Ждём delay_seconds, затем удаляем заявку req_id (если она всё ещё есть и в статусе выполнено).
    """
    try:
        await asyncio.sleep(delay_seconds)
    except asyncio.CancelledError:
        return

    if req_id not in requests_db:
        completed_delete_timers.pop(req_id, None)
        return

    req = requests_db.get(req_id)
    if not req:
        completed_delete_timers.pop(req_id, None)
        return

    # Удаляем только если заявка всё ещё выполненная
    if "🟢" in req.get("status", ""):
        try:
            # удаляем назначение мастера, таймеры гарантии и т.д.
            assigned = req.get("assigned_master")
            if assigned and assigned in master_assignments:
                try:
                    master_assignments[assigned].discard(req_id)
                except Exception:
                    pass

            if req_id in warranty_timers:
                try:
                    t = warranty_timers[req_id]
                    if t:
                        t.cancel()
                except Exception:
                    pass
                warranty_timers.pop(req_id, None)

            # Отменяем напоминания
            if req_id in reminder_timers:
                try:
                    for t in reminder_timers[req_id]:
                        if t:
                            t.cancel()
                except Exception:
                    pass
                reminder_timers.pop(req_id, None)

            # Опционально уведомим пользователя
            user_id = req.get("user_id")
            try:
                if user_id != "admin_manual" and isinstance(user_id, int):
                    asyncio.create_task(bot.api.messages.send(
                        user_id=user_id,
                        message=f"ℹ️ Ваша заявка #{req_id}, помеченная как 'Выполненная', была автоматически удалена из системы спустя 24 часа.",
                        random_id=random.randint(1, 2**31 - 1)
                    ))
            except Exception:
                logging.exception(f"Failed to notify user about deletion of {req_id}")

            # Удаляем запись
            del requests_db[req_id]
            await save_requests_db_to_file()
            logging.info(f"Auto-removed completed request {req_id} after {COMPLETED_RETENTION_SECONDS} seconds")
        except Exception:
            logging.exception(f"Failed to auto-delete completed request {req_id}")
    completed_delete_timers.pop(req_id, None)


async def restore_warranty_timers_from_db():
    """
    После загрузки requests_db запускает таймеры гарантии для заявок, у которых
    есть warranty_end_time в будущем. Если warranty_end_time уже прошёл —
    переводим заявку в выполненные и сохраняем изменения.

    Также восстанавливает задачи авт-удаления выполненных заявок (24 часа).

    Дополнительно: восстанавливает напоминания для заявок в статусе "Новая".
    """
    now = time.time()
    scheduled_warranty = 0
    scheduled_deletes = 0
    scheduled_reminders = 0
    updated = 0
    for req_id, req in list(requests_db.items()):
        try:
            # Warranty timers
            warranty_end = req.get("warranty_end_time")
            if warranty_end:
                remaining = float(warranty_end) - now
                if remaining <= 0:
                    # Гарантия уже истекла — переводим в выполнено
                    old_status = requests_db[req_id].get("status", "")
                    requests_db[req_id]["status"] = "🟢 Выполненная"
                    requests_db[req_id]["warranty_days"] = None
                    requests_db[req_id]["warranty_end_time"] = None
                    # помечаем время выполнения
                    requests_db[req_id]["completed_time"] = time.time()
                    updated += 1
                    logging.info(f"Warranty expired on disk for {req_id}; marked as completed (was: {old_status})")
                else:
                    # Запускаем таймер на оставшееся время
                    try:
                        task = asyncio.get_event_loop().create_task(warranty_timer(req_id, remaining_seconds=remaining))
                        warranty_timers[req_id] = task
                        scheduled_warranty += 1
                        logging.info(f"Scheduled warranty timer for {req_id} (remaining {int(remaining)}s)")
                    except RuntimeError:
                        try:
                            asyncio.create_task(warranty_timer(req_id, remaining_seconds=remaining))
                            warranty_timers[req_id] = None
                            scheduled_warranty += 1
                        except Exception as e:
                            logging.error(f"Failed to schedule warranty timer for {req_id}: {e}")
            # Completed deletion timers
            if "🟢" in req.get("status", ""):
                completed_time = req.get("completed_time")
                if completed_time:
                    elapsed = now - float(completed_time)
                    remaining_del = COMPLETED_RETENTION_SECONDS - elapsed
                    if remaining_del <= 0:
                        # Удаляем сразу
                        try:
                            assigned = req.get("assigned_master")
                            if assigned and assigned in master_assignments:
                                master_assignments[assigned].discard(req_id)
                        except Exception:
                            pass
                        del requests_db[req_id]
                        updated += 1
                        logging.info(f"Removed completed request {req_id} on startup (expired beyond retention).")
                    else:
                        try:
                            task = asyncio.get_event_loop().create_task(delete_completed_request_after_delay(req_id, remaining_del))
                            completed_delete_timers[req_id] = task
                            scheduled_deletes += 1
                            logging.info(f"Scheduled delete timer for completed {req_id} (remaining {int(remaining_del)}s)")
                        except RuntimeError:
                            try:
                                asyncio.create_task(delete_completed_request_after_delay(req_id, remaining_del))
                                completed_delete_timers[req_id] = None
                                scheduled_deletes += 1
                            except Exception as e:
                                logging.error(f"Failed to schedule delete timer for {req_id}: {e}")
            # Напоминания для 'Новая' заявок
            if "🔴" in req.get("status", ""):
                try:
                    schedule_reminders_for_request(req_id)
                    scheduled_reminders += 1
                except Exception as e:
                    logging.error(f"Failed to schedule reminders for {req_id}: {e}")
        except Exception:
            logging.exception(f"Error while restoring timers for {req_id}")

    if updated > 0:
        try:
            await save_requests_db_to_file()
        except Exception:
            logging.exception("Failed to save requests DB after restoring timers/cleanup on startup")

    logging.info(f"Restore finished: scheduled_warranty={scheduled_warranty}, scheduled_deletes={scheduled_deletes}, scheduled_reminders={scheduled_reminders}, updated_expired={updated}")


# ========== Утилиты ==========
def get_random_id() -> int:
    """Генерирует случайный random_id для API сообщений VK"""
    return random.randint(1, 2**31 - 1)


def _safe_label(label: str, max_len: int = 40) -> str:
    """Возвращает метку, не длиннее max_len. Если обрезаем — добавляем '...'."""
    if len(label) <= max_len:
        return label
    # обрезаем так, чтобы добавить '...'
    trimmed = label[: max_len - 3].rstrip()
    return trimmed + "..."


# ========== Клавиатуры ==========
def get_main_keyboard():
    # "Создать заявку" и "Мои заявки" в одной строке
    return (
        Keyboard(one_time=False, inline=False)
        .add(Text("📝 Создать заявку"), color=KeyboardButtonColor.POSITIVE)
        .add(Text("📋 Мои заявки"), color=KeyboardButtonColor.POSITIVE)
        .row()
        .add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    ).get_json()


def get_admin_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("📋 Список заявок"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🔎 Поиск заявок"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🔄 Обновить"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📝 Создать заявку"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🗑️ Удалить заявку"), color=KeyboardButtonColor.NEGATIVE)
    kb.row()
    kb.add(Text("📊 Изменить статус"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🚫 Управление доступом"), color=KeyboardButtonColor.NEGATIVE)
    kb.row()
    kb.add(Text("📵 Список отключенных"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🏠 На главную"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_device_type_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📱 Смартфон / Телефон"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("💻 Ноутбук / Компьютер"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("🖨️ Принтер / МФУ"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("📺 Телевизор / Монитор"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("🎮 Игровая приставка"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🔄 Другое"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def build_keyboard_from_options(options: List[str], include_back: bool = True) -> str:
    """
    Построение клавиатуры из списка ��трок-опций.
    Для каждой опции:
      - делаем безопасную метку (<=40 символов) для отображения,
      - добавляем payload={"full": original_option} чтобы при нажатии получить полный текст.
    """
    kb = Keyboard(one_time=False, inline=False)
    if include_back:
        kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
        kb.row()

    for i in range(0, len(options), 2):
        opt1 = options[i]
        label1 = _safe_label(opt1)
        # payload можно передавать как dict — vkbottle сериализует
        kb.add(Text(label1, payload={"full": opt1}), color=KeyboardButtonColor.POSITIVE)

        if label1 != opt1:
            truncated_label_map[label1] = opt1

        if i + 1 < len(options):
            opt2 = options[i + 1]
            label2 = _safe_label(opt2)
            kb.add(Text(label2, payload={"full": opt2}), color=KeyboardButtonColor.POSITIVE)
            if label2 != opt2:
                truncated_label_map[label2] = opt2
        kb.row()

    kb.add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_problem_keyboard_for(device_type: str) -> str:
    dt = (device_type or "").lower()
    if "смартфон" in dt or "телефон" in dt:
        options = DEVICE_PROBLEMS.get("smartphone", DEVICE_PROBLEMS["default"])
    elif "ноутбук" in dt or "компьютер" in dt:
        options = DEVICE_PROBLEMS.get("computer", DEVICE_PROBLEMS["default"])
    elif "принтер" in dt or "мфу" in dt:
        options = DEVICE_PROBLEMS.get("printer", DEVICE_PROBLEMS["default"])
    elif "телевизор" in dt or "монитор" in dt:
        options = DEVICE_PROBLEMS.get("tv_monitor", DEVICE_PROBLEMS["default"])
    elif "приставка" in dt or "игровая" in dt or "playstation" in dt or "xbox" in dt:
        options = DEVICE_PROBLEMS.get("console", DEVICE_PROBLEMS["default"])
    else:
        options = DEVICE_PROBLEMS.get("default")
    return build_keyboard_from_options(options, include_back=True)


def get_error_keyboard():
    return (
        Keyboard(one_time=False, inline=False)
        .add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
        .row()
        .add(Text("🔄 Начать заново"), color=KeyboardButtonColor.POSITIVE)
        .row()
        .add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    ).get_json()


def get_step_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_contact_keyboard():
    return get_step_keyboard()


def get_contact_skip_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("❌ Пропустить контакт"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_photo_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("❌ Пропустить фото"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📞 Связь с администратором"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_confirm_admin_call_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("🔙 Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("👨‍🔧 Вызвать мастера"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_cancel_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("❌ Отмена"), color=KeyboardButtonColor.NEGATIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_confirm_delete_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("✅ Подтвердить удаление"), color=KeyboardButtonColor.NEGATIVE)
    kb.add(Text("❌ Отмена"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_status_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("🔴 Новая"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🟡 В работе"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("🟠 На согласовании"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🟢 Выполненная"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("🔵 На гарантии"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("❌ Отмена"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_access_management_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("👤 Отключить пользователя"), color=KeyboardButtonColor.NEGATIVE)
    kb.add(Text("✅ Включить пользователя"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("📵 Список отключенных"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("⬅️ Назад в меню"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_confirm_creation_keyboard():
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("✅ Подтвердить создание"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("❌ Отмена"), color=KeyboardButtonColor.NEGATIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_list_nav_keyboard():
    """
    Клавиатура навигации для списка заявок: Предыдущая / Следующая / ⬅️ Назад / Просмотреть заявку
    Обработчик handle_message реагирует на 'предыдущая' / 'следующая' / 'Просмотреть заявку'.
    """
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("Предыдущая"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("Следующая"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("📄 Просмотреть заявку"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


# ========== Валидация телефона ==========
def validate_and_format_phone(text: str, default_region: str = DEFAULT_REGION) -> Optional[Dict[str, str]]:
    if not text:
        return None
    cleaned = text.strip()
    try:
        pn = phonenumbers.parse(cleaned, default_region)
    except NumberParseException:
        digits = "".join(ch for ch in cleaned if ch.isdigit())
        if not digits:
            return None
        if default_region == "RU" and digits.startswith("8") and len(digits) >= 11:
            try:
                pn = phonenumbers.parse("+7" + digits[1:], None)
            except NumberParseException:
                return None
        elif digits.startswith("7") and len(digits) >= 11:
            try:
                pn = phonenumbers.parse("+" + digits, None)
            except NumberParseException:
                return None
        else:
            try:
                pn = phonenumbers.parse(digits, default_region)
            except NumberParseException:
                return None

    if not phonenumbers.is_possible_number(pn):
        return None
    if not phonenumbers.is_valid_number(pn):
        return None

    e164 = phonenumbers.format_number(pn, PhoneNumberFormat.E164)
    national = phonenumbers.format_number(pn, PhoneNumberFormat.NATIONAL)
    return {"e164": e164, "display": national}


# ========== Вспомогательные функции ==========
def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def is_user_disabled(uid: int) -> bool:
    return uid in user_disabled


def update_user_activity(uid: int):
    """Обновляет время последней активности пользователя"""
    user_last_activity[uid] = time.time()


def clear_user_session(uid: int):
    user_state.pop(uid, None)
    user_data.pop(uid, None)
    user_prev_state.pop(uid, None)


async def notify_admin(text: str, keyboard=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.api.messages.send(
                user_id=admin_id,
                message=text,
                keyboard=keyboard,
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to notify admin {admin_id}: {e}")


async def unsilence_after_delay(uid: int, delay_seconds: int = 1800):
    await asyncio.sleep(delay_seconds)
    if uid in user_silence:
        del user_silence[uid]
        user_data.pop(uid, None)
        user_state[uid] = "device_type"
        try:
            await bot.api.messages.send(
                user_id=uid,
                message="👋 Бот снова доступен! Давайте начнем создание заявки.\nЧто у вас сломалось? Выберите тип устройства:",
                keyboard=get_device_type_keyboard(),
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to unsilence user {uid}: {e}")


async def reset_user_to_main_menu(uid: int):
    """Возвращает пользователя в главное меню из-за неактивности"""
    try:
        clear_user_session(uid)
        admin_state.pop(uid, None)
        keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
        await bot.api.messages.send(
            user_id=uid,
            message="⏱�� Из-за неактивности в течение 10 минут вы были возвращены в главное меню. Начните заново.",
            keyboard=keyboard,
            random_id=get_random_id()
        )
    except Exception as e:
        logging.error(f"Failed to reset user {uid} to main menu: {e}")


async def check_user_inactivity(uid: int) -> bool:
    """Проверяет, не превышена ли длительность неактивности пользователя"""
    if uid not in user_last_activity:
        return False

    last_activity = user_last_activity[uid]
    current_time = time.time()

    if current_time - last_activity > USER_INACTIVITY_TIMEOUT:
        await reset_user_to_main_menu(uid)
        return True

    return False


async def warranty_timer(request_id: str, remaining_seconds: float = None, remaining_seconds_override: float = None):
    """
    Таймер для гарантии. Если передан remaining_seconds — ждём это чис��о секунд.
    Если вместо этого передан remaining_seconds_override (для совместимости), используем его.
    По истечению переводит статус в выполнено, очища��т warranty_* поля и сохраняет в файл.
    """
    # Поддержка двух имён параметра (на случай вызовов)
    wait_seconds = None
    if remaining_seconds is not None:
        wait_seconds = float(remaining_seconds)
    elif remaining_seconds_override is not None:
        wait_seconds = float(remaining_seconds_override)
    else:
        # Ничего не ждать
        return

    try:
        await asyncio.sleep(wait_seconds)
    except asyncio.CancelledError:
        return

    if request_id in requests_db:
        req_data = requests_db[request_id]
        user_id = req_data["user_id"]
        old_status = req_data["status"]

        # Переводим в выполнено
        requests_db[request_id]["status"] = "🟢 Выполненная"
        # Сбрасываем warranty поля
        requests_db[request_id]["warranty_days"] = None
        requests_db[request_id]["warranty_end_time"] = None
        # Помечаем время выполнения
        requests_db[request_id]["completed_time"] = time.time()

        # Сохраняем изменения в файл
        try:
            await save_requests_db_to_file()
        except Exception:
            logging.exception("Failed to save requests DB after warranty expired")

        # Запускаем таймер удаления через 24 часа
        try:
            task = asyncio.get_event_loop().create_task(delete_completed_request_after_delay(request_id, COMPLETED_RETENTION_SECONDS))
            completed_delete_timers[request_id] = task
        except RuntimeError:
            try:
                asyncio.create_task(delete_completed_request_after_delay(request_id, COMPLETED_RETENTION_SECONDS))
                completed_delete_timers[request_id] = None
            except Exception as e:
                logging.error(f"Failed to start completed-delete timer for {request_id}: {e}")

        # Уведомляем пользователя
        if user_id != "admin_manual" and isinstance(user_id, int):
            try:
                await bot.api.messages.send(
                    user_id=user_id,
                    message=f"⏰ Уведомление: Гарантийный срок на вашу заявку #{request_id} истек. Заявка переведена в статус: 🟢 Выполненная.\nЧерез 24 часа выполненные заявки удаляются автоматически.",
                    random_id=get_random_id()
                )
            except Exception as e:
                logging.error(f"Failed to notify user {user_id} about warranty end: {e}")

        logging.info(f"Warranty expired for request {request_id}. Status changed to: Выполненная")

    # Удаляем таймер из словаря (если присутствует)
    warranty_timers.pop(request_id, None)


# ========== НАПОМИНАНИЯ АДМИНАМ ==========
async def _reminder_worker(req_id: str, reminder_index: int, delay_seconds: float):
    """
    Ждём delay_seconds, затем, если заявка все ещё в статусе 'Новая' и индекс напоминания
    еще не отмечен — отправляем напоминание администраторам и сохраняем факт отправки.
    """
    try:
        await asyncio.sleep(delay_seconds)
    except asyncio.CancelledError:
        return

    if req_id not in requests_db:
        # Заявка удалена
        return

    req = requests_db[req_id]
    if "🔴" not in req.get("status", ""):
        # Уже не новая — не напоминаем
        return

    # Проверяем, не отправляли ли это напоминание ранее
    sent = set(req.get("reminders_sent", []) or [])
    if reminder_index in sent:
        return

    # Отправляем уведомление администраторам
    try:
        created_ts = req.get("created_time")
        age_sec = int(time.time() - float(created_ts)) if created_ts else None
        age_h = ""
        if age_sec is not None:
            age_h = f" (время с создания: {age_sec // 3600}ч {(age_sec % 3600) // 60}м)"
        msg = f"🔔 Напоминание #{reminder_index + 1}: заявка {req_id} всё ещё в статусе '🔴 Новая'. Пожалуйста, обратите внимание.{age_h}\nКлиент: {req.get('data', {}).get('client_name') or req.get('user_id')}"
        await notify_admin(msg)

        # Запишем факт отправки в DB и сохраним
        sent.add(reminder_index)
        requests_db[req_id]["reminders_sent"] = sorted(list(sent))
        try:
            await save_requests_db_to_file()
        except Exception:
            logging.exception("Failed to save requests DB after reminder sent")
        logging.info(f"Sent reminder {reminder_index+1} for {req_id}")
    except Exception:
        logging.exception(f"Failed to send reminder {reminder_index+1} for {req_id}")


def _cancel_reminders_for_request(req_id: str):
    """Отменяет все запланированные задачи-напоминания для заявки."""
    if req_id in reminder_timers:
        try:
            for t in reminder_timers[req_id]:
                if t:
                    t.cancel()
        except Exception:
            pass
        reminder_timers.pop(req_id, None)


def schedule_reminders_for_request(req_id: str):
    """
    Планирует напоминания для заявки req_id согласно REMINDER_SCHEDULE_SECS.
    Если какое-то напоминание уже прошло — отправляет его немедленно (асинхронно).
    Учитывает поле requests_db[req_id]['reminders_sent'] чтобы не дублировать.
    """
    if req_id not in requests_db:
        return

    req = requests_db[req_id]
    if "🔴" not in req.get("status", ""):
        return

    created = req.get("created_time", time.time())
    sent = set(req.get("reminders_sent", []) or [])
    now = time.time()

    # Отменяем старые задачи (если есть)
    _cancel_reminders_for_request(req_id)
    reminder_timers[req_id] = []

    loop = asyncio.get_event_loop()
    for idx, sched in enumerate(REMINDER_SCHEDULE_SECS):
        if idx in sent:
            continue
        target_ts = float(created) + float(sched)
        remaining = target_ts - now
        if remaining <= 0:
            # Время уже прошло — отправляем немедленно (создаём задачу для отправки)
            try:
                task = loop.create_task(_reminder_worker(req_id, idx, 0))
                reminder_timers[req_id].append(task)
            except RuntimeError:
                try:
                    asyncio.create_task(_reminder_worker(req_id, idx, 0))
                    reminder_timers[req_id].append(None)
                except Exception as e:
                    logging.error(f"Failed to dispatch immediate reminder task for {req_id}: {e}")
        else:
            try:
                task = loop.create_task(_reminder_worker(req_id, idx, remaining))
                reminder_timers[req_id].append(task)
                logging.info(f"Scheduled reminder #{idx+1} for {req_id} in {int(remaining)}s")
            except RuntimeError:
                try:
                    asyncio.create_task(_reminder_worker(req_id, idx, remaining))
                    reminder_timers[req_id].append(None)
                except Exception as e:
                    logging.error(f"Failed to schedule reminder task for {req_id}: {e}")


# ========== АНТИСПАМ (обновлённый) ==========
# Глобальные структуры антиспама и логирования
user_msg_times = {}           # uid -> list[timestamps]  (как раньше)
user_last_text = {}           # uid -> (last_text, repeat_count)
user_blocked = {}             # uid -> unblock_timestamp
user_block_notifications = {} # uid -> last_notify_ts

# Новые: историческая статистика и логи спама (в памяти)
user_message_totals = {}      # uid -> total messages observed (helps adaptive thresholds)
user_spam_logs = {}           # uid -> list of events (warning/block/clear)

def prune_msg_times(uid: int):
    now = time.time()
    times = user_msg_times.get(uid, [])
    cutoff = now - SPAM_WINDOW_SECONDS
    times = [t for t in times if t >= cutoff]
    user_msg_times[uid] = times
    return times

def log_spam_event(uid: int, event_type: str, reason: str, context: dict = None):
    """
    Сохраняет событие антиспама в user_spam_logs[uid].
    event_type: 'warning' | 'block' | 'unblock' | 'manual_mark_safe' | 'callback'
    context: произвольный dict (последние сообщения, timestamps и т.п.)
    """
    ctx = context or {}
    entry = {
        "ts": time.time(),
        "type": event_type,
        "reason": reason,
        "context": ctx
    }
    lst = user_spam_logs.setdefault(uid, [])
    lst.append(entry)
    # Ограничиваем рост логов (например, 200 записей)
    if len(lst) > 200:
        user_spam_logs[uid] = lst[-200:]

def record_message(uid: int, text: str):
    """
    Регистрирует сообщение: времена, последнее текстовое сообщение и total count.
    Возвращает (times_in_window, (last_text, repeat_count), total_messages)
    """
    now = time.time()
    times = user_msg_times.setdefault(uid, [])
    times.append(now)
    prune_msg_times(uid)

    last, cnt = user_last_text.get(uid, ("", 0))
    if text and text == last:
        cnt += 1
    else:
        last = text
        cnt = 1 if text else 0
    user_last_text[uid] = (last, cnt)

    total = user_message_totals.get(uid, 0) + 1
    user_message_totals[uid] = total

    return user_msg_times[uid], (last, cnt), total

def get_spam_thresholds(uid: int):
    """
    Возвращает адаптивные пороги для пользователя:
      - max_msgs_in_window
      - warn_threshold
      - duplicate_limit
    Логика простая и прозрачная: для "опытных" пользователей пороги увеличены.
    Админы существенно не ограничены.
    """
    # Базовые константы
    base_max = SPAM_MAX_MSG_IN_WINDOW
    base_warn = SPAM_WARN_THRESHOLD
    base_dup = SPAM_DUPLICATE_LIMIT

    # Админы — почти без ограничений
    if is_admin(uid):
        return {
            "max_msgs": max(base_max * 10, 1000),
            "warn_threshold": max(base_warn * 10, 500),
            "dup_limit": max(base_dup * 10, 20)
        }

    # Адаптация по историческому объёму сообщений
    total = user_message_totals.get(uid, 0)
    # Если у пользователя много сообщений — даём ему чуть больше "ростера"
    if total >= 1000:
        factor = 2.0
    elif total >= 300:
        factor = 1.5
    elif total >= 100:
        factor = 1.25
    else:
        factor = 1.0

    return {
        "max_msgs": max(5, int(base_max * factor)),
        "warn_threshold": max(3, int(base_warn * factor)),
        "dup_limit": max(2, int(base_dup * factor))
    }

def block_user(uid: int, reason: str):
    unblock = time.time() + SPAM_BLOCK_SECONDS
    user_blocked[uid] = unblock
    last_notify = user_block_notifications.get(uid, 0)
    # Логируем событие блокировки с контекстом (последние 10 times и last_text)
    context = {
        "recent_times": user_msg_times.get(uid, [])[-10:],
        "last_text": user_last_text.get(uid, ("", 0))[0],
        "total_messages": user_message_totals.get(uid, 0)
    }
    log_spam_event(uid, "block", reason, context)

    if time.time() - last_notify > 60:
        user_block_notifications[uid] = time.time()
        asyncio.create_task(notify_admin(f"⚠️ Пользователь @id{uid} (ID: {uid}) был заблокирован за спам.\nПричина: {reason}\nБлок до: {time.ctime(unblock)}"))

def is_blocked(uid: int) -> Tuple[bool, float]:
    unblock = user_blocked.get(uid)
    if not unblock:
        return False, 0.0
    now = time.time()
    if now >= unblock:
        user_blocked.pop(uid, None)
        # логируем автоматическое снятие
        log_spam_event(uid, "unblock", "auto_unblock_after_timeout", {"unblock_ts": now})
        return False, 0.0
    return True, unblock - now

async def check_and_handle_spam(message: Message) -> bool:
    """
    Возвращает True если сообщение нужно остановить (spammer / blocked).
    Особенности:
      - Если сообщение пришло с payload (кнопка) — пропускаем большинство проверок (callback-exception).
      - Используются адаптивные пороги.
      - При предупреждении/блоке логируем событие.
    """
    uid = message.from_id
    # Не применяем антиспам к админам
    if is_admin(uid):
        return False

    # Если пользователь уже заблокирован — уведомляем
    blocked, remain = is_blocked(uid)
    if blocked:
        await message.answer(f"⛔ Вы временно заблокированы за спам. Подождите {int(remain)} сек.", keyboard=None)
        return True

    # Если сообщение — нажатие кнопки с payload, считаем это легитимным действием и НЕ блокируем.
    # (Но допускаем проверку на слишком много вложений.)
    has_payload = bool(getattr(message, "payload", None))
    text = (message.text or "").strip()
    att_count = len(message.attachments) if getattr(message, "attachments", None) else 0
    if att_count > MAX_ATTACHMENTS_PER_MESSAGE:
        block_user(uid, f"слишком много вложений в сообщении ({att_count})")
        await message.answer("⛔ Ваше сообщение содержит слишком много вложений — это похоже на спам. Вы временно заблокированы.", keyboard=None)
        return True

    # Регистрируем сообщение (всегда), получаем текущие times и repeat_count
    times, (last_text, repeat_count), total_msgs = record_message(uid, text)

    # Если это payload-нажатие (callback), не рассматриваем как дубликат и не считаем быстрый спам.
    if has_payload:
        # Для наблюдения логируем событие как "callback" (неопасное)
        log_spam_event(uid, "callback", "payload_click", {"payload": message.payload, "text": text, "recent_count": len(times)})
        return False

    # Получаем адаптивные пороги
    thr = get_spam_thresholds(uid)
    max_msgs = thr["max_msgs"]
    warn_thr = thr["warn_threshold"]
    dup_lim = thr["dup_limit"]

    # Повторный текст — дубликат
    if repeat_count >= dup_lim and text:
        block_user(uid, f"повторная отправка одного и того же текста ({repeat_count} раз)")
        log_spam_event(uid, "block", "duplicate_text", {"repeat_count": repeat_count, "text": text})
        await message.answer("⛔ Вы отправляете одно и то же сообщение слишком часто. Вы временно заблокированы.", keyboard=None)
        return True

    # Количество с��общений в окне
    if len(times) >= max_msgs:
        block_user(uid, f"слишком много сообщений: {len(times)} за {SPAM_WINDOW_SECONDS} секунд (thr={max_msgs})")
        log_spam_event(uid, "block", "rate_limit_exceeded", {"count_in_window": len(times), "window_s": SPAM_WINDOW_SECONDS})
        await message.answer(f"⛔ Обнаружена подозрительная активность (слишком много сообщений). Вы временно заблокированы на {SPAM_BLOCK_SECONDS // 60} минут.", keyboard=None)
        return True

    # Предупреждение
    if len(times) >= warn_thr:
        await message.answer("⚠️ Пожалуйста, не отправляйте слишком часто сообщения подряд — это может быть воспринято как спам. Если будете продолжать, временно заблокируем.", keyboard=get_step_keyboard() if user_state.get(uid) else get_main_keyboard())
        log_spam_event(uid, "warning", "approaching_rate_limit", {"count_in_window": len(times), "warn_threshold": warn_thr})
    return False

# Админские утилиты для просмотра/маркировки логов спама
@labeler.message(command="spamlog")
async def cmd_spamlog(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("❌ Формат: /spamlog USER_ID — показать лог антиспама для пользователя.", keyboard=get_admin_keyboard())
        return
    try:
        target = int(parts[1])
    except ValueError:
        await message.answer("❌ USER_ID должен быть числом.", keyboard=get_admin_keyboard())
        return
    logs = user_spam_logs.get(target, [])
    if not logs:
        await message.answer(f"ℹ️ Нет записей антиспама для @id{target}.", keyboard=get_admin_keyboard())
        return
    # Формируем краткое сообщение (не шлём слишком длинный текст)
    lines = [f"📚 Anti-spam log for @id{target} (last {min(len(logs), 50)}):\n"]
    for e in logs[-50:]:
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"]))
        typ = e["type"]
        reason = e.get("reason", "")
        ctx = e.get("context", {})
        preview_ctx = ""
        if "last_text" in ctx and ctx["last_text"]:
            preview_ctx = f" | last_text={ctx['last_text'][:60]}"
        lines.append(f"{t} | {typ.upper()} | {reason}{preview_ctx}\n")
    await message.answer("".join(lines), keyboard=get_admin_keyboard())

@labeler.message(command="mark_safe")
async def cmd_mark_safe(message: Message):
    """
    /mark_safe USER_ID — админ отмечает, что блок был ошибочным.
    Это очищает блокировку и добавляет запись manual_mark_safe.
    """
    uid = message.from_id
    if not is_admin(uid):
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("❌ Формат: /mark_safe USER_ID", keyboard=get_admin_keyboard())
        return
    try:
        target = int(parts[1])
    except ValueError:
        await message.answer("❌ USER_ID должен быть числом.", keyboard=get_admin_keyboard())
        return

    # Снять блок (если есть)
    if target in user_blocked:
        user_blocked.pop(target, None)
    # Логировать событие
    log_spam_event(target, "manual_mark_safe", f"marked_safe_by_admin_{uid}", {"admin": uid})
    await message.answer(f"✅ Пользователь @id{target} помечен как безопасный (log сохранён).", keyboard=get_admin_keyboard())
    try:
        await bot.api.messages.send(user_id=target, message="ℹ️ Вас пометили как безопасного пользователя (администратор). Если ранее вы были заблокированы — блок снят.", random_id=get_random_id())
    except Exception:
        pass

# ========== ЛОГИКА "Назад" ==========
async def handle_back_action(uid: int, message: Message):
    prev = user_prev_state.get(uid)
    curr = user_state.get(uid)

    if not prev:
        clear_user_session(uid)
        admin_state.pop(uid, None)
        keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
        await message.answer("Вы вернулись в главное меню.", keyboard=keyboard)
        return

    if curr and uid in user_data:
        if curr == "brand_model":
            user_data[uid].pop("brand_model", None)
        elif curr == "problem":
            user_data[uid].pop("problem", None)
        elif curr == "problem_other":
            user_data[uid].pop("problem", None)
            user_data[uid].pop("problem_other_text", None)
        elif curr == "device_type_other":
            user_data[uid].pop("device_type", None)
        elif curr == "contact":
            user_data[uid].pop("contact", None)
            user_data[uid].pop("contact_normalized", None)
            user_data[uid].pop("contact_provided", None)
        elif curr == "photo":
            user_data[uid].pop("photos", None)
        elif curr == "admin_req_brand_model":
            user_data[uid].pop("brand_model", None)
        elif curr == "admin_req_device_type_other":
            user_data[uid].pop("device_type", None)
        elif curr == "admin_req_problem_other":
            user_data[uid].pop("problem", None)
            user_data[uid].pop("problem_other_text", None)
        elif curr == "admin_req_client_name":
            user_data[uid].pop("client_name", None)
        elif curr == "admin_req_user_id":
            user_data[uid].pop("user_contact", None)

    user_state[uid] = prev
    user_prev_state[uid] = None

    if prev == "device_type":
        await message.answer("Что у вас сломалось? Выберите тип устройства:", keyboard=get_device_type_keyboard())
    elif prev == "brand_model":
        await message.answer("📝 Введите марку и модель устройства (например: Samsung Galaxy S23):", keyboard=get_contact_keyboard())
    elif prev == "problem":
        device_type = user_data.get(uid, {}).get("device_type", "")
        await message.answer("Что у вас не работает? Выберите проблему:", keyboard=get_problem_keyboard_for(device_type))
    elif prev == "problem_other":
        await message.answer("Опишите проблему своими словами:", keyboard=get_contact_keyboard())
    elif prev == "contact":
        await message.answer("📞 Введите ваш контактный номер телефона для связи:", keyboard=get_contact_skip_keyboard())
    elif prev == "photo":
        await message.answer("📷 Можете приложить фотографии к заявке (до 10 шт.). Если не нужно — нажмите «❌ Пропустить фото».", keyboard=get_photo_keyboard())
    elif prev == "admin_req_device_type":
        await message.answer("Шаг 1️⃣: Выберите тип устройства:", keyboard=get_device_type_keyboard())
    elif prev == "admin_req_brand_model":
        await message.answer("Шаг 2️⃣: Введите марку и модель устройства:", keyboard=get_contact_keyboard())
    elif prev == "admin_req_problem":
        device_type = user_data.get(uid, {}).get("device_type", "")
        await message.answer("Шаг 3️⃣: Выберите тип проблемы:", keyboard=get_problem_keyboard_for(device_type))
    elif prev == "admin_req_client_name":
        await message.answer("Шаг 4️⃣: Введите имя и фамилию клиента:", keyboard=get_contact_keyboard())
    elif prev == "admin_req_contact":
        await message.answer("Шаг 5️⃣: Введите контактный номер телефона (или нажмите ❌ Пропустить контакт для пропуска):", keyboard=get_contact_skip_keyboard())
    else:
        clear_user_session(uid)
        admin_state.pop(uid, None)
        keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
        await message.answer("Вы ��ернулись в главное меню.", keyboard=keyboard)


# ========== Мастер (техник) - назначение и помощь ==========
def _pick_least_loaded_master() -> Optional[int]:
    """Выбирает мастера с наименьшим количеством назначенных заявок."""
    if not master_assignments:
        return None
    # Выбираем мастер с минимальной длиной множества (и минимальным id при равенстве)
    best = None
    best_count = None
    for m, assigned in master_assignments.items():
        count = len(assigned)
        if best is None or count < best_count or (count == best_count and m < best):
            best = m
            best_count = count
    return best


def _assign_master_in_memory(req_id: str, master_id: int, master_name: str = None):
    """Обновляет внутренние структуры без уведомления."""
    # Очистим от предыдущей привязки одного мастера (если был)
    prev = requests_db[req_id].get("assigned_master")
    if prev and isinstance(prev, int):
        try:
            master_assignments.get(prev, set()).discard(req_id)
        except Exception:
            pass
    requests_db[req_id]["assigned_master"] = master_id
    if master_name:
        requests_db[req_id]["assigned_master_name"] = master_name
    else:
        # если имени нет, оставляем прежнее или None
        # не затираем прежнее имя, чтобы не терять данные при ошибках
        pass
    master_assignments.setdefault(master_id, set()).add(req_id)


async def assign_master_to_request(req_id: str, master_id: Optional[int] = None):
    """
    Назначает мастера заявке. Если master_id None — выбирает автоматически.
    Уведомляет мастера и клиента. Сохраняет имя мастера (если удалось получить).
    """
    if req_id not in requests_db:
        return None
    if master_id is None:
        master_id = _pick_least_loaded_master()
    if master_id is None:
        # нет мастеров — уведомляем админов и возвращаем None
        await notify_admin(f"⚠️ Нет доступных мастеров для назначения заявки {req_id}. Пожалуйста, назначьте вручную.")
        return None

    # Попробуем получить имя мастера через VK API
    master_name = None
    try:
        info = await bot.api.users.get(user_ids=master_id)
        user_info = None
        if isinstance(info, (list, tuple)) and info:
            user_info = info[0]
        elif info:
            user_info = info
        if user_info:
            first = getattr(user_info, "first_name", None) if not isinstance(user_info, dict) else user_info.get("first_name")
            last = getattr(user_info, "last_name", None) if not isinstance(user_info, dict) else user_info.get("last_name")
            if first or last:
                master_name = f"{first or ''} {last or ''}".strip()
    except Exception as e:
        logging.warning(f"Failed to fetch master name for {master_id}: {e}")

    _assign_master_in_memory(req_id, master_id, master_name)

    # Сохраним на диск
    try:
        await save_requests_db_to_file()
    except Exception:
        logging.exception("Failed to save requests DB after assigning master")

    # Уведомляем мастера
    try:
        await bot.api.messages.send(
            user_id=master_id,
            message=f"👨‍🔧 Вам назначена новая заявка {req_id}.\nПожалуйста, проверьте админ-панель и свяжитесь с клиентом при необходимости.",
            random_id=get_random_id()
        )
    except Exception as e:
        logging.error(f"Failed to notify master {master_id} about assignment of {req_id}: {e}")

    # Уведомляем клиента
    try:
        user_id = requests_db[req_id]["user_id"]
        if user_id != "admin_manual" and isinstance(user_id, int):
            master_display = master_name if master_name else f"@id{master_id}"
            await bot.api.messages.send(
                user_id=user_id,
                message=f"👨‍🔧 Ваша заявка #{req_id} назначена мастеру {master_display}. Скоро с вами свяжутся.",
                random_id=get_random_id()
            )
    except Exception as e:
        logging.error(f"Failed to notify user about master assignment for {req_id}: {e}")

    return master_id


# ========== Функция создания заявки ==========
async def create_and_save_request(uid, device_type: str, brand_model: str, problem: str, contact: str, photos: list = None, client_name: str = None) -> str:
    """Создает и сохраняет заявку. Возвращает ID заявки.
    uid: int (vk user id) или "admin_manual" если заявка создана админом для внешнего клиента.
    client_name: если указано, отображаем имя клиента в заявке.
    """
    global request_counter, requests_db
    if photos is None:
        photos = []

    request_counter += 1
    request_id = f"REQ-{request_counter:04d}"

    photos_block = ""
    if photos:
        photos_block = "\n📷 Фото:\n" + "\n".join(photos)

    if client_name:
        contact_display = contact or "Не указан"
        client_display = client_name
    else:
        contact_display = contact or "Не указан"
        client_display = f"@id{uid} (ID: {uid})" if isinstance(uid, int) else "admin_manual"

    summary = (
        f"📋 НОВАЯ ЗАЯВКА #{request_id}\n"
        f"📅 Статус: 🔴 Новая\n\n"
        f"👤 Клиент: {client_display}\n"
        f"📱 Тип устройства: {device_type}\n"
        f"🏷️ Марка и модель: {brand_model}\n"
        f"⚠️ Проблема: {problem}\n"
        f"📞 Контакт: {contact_display}\n"
        f"{photos_block}\n\n"
        f"📊 Для изменения статуса используйте кнопку 'Изменить статус' в админ-панели"
    )

    # Сохраняем в память
    requests_db[request_id] = {
        "user_id": uid,
        "status": "🔴 Новая",
        "warranty_days": None,
        "warranty_end_time": None,
        "assigned_master": None,
        "assigned_master_name": None,
        "completed_time": None,
        "created_time": time.time(),
        "reminders_sent": [],
        "data": {
            "device_type": device_type,
            "brand_model": brand_model,
            "problem": problem,
            "contact": contact,
            "contact_normalized": contact if contact else "",
            "photos": photos,
            "client_name": client_name or ""
        },
        "message_id": None
    }

    # Сохраняем на диск
    try:
        await save_requests_db_to_file()
    except Exception:
        logging.exception("Failed to save requests DB after creating request")

    # Сохраняем лог для админов
    await notify_admin(summary)

    # Планируем напоминания для админов
    try:
        schedule_reminders_for_request(request_id)
    except Exception:
        logging.exception(f"Failed to schedule reminders for new request {request_id}")

    return request_id


# ========== КНОПКИ ==========
@labeler.message(text="📝 Создать заявку")
async def create_request(message: Message):
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return
    if uid in user_silence:
        await message.answer("⏳ Бот временно недоступен. Пожалуйста, подождите администратора.", keyboard=None)
        return

    # Проверяем наличие незавершённых заявок (не "Выполненная")
    user_reqs = [rid for rid, r in requests_db.items() if isinstance(r.get("user_id"), int) and r.get("user_id") == uid and "🟢" not in r.get("status", "")]
    if user_reqs:
        # предупреждаем пользователя
        await message.answer(f"⚠️ У вас есть {len(user_reqs)} заявка(и) в статусе отличном от 'Выполненная'. Рекомендуется сначала дождаться решения или просмотреть их в разделе '📋 Мои заявки'.\n\nЕсли хотите — продолжайте создание новой заявки.", keyboard=get_main_keyboard())

    if is_admin(uid):
        admin_state[uid] = "admin_create_req"
        user_state[uid] = "admin_req_device_type"
        user_data[uid] = {}
        await message.answer("🛠️ СОЗДАНИ�� ЗАЯВКИ\n\nШаг 1️⃣: Выберите тип устройства:", keyboard=get_device_type_keyboard())
        return

    clear_user_session(uid)
    user_state[uid] = "device_type"
    user_prev_state[uid] = None
    await message.answer("Что у вас сломалось? Выберите тип устройства:", keyboard=get_device_type_keyboard())


@labeler.message(text="📞 Связь с администратором")
async def contact_admin_handler(message: Message):
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return
    if uid in user_silence:
        await message.answer("⏳ Вы уже находитесь в режиме ожидания администратора. Пожалуйста, подождите.", keyboard=None)
        return

    user_state[uid] = "confirm_admin_call"
    await message.answer(
        "💬 Чтобы уменьшить время общения с мастером, Вы можете создать заявку самостоятельно, прямо в боте.\n\nВы все равно хотите вызвать администратора?",
        keyboard=get_confirm_admin_call_keyboard()
    )


@labeler.message(text="👨‍🔧 Вызвать мастера")
async def confirm_contact_admin(message: Message):
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return
    if uid in user_silence:
        await message.answer("⏳ Вы уже находитесь в режиме ожидания администратора. Пожалуйста, подождите.", keyboard=None)
        return

    user_silence[uid] = True
    clear_user_session(uid)
    admin_state.pop(uid, None)
    admin_msg = (f"📞 ЗАПРОС СВЯЗИ С АДМИНИСТРАТОРОМ\n👤 Клиент: @id{uid} (ID: {uid})\n🔗 https://vk.com/id{uid}\nℹ️ Бот замолкает для пользователя на {SPAM_BLOCK_SECONDS // 60} мин.")
    await notify_admin(admin_msg)
    await message.answer("Окей, переводим на администратора. Бот не будет отвечать на ваши сообщения 20 минут.", keyboard=None)
    asyncio.create_task(unsilence_after_delay(uid, delay_seconds=SPAM_BLOCK_SECONDS))


@labeler.message(text="🔙 Назад")
async def back_from_admin_confirmation(message: Message):
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return

    state = user_state.get(uid)
    if state == "confirm_admin_call":
        clear_user_session(uid)
        admin_state.pop(uid, None)
        keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
        await message.answer("�� Добро пожаловать в сервисный центр!\nВы можете создать заявку на ремонт или связаться с администратором.", keyboard=keyboard)
    else:
        await handle_back_action(uid, message)


@labeler.message(text="🔄 Начать заново")
async def restart_request(message: Message):
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return
    if uid in user_silence:
        await message.answer("⏳ Бот временно недоступен. Пожалуйста, подождите администратора.", keyboard=None)
        return
    clear_user_session(uid)
    admin_state.pop(uid, None)
    user_state[uid] = "device_type"
    user_prev_state[uid] = None
    await message.answer("Начинаем заново. Что у вас сломалось? Выберите тип устройства:", keyboard=get_device_type_keyboard())


# ========== АДМИН-КНОПКИ ==========
def _format_req_short(req_id: str, req_data: dict) -> str:
    data = req_data["data"]
    user_id = req_data["user_id"]
    status = req_data["status"]
    device_type = data.get('device_type', 'Не указано')
    client_name = data.get("client_name") or ""
    client_display = client_name if client_name else (f"@id{user_id}" if isinstance(user_id, int) else "admin_manual")
    assigned = req_data.get("assigned_master")
    assigned_name = req_data.get("assigned_master_name")
    if assigned:
        if assigned_name:
            assigned_str = f" | Мастер: {assigned_name} (@id{assigned})"
        else:
            assigned_str = f" | Мастер: @id{assigned}"
    else:
        assigned_str = ""
    return f"{req_id} | {status} | {client_display} | {device_type}{assigned_str}\n"


def _build_admin_requests_keyboard(req_slice: List[str], action: Optional[str] = None) -> str:
    """
    Строит клавиатуру с кнопками для каждой заявки в req_slice для админа.
    payload: {"admin_action": action, "req_id": REQ-ID}
    """
    kb = Keyboard(one_time=False, inline=False)
    for i in range(0, len(req_slice), 2):
        r1 = req_slice[i]
        kb.add(Text(r1, payload={"admin_action": action or "view", "req_id": r1}), color=KeyboardButtonColor.POSITIVE)
        if i + 1 < len(req_slice):
            r2 = req_slice[i + 1]
            kb.add(Text(r2, payload={"admin_action": action or "view", "req_id": r2}), color=KeyboardButtonColor.POSITIVE)
        kb.row()
    # Навигация внизу
    kb.add(Text("Предыдущая"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("Следующая"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


async def _send_requests_page(admin_uid: int, req_ids: List[str], page: int, action: Optional[str] = None):
    """Формирует и отправляет страницу списка заявок администратору."""
    total = len(req_ids)
    if total == 0:
        await bot.api.messages.send(user_id=admin_uid, message="📋 Нет заявок для отображения.", keyboard=get_admin_keyboard(), random_id=get_random_id())
        return

    total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, total_pages))
    start = (page - 1) * PAGE_SIZE
    end = start + PAGE_SIZE
    slice_ids = req_ids[start:end]

    lines = [f"📋 Заявки — страница {page}/{total_pages}\n\n"]
    for rid in slice_ids:
        rq = requests_db.get(rid)
        if rq:
            lines.append(_format_req_short(rid, rq))

    nav_instructions = (
        "\nКоманды: 'Следующая' — следующая страница, 'Предыдущая' — предыдущая, нажмите кнопку с ID заявки для действия."
    )

    text = "".join(lines) + nav_instructions

    # Используем клавиатуру с кнопками заявок для админа (если action задан — payload содержит action)
    kb_json = _build_admin_requests_keyboard(slice_ids, action=action)

    await bot.api.messages.send(user_id=admin_uid, message=text, keyboard=kb_json, random_id=get_random_id())

    # Сохраним состояние пагинации в user_data (включая action)
    user_data.setdefault(admin_uid, {})['last_list'] = {
        "ids": req_ids,
        "page": page,
        "action": action
    }


# Пользовательский листинг и просмотр (для обычных пользователей)
def _build_user_requests_keyboard(req_slice: List[str]) -> str:
    """
    Строит клавиатуру с кнопками для каждой заявки в req_slice.
    Каждая кнопка имеет payload {"view_req": REQ-ID} для облегчённого просмотра.
    Кнопки: по 2 в ряд. Внизу - навигация и назад.
    """
    kb = Keyboard(one_time=False, inline=False)
    # Добавим кнопки заявок по 2 в ряд
    for i in range(0, len(req_slice), 2):
        r1 = req_slice[i]
        kb.add(Text(r1, payload={"view_req": r1}), color=KeyboardButtonColor.POSITIVE)
        if i + 1 < len(req_slice):
            r2 = req_slice[i + 1]
            kb.add(Text(r2, payload={"view_req": r2}), color=KeyboardButtonColor.POSITIVE)
        kb.row()
    # Навигация внизу
    kb.add(Text("Предыдущая"), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("Следующая"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("⬅️ Назад"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


async def _send_user_requests_page(uid: int, req_ids: List[str], page: int):
    total = len(req_ids)
    if total == 0:
        await bot.api.messages.send(user_id=uid, message="📋 У вас нет активных заявок.", keyboard=get_main_keyboard(), random_id=get_random_id())
        return

    total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, total_pages))
    start = (page - 1) * PAGE_SIZE
    end = start + PAGE_SIZE
    slice_ids = req_ids[start:end]

    lines = [f"📋 Ваши заявки — страница {page}/{total_pages}\n\n"]
    for rid in slice_ids:
        rq = requests_db.get(rid)
        if rq:
            # Отображаем кратко: ID | статус | тип устройства | (мастер)
            data = rq["data"]
            status = rq["status"]
            device_type = data.get("device_type", "Не указано")
            assigned = rq.get("assigned_master")
            assigned_name = rq.get("assigned_master_name")
            if assigned:
                if assigned_name:
                    assigned_str = f" | Мастер: {assigned_name} (@id{assigned})"
                else:
                    assigned_str = f" | Мастер: @id{assigned}"
            else:
                assigned_str = ""
            lines.append(f"{rid} | {status} | {device_type}{assigned_str}\n")

    nav_instructions = (
        "\nНажмите на кнопку с ID заявки, чтобы просмотреть её полностью, или используйте 'Следующая'/'Предыдущая' для навигации."
    )

    text = "".join(lines) + nav_instructions

    # Строим клавиатуру с кнопками заявок
    kb_json = _build_user_requests_keyboard(slice_ids)

    await bot.api.messages.send(user_id=uid, message=text, keyboard=kb_json, random_id=get_random_id())

    # Сохраним состояние пагинации в user_data
    user_data.setdefault(uid, {})['last_list'] = {
        "ids": req_ids,
        "page": page
    }


@labeler.message(text="📋 Список заявок")
async def button_list_requests(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"

    if not requests_db:
        await message.answer("📋 Список заявок пуст.", keyboard=get_admin_keyboard())
        return

    # Сортируем по ID (если нужно — можно поменять)
    req_ids = sorted(list(requests_db.keys()))
    # Показываем страницу с кнопками (по умолчанию действие 'view')
    await _send_requests_page(uid, req_ids, page=1, action="view")


@labeler.message(text="📋 Мои заявки")
async def button_my_requests(message: Message):
    """
    Листинг заявок для обычного пользователя.
    """
    if await check_and_handle_spam(message):
        return
    uid = message.from_id
    update_user_activity(uid)
    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return

    # Получаем заявки пользователя
    req_ids = [rid for rid, r in requests_db.items() if isinstance(r.get("user_id"), int) and r.get("user_id") == uid]
    req_ids = sorted(req_ids)
    await _send_user_requests_page(uid, req_ids, page=1)


@labeler.message(text="🔄 Обновить")
async def refresh_admin(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    active_count = len(requests_db)
    new_requests = len([r for r in requests_db.values() if "🔴" in r["status"]])
    in_work = len([r for r in requests_db.values() if "🟡" in r["status"]])
    on_agreement = len([r for r in requests_db.values() if "🟠" in r["status"]])
    done = len([r for r in requests_db.values() if "🟢" in r["status"]])
    warranty = len([r for r in requests_db.values() if "🔵" in r["status"]])

    await message.answer(
        f"🛠 АДМИН-ПАНЕЛЬ\n\n"
        f"📊 Статистика заявок:\n"
        f"🔴 Новых: {new_requests}\n"
        f"🟡 В работе: {in_work}\n"
        f"🟠 На согласовании: {on_agreement}\n"
        f"🟢 Выполненных: {done}\n"
        f"🔵 На гарантии: {warranty}\n"
        f"📋 Всего: {active_count}\n\n"
        f"📵 Отключенных пользователей: {len(user_disabled)}",
        keyboard=get_admin_keyboard()
    )


@labeler.message(text="📊 Изменить статус")
async def admin_change_status_start(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_change_status"

    if not requests_db:
        await message.answer("📋 Нет заявок для изменения статуса.", keyboard=get_admin_keyboard())
        return

    # Покажем список заявок с кнопками — при нажатии кнопки с payload {"admin_action":"change_status","req_id":REQ} начнётся следующий шаг
    req_ids = sorted(list(requests_db.keys()))
    await _send_requests_page(uid, req_ids, page=1, action="change_status")


@labeler.message(text="🚫 Управление доступом")
async def manage_access(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_access_menu"
    text = f"""🚫 УПРАВЛЕНИЕ ДОСТУПОМ

📊 Статистика:
• Отключенных пользователей: {len(user_disabled)}

Выберите действие:"""
    await message.answer(text, keyboard=get_access_management_keyboard())


@labeler.message(text="👤 Отключить пользователя")
async def admin_disable_user_start(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_disable_user"
    user_state[uid] = "admin_disable_user_input"
    await message.answer("Введите ID пользователя для отключения (число без пробелов):", keyboard=get_step_keyboard())


@labeler.message(text="✅ Включить пользователя")
async def admin_enable_user_start(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_enable_user"
    user_state[uid] = "admin_enable_user_input"

    if not user_disabled:
        await message.answer("✅ Нет отключенных пользователей.", keyboard=get_access_management_keyboard())
        admin_state[uid] = "admin_access_menu"
        user_state[uid] = None
        return

    text = "Список отключенных пользователей:\n\n"
    for disabled_uid in user_disabled.keys():
        text += f"• @id{disabled_uid}\n"

    text += "\nВведите ID пользователя для включения:"
    await message.answer(text, keyboard=get_step_keyboard())


@labeler.message(text="📵 Список отключенных")
async def list_disabled_users_btn(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_access_menu"

    if not user_disabled:
        await message.answer("✅ Нет отключенных пользователей.", keyboard=get_access_management_keyboard())
        return

    text = "📵 ОТКЛЮЧЕННЫЕ ПОЛЬЗОВАТЕЛИ:\n\n"
    for disabled_uid in user_disabled.keys():
        text += f"👤 @id{disabled_uid} (ID: {disabled_uid})\n"

    await message.answer(text, keyboard=get_access_management_keyboard())


@labeler.message(text="⬅️ Назад в меню")
async def back_to_admin_menu(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state.pop(uid, None)
    user_state.pop(uid, None)
    await message.answer("👋 Вернулись в админ-панель.", keyboard=get_admin_keyboard())


@labeler.message(text="🏠 На главную")
async def admin_exit_to_main(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    clear_user_session(uid)
    admin_state.pop(uid, None)
    user_state.pop(uid, None)
    await message.answer("👋 Добро пожаловать в сервисный центр!\nВы можете создать заявку на ремонт или связаться с администратором.", keyboard=get_main_keyboard())


@labeler.message(text="🗑️ Удалить заявку")
async def admin_delete_request_start(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_delete_req"
    if not requests_db:
        await message.answer("📋 Нет заявок для удаления.", keyboard=get_admin_keyboard())
        return

    # Покажем список заявок с кнопками — при нажатии кнопки с payload {"admin_action":"delete","req_id":REQ} начнётся подтверждение удаления
    req_ids = sorted(list(requests_db.keys()))
    await _send_requests_page(uid, req_ids, page=1, action="delete")


# ========== АДМИНИСТРАТОР-КОМАНДЫ ==========
@labeler.message(command="admin")
async def admin_panel(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    active_count = len(requests_db)
    await message.answer(
        f"🛠 АДМИН-ПАНЕЛЬ\n\n📊 Активных заявок: {active_count}\n📵 Отключенных пользователей: {len(user_disabled)}\n\n"
        "Используйте кнопки для управления заявками и доступом.",
        keyboard=get_admin_keyboard()
    )


@labeler.message(command="list")
async def list_requests(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    if not requests_db:
        await message.answer("📋 Список заявок пуст.", keyboard=get_admin_keyboard())
        return

    req_ids = sorted(list(requests_db.keys()))
    await _send_requests_page(uid, req_ids, page=1, action="view")


@labeler.message(command="disable")
async def disable_user(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("❌ Формат: /disable USER_ID", keyboard=get_admin_keyboard())
        return
    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом.", keyboard=get_admin_keyboard())
        return

    if user_id in ADMIN_IDS:
        await message.answer("❌ Нельзя отключить администратора.", keyboard=get_admin_keyboard())
        return

    if is_user_disabled(user_id):
        await message.answer(f"⚠️ Пользователь @id{user_id} уже отключен.", keyboard=get_admin_keyboard())
        return

    user_disabled[user_id] = True
    clear_user_session(user_id)
    admin_state.pop(user_id, None)

    try:
        await bot.api.messages.send(
            user_id=user_id,
            message="🚫 Администратор отключил для вас доступ к боту. Обратитесь в поддержку для восстановления доступа.",
            random_id=get_random_id()
        )
    except Exception as e:
        logging.error(f"Failed to notify user {user_id}: {e}")

    await message.answer(f"✅ Пользователь @id{user_id} отключен. Доступ к боту запрещен.", keyboard=get_admin_keyboard())


@labeler.message(command="enable")
async def enable_user(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("❌ Формат: /enable USER_ID", keyboard=get_admin_keyboard())
        return
    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом.", keyboard=get_admin_keyboard())
        return

    if not is_user_disabled(user_id):
        await message.answer(f"⚠️ Пользователь @id{user_id} не в списке отключенных.", keyboard=get_access_management_keyboard())
        admin_state[uid] = "admin_access_menu"
        user_state[uid] = None
        return

    user_disabled.pop(user_id, None)

    try:
        await bot.api.messages.send(
            user_id=user_id,
            message="✅ Администратор включил доступ к боту. Бот снова доступен для вас!",
            random_id=get_random_id()
        )
    except Exception as e:
        logging.error(f"Failed to notify user {user_id}: {e}")

    await message.answer(f"✅ Пользователь @id{user_id} успешно включен.", keyboard=get_admin_keyboard())


@labeler.message(command="disabled_list")
async def list_disabled_users(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_menu"
    if not user_disabled:
        await message.answer("✅ Нет отключенных пользователей.", keyboard=get_admin_keyboard())
        return
    text = "📵 ОТКЛЮЧЕННЫЕ ПОЛЬЗОВАТЕЛИ:\n\n"
    for disabled_uid in user_disabled.keys():
        text += f"👤 @id{disabled_uid} (ID: {disabled_uid})\n"
    await message.answer(text, keyboard=get_admin_keyboard())


# ========== Поиск и фильтры ==========
def _parse_search_query(q: str) -> Dict[str, str]:
    """
    Простая парсер-функция для запросов вида:
      id:REQ-0001 user:12345 status:🔴 device:телефон keyword:Samsung
    Возвращает словарь фильтров.
    """
    parts = q.strip().split()
    filters = {}
    for p in parts:
        if ":" in p:
            k, v = p.split(":", 1)
            filters[k.lower()] = v
        else:
            # Если одиночное слово — добавим как keyword
            filters.setdefault("keyword", "")
            if filters["keyword"]:
                filters["keyword"] += " " + p
            else:
                filters["keyword"] = p
    return filters


def _filter_requests(filters: Dict[str, str]) -> List[str]:
    """
    Возвращает список req_id, удовлетворяющих фильтрам.
    Поддерживает: id, user, status, device, keyword
    """
    results = []
    for req_id, req in requests_db.items():
        data = req.get("data", {})
        match = True
        # id filter
        if "id" in filters:
            if filters["id"].upper() != req_id:
                match = False
        # user filter
        if match and "user" in filters:
            try:
                uid = int(filters["user"])
                if req.get("user_id") != uid:
                    match = False
            except Exception:
                match = False
        # status filter (may be emoji or word)
        if match and "status" in filters:
            if filters["status"] not in req.get("status", "") and filters["status"].lower() not in req.get("status", "").lower():
                match = False
        # device filter (substring)
        if match and "device" in filters:
            if filters["device"].lower() not in str(data.get("device_type", "")).lower():
                match = False
        # keyword filter (search in several fields)
        if match and "keyword" in filters and filters["keyword"].strip():
            kw = filters["keyword"].lower()
            hay = " ".join([
                str(data.get("device_type", "")).lower(),
                str(data.get("brand_model", "")).lower(),
                str(data.get("problem", "")).lower(),
                str(data.get("client_name", "")).lower(),
                str(data.get("contact", "")).lower()
            ])
            if kw not in hay and kw not in req_id.lower() and kw not in req.get("status", "").lower():
                match = False
        if match:
            results.append(req_id)
    return sorted(results)


@labeler.message(text="🔎 Поиск заявок")
async def admin_search_start(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    admin_state[uid] = "admin_search"
    user_state[uid] = "admin_search_input"
    await message.answer(
        "🔎 Введите фильтр для поиска заявок.\nПримеры:\n"
        "  id:REQ-0001\n  user:12345\n  status:🔴\n  device:телефон\n  keyword:Samsung\nМожно комбинировать: status:🟡 device:телефон keyword:Samsung",
        keyboard=get_step_keyboard()
    )


@labeler.message(command="search")
async def cmd_search(message: Message):
    uid = message.from_id
    if not is_admin(uid):
        return
    q = message.text[len("/search"):].strip()
    if not q:
        await message.answer("❌ Формат: /search QUERY. Примеры: id:REQ-0001, user:12345, status:🔴, device:телефон, keyword:Samsung", keyboard=get_admin_keyboard())
        return
    filters = _parse_search_query(q)
    matched = _filter_requests(filters)
    await _send_requests_page(uid, matched, page=1, action="view")


# ========== Вспомогательные функции для удаления и смены статуса ==========
async def delete_request_by_id(uid: int, req_id: str):
    """Удаляет заявку по ID и уведомляет пользователя"""
    global requests_db
    if req_id not in requests_db:
        await bot.api.messages.send(
            user_id=uid,
            message=f"❌ Заявка {req_id} не найдена.",
            keyboard=get_admin_keyboard(),
            random_id=get_random_id()
        )
        return

    req_data = requests_db[req_id]
    user_id = req_data["user_id"]
    data = req_data["data"]

    # Отменяем таймер гарантии если есть
    if req_id in warranty_timers:
        try:
            t = warranty_timers[req_id]
            if t:
                t.cancel()
        except Exception:
            pass
        warranty_timers.pop(req_id, None)

    # Отменяем таймер удаления выполненной заявки
    if req_id in completed_delete_timers:
        try:
            t = completed_delete_timers[req_id]
            if t:
                t.cancel()
        except Exception:
            pass
        completed_delete_timers.pop(req_id, None)

    # Отменяем напоминания
    _cancel_reminders_for_request(req_id)

    # Снимаем назначение м��стера
    assigned = req_data.get("assigned_master")
    if assigned and assigned in master_assignments:
        try:
            master_assignments[assigned].discard(req_id)
        except Exception:
            pass

    del requests_db[req_id]

    # Сохраняем на диск
    try:
        await save_requests_db_to_file()
    except Exception:
        logging.exception("Failed to save requests DB after deleting request")

    client_display = data.get('client_name') or (f"@id{user_id}" if isinstance(user_id, int) else str(user_id))

    await bot.api.messages.send(
        user_id=uid,
        message=f"✅ Заявка {req_id} успешно удалена.\n👤 Клиент: {client_display}\n📱 Устройство: {data.get('device_type')}",
        keyboard=get_admin_keyboard(),
        random_id=get_random_id()
    )

    if user_id != "admin_manual" and isinstance(user_id, int):
        try:
            await bot.api.messages.send(
                user_id=user_id,
                message=f"❌ Ваша заявка #{req_id} была удалена администратором.\nУстройство: {data.get('device_type')}\nПроблема: {data.get('problem')}\n\nЕсли это ошибка, обратитесь в поддержку.",
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to notify user {user_id}: {e}")


async def change_request_status(uid: int, req_id: str, new_status: str, warranty_days: int = None):
    """Изменяет статус заявки и уведомляет пользователя"""
    global requests_db
    if req_id not in requests_db:
        await bot.api.messages.send(
            user_id=uid,
            message=f"❌ Заявка {req_id} не найдена.",
            keyboard=get_admin_keyboard(),
            random_id=get_random_id()
        )
        return

    req_data = requests_db[req_id]
    user_id = req_data["user_id"]
    old_status = req_data["status"]

    # Отменяем старый таймер если был
    if req_id in warranty_timers:
        try:
            t = warranty_timers[req_id]
            if t:
                t.cancel()
        except Exception:
            pass
        warranty_timers.pop(req_id, None)

    # Отменяем таймер удаления выполненной, если переводим в другой статус
    if req_id in completed_delete_timers and "🟢" not in new_status:
        try:
            t = completed_delete_timers[req_id]
            if t:
                t.cancel()
        except Exception:
            pass
        completed_delete_timers.pop(req_id, None)

    # Если убираем статус "Новая" — отменяем напоминания
    if "🔴" in old_status and "🔴" not in new_status:
        _cancel_reminders_for_request(req_id)

    # Обновляем статус
    requests_db[req_id]["status"] = new_status

    warranty_info = ""

    # Если статус "На гарантии", запускаем таймер
    if "🔵" in new_status and warranty_days:
        requests_db[req_id]["warranty_days"] = warranty_days
        warranty_seconds = warranty_days * 24 * 3600
        requests_db[req_id]["warranty_end_time"] = time.time() + warranty_seconds
        try:
            task = asyncio.get_event_loop().create_task(warranty_timer(req_id, remaining_seconds=warranty_seconds))
            warranty_timers[req_id] = task
        except RuntimeError:
            # loop may not be running yet
            try:
                asyncio.create_task(warranty_timer(req_id, remaining_seconds=warranty_seconds))
                warranty_timers[req_id] = None
            except Exception as e:
                logging.error(f"Failed to start warranty timer for {req_id}: {e}")
        warranty_info = f"\n⏰ Гарантия на {warranty_days} дн."
    else:
        # Сбрасываем warranty поля если убираем гарантию
        requests_db[req_id]["warranty_days"] = None
        requests_db[req_id]["warranty_end_time"] = None

    # Если переводим в "Выполненная" — пометка времени и запуск удаления через сутки
    if "🟢" in new_status:
        requests_db[req_id]["completed_time"] = time.time()
        try:
            task = asyncio.get_event_loop().create_task(delete_completed_request_after_delay(req_id, COMPLETED_RETENTION_SECONDS))
            completed_delete_timers[req_id] = task
        except RuntimeError:
            try:
                asyncio.create_task(delete_completed_request_after_delay(req_id, COMPLETED_RETENTION_SECONDS))
                completed_delete_timers[req_id] = None
            except Exception as e:
                logging.error(f"Failed to start completed-delete timer for {req_id}: {e}")

    # Автоматическое назначение мастера при переходе в "В работе"
    if "🟡" in new_status:
        assigned = requests_db[req_id].get("assigned_master")
        if not assigned:
            assigned_master = await assign_master_to_request(req_id, master_id=None)
            if assigned_master:
                # получим имя мастера для отображения
                assigned_name = requests_db[req_id].get("assigned_master_name")
                if assigned_name:
                    warranty_info += f"\n👨‍🔧 Назначен мастер: {assigned_name} (@id{assigned_master})"
                else:
                    warranty_info += f"\n👨‍🔧 Назначен мастер: @id{assigned_master}"

    # Если переводим в "Новая" — (пере)запланируем напоминания
    if "🔴" in new_status:
        try:
            # Обновим created_time, если нужно (если хотим считать от момента перевода, но обычно оставим старое).
            # Здесь считаем от существующего created_time — если его нет, установим текущее.
            if not requests_db[req_id].get("created_time"):
                requests_db[req_id]["created_time"] = time.time()
            # Планируем напоминания
            schedule_reminders_for_request(req_id)
        except Exception:
            logging.exception(f"Failed to schedule reminders after status change for {req_id}")

    # Сохраняем на диск
    try:
        await save_requests_db_to_file()
    except Exception:
        logging.exception("Failed to save requests DB after changing status")

    # Уведомляем администратора
    await bot.api.messages.send(
        user_id=uid,
        message=f"✅ Статус заявки {req_id} изменен:\n{old_status} → {new_status}{warranty_info}",
        keyboard=get_admin_keyboard(),
        random_id=get_random_id()
    )

    # Уведомляем пользователя
    if user_id != "admin_manual" and isinstance(user_id, int):
        try:
            message_text = f"📋 Статус вашей заявки #{req_id} обновлен!\n\nБыло: {old_status}\nСтало: {new_status}"

            if "🔵" in new_status:
                message_text += f"\n\n⏰ Гарантийный срок: {warranty_days} дней\n\nПо истечению срока гарантии заявка будет переведена в статус 'Выполненная'."

            # Если назначен мастер — уведомим
            assigned = requests_db[req_id].get("assigned_master")
            assigned_name = requests_db[req_id].get("assigned_master_name")
            if assigned:
                if assigned_name:
                    message_text += f"\n\n👨‍🔧 Назначен мастер: {assigned_name} (@id{assigned})"
                else:
                    message_text += f"\n\n👨‍🔧 Назначен мастер: @id{assigned}"

            await bot.api.messages.send(
                user_id=user_id,
                message=message_text,
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to notify user {user_id}: {e}")


# ========== УНИВЕРСАЛЬНЫЙ ОБРАБОТЧИК (В КОНЦЕ) ==========
@labeler.message()
async def handle_message(message: Message):
    if await check_and_handle_spam(message):
        return

    uid = message.from_id

    # Сначала пытаемся извлечь оригинальный текст из payload (если он есть)
    effective_text = (message.text or "").strip()
    payload_full = None
    payload_view_req = None
    payload_admin_action = None
    payload_admin_req = None
    if getattr(message, "payload", None):
        # payload может быть строкой JSON или уже разобранным dict
        try:
            if isinstance(message.payload, str):
                payload_obj = json.loads(message.payload)
            else:
                payload_obj = message.payload
            if isinstance(payload_obj, dict):
                if "full" in payload_obj:
                    payload_full = str(payload_obj["full"]).strip()
                elif "view_req" in payload_obj:
                    payload_view_req = str(payload_obj["view_req"]).strip().upper()
                elif "admin_action" in payload_obj:
                    payload_admin_action = str(payload_obj.get("admin_action")).strip()
                    payload_admin_req = str(payload_obj.get("req_id", "")).strip().upper()
        except Exception:
            payload_full = None
            payload_view_req = None
            payload_admin_action = None
            payload_admin_req = None

    # Если payload не дал результата, но метка была обрезана и есть в карте — восстановим
    if payload_full:
        text = payload_full
    else:
        text = effective_text
        if text in truncated_label_map:
            text = truncated_label_map[text]

    update_user_activity(uid)

    if await check_user_inactivity(uid):
        return

    if is_user_disabled(uid):
        await message.answer("🚫 Вам запрещено использовать бот. Обратитесь к администратору.", keyboard=None)
        return

    # Обработка payload-admin_action (для админских кнопок с ID заявки)
    if payload_admin_action and payload_admin_req:
        # Убедимся, что заявка существует
        req_id = payload_admin_req
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена.", keyboard=get_admin_keyboard() if is_admin(uid) else get_main_keyboard())
            return

        # Действия: view / change_status / delete
        if payload_admin_action == "view":
            req = requests_db[req_id]
            data = req.get("data", {})
            user_for_preview = req.get("user_id")
            client_name = data.get("client_name") or ""
            client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))
            assigned = req.get("assigned_master")
            assigned_name = req.get("assigned_master_name")
            if assigned:
                assigned_text = f"{assigned_name} (@id{assigned})" if assigned_name else f"@id{assigned}"
            else:
                assigned_text = "Не назначен"
            warranty_days = req.get("warranty_days")
            warranty_end = req.get("warranty_end_time")
            warranty_line = ""
            if warranty_days and warranty_end:
                try:
                    warranty_line = f"\n⏰ Гарантия: {warranty_days} дн. (до {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(warranty_end)))})"
                except Exception:
                    warranty_line = f"\n⏰ Гарантия: {warranty_days} дн."

            photos = data.get("photos", []) or []
            photos_block = ""
            if photos:
                photos_block = "\n\n📷 Фото:\n" + "\n".join(photos)

            full = (
                f"📋 ПОЛНЫЙ ПРОСМОТР ЗАЯВКИ #{req_id}\n\n"
                f"Статус: {req.get('status')}{warranty_line}\n"
                f"👤 Клиент: {client_display}\n"
                f"📱 Тип устройства: {data.get('device_type')}\n"
                f"🏷️ Марка/модель: {data.get('brand_model')}\n"
                f"⚠️ Проблема: {data.get('problem')}\n"
                f"📞 Контакт: {data.get('contact') or 'Не указан'}\n"
                f"👨‍🔧 Мастер: {assigned_text}\n"
                f"{photos_block}\n\n"
                f"ID пользователя: {user_for_preview}"
            )

            keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
            await message.answer(full, keyboard=keyboard)
            return

        if payload_admin_action == "change_status":
            if not is_admin(uid):
                return
            # Переводим админа в состояние выбора статуса для выбранной заявки
            user_data[uid] = {"change_status_req_id": req_id}
            admin_state[uid] = "admin_change_status_select"
            user_state[uid] = None
            await message.answer(f"📊 СМЕНА СТАТУСА ЗАЯВКИ\n\nID: {req_id}\nВыберите новый статус:", keyboard=get_status_keyboard())
            return

        if payload_admin_action == "delete":
            if not is_admin(uid):
                return
            req_data = requests_db[req_id]
            data = req_data["data"]
            user_for_preview = req_data["user_id"]
            client_name = data.get("client_name") or ""
            client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))

            preview = (
                f"🗑️ ВЫ УВЕРЕНЫ? УДАЛИТЬ ЗАЯВКУ:\n\n"
                f"ID: {req_id}\n"
                f"Статус: {req_data['status']}\n"
                f"👤 Клиент: {client_display}\n"
                f"📱 Устройство: {data.get('device_type')}\n"
                f"🏷️ Модель: {data.get('brand_model')}\n"
                f"⚠️ Проблема: {data.get('problem')}\n"
                f"📞 Контакт: {data.get('contact') or 'Не указан'}\n\n"
                f"Это действие нельзя отменить!"
            )

            admin_state[uid] = f"admin_delete_confirm_{req_id}"
            await message.answer(preview, keyboard=get_confirm_delete_keyboard())
            return

    # Если пришёл payload с view_req — показываем заявку (без ввода ID вручную)
    if payload_view_req:
        req_id = payload_view_req
        # Если нет такой заявки — ответим
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена.", keyboard=get_main_keyboard())
            return
        req = requests_db[req_id]
        # Проверяем права: пользователь может просматривать только свои заявки (или админ)
        owner = req.get("user_id")
        if owner != uid and not is_admin(uid):
            await message.answer("❌ У вас нет доступа к этой заявке.", keyboard=get_main_keyboard())
            return

        data = req.get("data", {})
        user_for_preview = req.get("user_id")
        client_name = data.get("client_name") or ""
        client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))
        assigned = req.get("assigned_master")
        assigned_name = req.get("assigned_master_name")
        if assigned:
            assigned_text = f"{assigned_name} (@id{assigned})" if assigned_name else f"@id{assigned}"
        else:
            assigned_text = "Не назначен"
        warranty_days = req.get("warranty_days")
        warranty_end = req.get("warranty_end_time")
        warranty_line = ""
        if warranty_days and warranty_end:
            try:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн. (до {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(warranty_end)))})"
            except Exception:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн."

        photos = data.get("photos", []) or []
        photos_block = ""
        if photos:
            photos_block = "\n\n📷 Фото:\n" + "\n".join(photos)

        full = (
            f"📋 ПОЛНЫЙ ПРОСМОТР ЗАЯВКИ #{req_id}\n\n"
            f"Статус: {req.get('status')}{warranty_line}\n"
            f"👤 Клиент: {client_display}\n"
            f"📱 Тип устройства: {data.get('device_type')}\n"
            f"🏷️ Марка/модель: {data.get('brand_model')}\n"
            f"⚠️ Проблема: {data.get('problem')}\n"
            f"📞 Контакт: {data.get('contact') or 'Не указан'}\n"
            f"👨‍🔧 Мастер: {assigned_text}\n"
            f"{photos_block}\n\n"
            f"ID пользователя: {user_for_preview}"
        )

        # Если админ — клавиатура админ-панели, иначе главное меню
        keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
        await message.answer(full, keyboard=keyboard)
        return

    # Игнорируем команды
    if text.startswith("/"):
        # Поддержка навигации по страницам: /page N тоже возможна
        parts = text.split()
        if len(parts) >= 2 and parts[0].lower() == "/page":
            try:
                pg = int(parts[1])
                last = user_data.get(uid, {}).get('last_list')
                if last:
                    if is_admin(uid):
                        await _send_requests_page(uid, last['ids'], page=pg, action=last.get('action'))
                    else:
                        await _send_user_requests_page(uid, last['ids'], page=pg)
            except Exception:
                pass
        return

    # Защита от конфликтов с кнопками — если по каким-то причинам пришёл точный текст кнопки,
    # многие handlers уже отработают через @labeler.message декораторы. Здесь мы лишь продолжаем логику состояний.

    if uid in user_silence:
        return

    if text == "⬅️ Назад":
        await handle_back_action(uid, message)
        return

    if text == "❌ Отмена":
        state = admin_state.get(uid)
        if state in ["admin_create_req", "admin_delete_req", "admin_disable_user", "admin_enable_user", "admin_change_status"]:
            clear_user_session(uid)
            admin_state[uid] = "admin_menu"
            await message.answer("❌ Действие отменено.", keyboard=get_admin_keyboard())
            return
        elif state == "admin_access_menu":
            admin_state[uid] = "admin_menu"
            await message.answer("❌ Отмена.", keyboard=get_admin_keyboard())
            return
        elif state == "admin_change_status_confirm":
            admin_state[uid] = "admin_menu"
            await message.answer("❌ Отмена.", keyboard=get_admin_keyboard())
            return

    state = user_state.get(uid)
    admin = admin_state.get(uid)

    # Если админ находится в режиме просмотра списка с пагинацией
    if admin and user_data.get(uid, {}).get('last_list'):
        last = user_data[uid]['last_list']
        txt_lower = (text or "").lower().strip()

        # Навигация по страницам (учитываем разные формы)
        if txt_lower in ("next", "следующая", "следующая страница"):
            await _send_requests_page(uid, last['ids'], page=last['page'] + 1, action=last.get('action'))
            return
        if txt_lower in ("prev", "previous", "предыдущая", "предыдущая страница"):
            await _send_requests_page(uid, last['ids'], page=last['page'] - 1, action=last.get('action'))
            return
        if txt_lower.startswith("page "):
            try:
                pg = int(txt_lower.split()[1])
                await _send_requests_page(uid, last['ids'], page=pg, action=last.get('action'))
                return
            except Exception:
                pass

        # Надёжная обработка кнопки/текста "Просмотреть заявку" (fallback)
        if ("просмотр" in txt_lower) or ("просмотреть" in txt_lower) or (text and text.strip().startswith("📄")):
            admin_state[uid] = "admin_view_req"
            user_state[uid] = None
            await message.answer("📋 Введите ID заявки для просмотра (например: REQ-0001):", keyboard=get_step_keyboard())
            return

    # Если обычный пользователь находится в режиме просмотра своего списка
    if not admin and user_data.get(uid, {}).get('last_list'):
        last = user_data[uid]['last_list']
        txt_lower = (text or "").lower().strip()
        if txt_lower in ("next", "следующая", "следующая страница"):
            await _send_user_requests_page(uid, last['ids'], page=last['page'] + 1)
            return
        if txt_lower in ("prev", "previous", "предыдущая", "предыдущая страница"):
            await _send_user_requests_page(uid, last['ids'], page=last['page'] - 1)
            return
        if txt_lower.startswith("page "):
            try:
                pg = int(txt_lower.split()[1])
                await _send_user_requests_page(uid, last['ids'], page=pg)
                return
            except Exception:
                pass
        # Теперь просмотр по кнопке handled выше via payload; оставляем ручной ввод как fallback
        if ("просмотр" in txt_lower) or ("просмотреть" in txt_lower) or (text and text.strip().startswith("📄")):
            # Переводим пользователя в режим ввода ID для просмотра своей заявки (fallback)
            user_state[uid] = "user_view_req"
            await message.answer("📋 Введите ID заявки для просмотра (например: REQ-0001):", keyboard=get_step_keyboard())
            return

    # ========== АДМИНИСТРАТОР: ОТКЛЮЧЕНИЕ ПОЛЬЗОВАТЕЛЯ ==========
    if state == "admin_disable_user_input":
        user_id_text = text.strip()
        try:
            user_id = int(user_id_text)
        except ValueError:
            await message.answer("❌ ID должен быть числом. Попробуйте еще раз:", keyboard=get_step_keyboard())
            return

        if user_id in ADMIN_IDS:
            await message.answer("❌ Нельзя отключить администратора.", keyboard=get_access_management_keyboard())
            admin_state[uid] = "admin_access_menu"
            user_state[uid] = None
            return

        if is_user_disabled(user_id):
            await message.answer(f"⚠️ Пользователь @id{user_id} уже отключен.", keyboard=get_access_management_keyboard())
            admin_state[uid] = "admin_access_menu"
            user_state[uid] = None
            return

        user_disabled[user_id] = True
        clear_user_session(user_id)
        admin_state.pop(user_id, None)

        try:
            await bot.api.messages.send(
                user_id=user_id,
                message="🚫 Администратор отключил для вас доступ к боту. Обратитесь в поддержку для восстановления доступа.",
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to notify user {user_id}: {e}")

        await message.answer(f"✅ Пользователь @id{user_id} успешно отключен.", keyboard=get_access_management_keyboard())
        admin_state[uid] = "admin_access_menu"
        user_state[uid] = None
        return

    # ========== АДМИНИСТРАТОР: ВКЛЮЧЕНИЕ ПОЛЬЗОВАТЕЛЯ ==========
    if state == "admin_enable_user_input":
        user_id_text = text.strip()
        try:
            user_id = int(user_id_text)
        except ValueError:
            await message.answer("❌ ID должен быть числом. Попробуйте еще раз:", keyboard=get_step_keyboard())
            return

        if not is_user_disabled(user_id):
            await message.answer(f"⚠️ Пользователь @id{user_id} не в списке отключенных.", keyboard=get_access_management_keyboard())
            admin_state[uid] = "admin_access_menu"
            user_state[uid] = None
            return

        user_disabled.pop(user_id, None)

        try:
            await bot.api.messages.send(
                user_id=user_id,
                message="✅ Администратор включил доступ к боту. Бот снова доступен для вас!",
                random_id=get_random_id()
            )
        except Exception as e:
            logging.error(f"Failed to notify user {user_id}: {e}")

        await message.answer(f"✅ Пользователь @id{user_id} успешно включен.", keyboard=get_access_management_keyboard())
        admin_state[uid] = "admin_access_menu"
        user_state[uid] = None
        return

    # ========== АДМИНИСТРАТОР: ПРОСМОТР ЗАЯВКИ (ручной ввод — fallback) ==========
    if admin == "admin_view_req":
        req_id = text.strip().upper()
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена. Попробуйте ещё раз или нажмите ❌ Отмена:", keyboard=get_step_keyboard())
            return

        req = requests_db[req_id]
        data = req.get("data", {})
        user_for_preview = req.get("user_id")
        client_name = data.get("client_name") or ""
        client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))
        assigned = req.get("assigned_master")
        assigned_name = req.get("assigned_master_name")
        if assigned:
            assigned_text = f"{assigned_name} (@id{assigned})" if assigned_name else f"@id{assigned}"
        else:
            assigned_text = "Не назначен"
        warranty_days = req.get("warranty_days")
        warranty_end = req.get("warranty_end_time")
        warranty_line = ""
        if warranty_days and warranty_end:
            try:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн. (до {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(warranty_end)))})"
            except Exception:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн."

        photos = data.get("photos", []) or []
        photos_block = ""
        if photos:
            photos_block = "\n\n📷 Фото:\n" + "\n".join(photos)

        full = (
            f"📋 ПОЛНЫЙ ПРОСМОТР ЗАЯВКИ #{req_id}\n\n"
            f"Статус: {req.get('status')}{warranty_line}\n"
            f"👤 Клиент: {client_display}\n"
            f"📱 Тип устройства: {data.get('device_type')}\n"
            f"🏷️ Марка/модель: {data.get('brand_model')}\n"
            f"⚠️ Проблема: {data.get('problem')}\n"
            f"📞 Контакт: {data.get('contact') or 'Не указан'}\n"
            f"👨‍🔧 Мастер: {assigned_text}\n"
            f"{photos_block}\n\n"
            f"ID пользователя: {user_for_preview}"
        )

        admin_state[uid] = "admin_menu"
        user_state[uid] = None
        await message.answer(full, keyboard=get_admin_keyboard())
        return

    # ========== АДМИНИСТРАТОР: СМЕНА СТАТУСА - ШАГ 1 (ручной ввод fallback) ==========
    if admin == "admin_change_status":
        req_id = text.strip().upper()
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена. Попробуйте еще раз:", keyboard=get_step_keyboard())
            return

        req_data = requests_db[req_id]
        data = req_data["data"]
        user_for_preview = req_data["user_id"]
        client_name = data.get("client_name") or ""
        client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))

        preview = (
            f"📊 СМЕНА СТАТУСА ЗАЯВКИ\n\n"
            f"ID: {req_id}\n"
            f"Текущий статус: {req_data['status']}\n"
            f"👤 Клиент: {client_display}\n"
            f"📱 Устройство: {data.get('device_type')}\n"
            f"🏷️ Модель: {data.get('brand_model')}\n"
            f"⚠️ Проблема: {data.get('problem')}\n\n"
            f"Выберите новый статус:"
        )

        user_data[uid] = {"change_status_req_id": req_id}
        admin_state[uid] = "admin_change_status_select"
        user_state[uid] = None
        await message.answer(preview, keyboard=get_status_keyboard())
        return

    # ========== АДМИНИСТРАТОР: СМЕНА СТАТУСА - ШАГ 2 ==========
    if admin == "admin_change_status_select":
        if text not in ["🔴 Новая", "🟡 В работе", "🟠 На согласовании", "🟢 Выполненная", "🔵 На гарантии"]:
            await message.answer("❌ Пожалуйста, выберите из предложенных вариантов.", keyboard=get_status_keyboard())
            return

        req_id = user_data.get(uid, {}).get("change_status_req_id")
        if not req_id:
            await message.answer("❌ Ошибка: заявка не найдена.", keyboard=get_admin_keyboard())
            admin_state[uid] = "admin_menu"
            user_state[uid] = None
            return

        user_data[uid]["new_status"] = text

        if "🔵" in text:
            admin_state[uid] = "admin_change_status_warranty"
            await message.answer("🔵 Вы выбрали статус 'На гарантии'.\n\nВведите срок гарантии в днях (например: 30, 90, 365):", keyboard=get_step_keyboard())
            return
        else:
            await change_request_status(uid, req_id, text)
            admin_state[uid] = "admin_menu"
            user_state[uid] = None
            return

    # ========== АДМИНИСТРАТОР: СМЕНА СТАТУСА - ШАГ 3 (Гарантия) ==========
    if admin == "admin_change_status_warranty":
        warranty_text = text.strip()
        try:
            warranty_days = int(warranty_text)
            if warranty_days <= 0:
                raise ValueError("Срок должен быть больше 0")
        except ValueError:
            await message.answer("❌ Пожалуйста, введите корректное число (больше 0):", keyboard=get_step_keyboard())
            return

        req_id = user_data.get(uid, {}).get("change_status_req_id")
        new_status = user_data.get(uid, {}).get("new_status")

        if not req_id or not new_status:
            await message.answer("❌ Ошибка: данные заявки потеряны.", keyboard=get_admin_keyboard())
            admin_state[uid] = "admin_menu"
            user_state[uid] = None
            return

        await change_request_status(uid, req_id, new_status, warranty_days)
        admin_state[uid] = "admin_menu"
        user_state[uid] = None
        return

    # ========== АДМИНИСТРАТОР: УДАЛЕНИЕ ЗАЯВКИ (ручной ввод fallback) ==========
    if admin == "admin_delete_req":
        req_id = text.strip().upper()
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена. Попробуйте еще раз или нажмите ❌ Отмена:", keyboard=get_step_keyboard())
            return

        req_data = requests_db[req_id]
        data = req_data["data"]
        user_for_preview = req_data["user_id"]
        client_name = data.get("client_name") or ""
        client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))

        preview = (
            f"🗑️ ВЫ УВЕРЕНЫ? УДАЛИТЬ ЗАЯВКУ:\n\n"
            f"ID: {req_id}\n"
            f"Статус: {req_data['status']}\n"
            f"👤 Клиент: {client_display}\n"
            f"📱 Устройство: {data.get('device_type')}\n"
            f"🏷️ Модель: {data.get('brand_model')}\n"
            f"⚠�� Проблема: {data.get('problem')}\n"
            f"📞 Контакт: {data.get('contact') or 'Не указан'}\n\n"
            f"Это действие нельзя отменить!"
        )

        admin_state[uid] = f"admin_delete_confirm_{req_id}"
        await message.answer(preview, keyboard=get_confirm_delete_keyboard())
        return

    # ========== Подтверждение удаления ==========
    if admin and admin.startswith("admin_delete_confirm_"):
        req_id = admin.replace("admin_delete_confirm_", "")

        if text == "✅ Подтвердить удаление":
            await delete_request_by_id(uid, req_id)
            admin_state[uid] = "admin_menu"
            user_state[uid] = None
        else:
            await message.answer("❌ Удаление отменено.", keyboard=get_admin_keyboard())
            admin_state[uid] = "admin_menu"
            user_state[uid] = None
        return

    # ========== АДМИНИСТРАТОР: СОЗДАНИЕ ЗАЯВКИ ПОШАГОВО ==========
    if state == "admin_req_device_type":
        allowed = ["📱 Смартфон / Телефон", "💻 Ноутбук / Компьютер", "🖨️ Принтер / МФУ", "📺 Телевизор / Монитор", "🎮 Игровая приставка", "🔄 Другое"]
        if text in allowed:
            if text == "🔄 Другое":
                user_prev_state[uid] = "admin_req_device_type"
                user_state[uid] = "admin_req_device_type_other"
                await message.answer("Введите тип устройства:", keyboard=get_contact_keyboard())
            else:
                user_data.setdefault(uid, {})["device_type"] = text
                user_prev_state[uid] = "admin_req_device_type"
                user_state[uid] = "admin_req_brand_model"
                examples = DEVICE_EXAMPLES.get(text, "")
                await message.answer(f"Шаг 2️⃣: Введите марку и модель устройства.\n\n💡 Примеры: {examples}", keyboard=get_contact_keyboard())
        else:
            await message.answer("❌ Пожалуйста, выберите из предложенных вариантов.", keyboard=get_device_type_keyboard())
        return

    if state == "admin_req_device_type_other":
        if len(text) < 2:
            await message.answer("Название слишком короткое (минимум 2 символа). Попробуйте снова:", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["device_type"] = f"🔄 Другое: {text}"
        user_prev_state[uid] = "admin_req_device_type"
        user_state[uid] = "admin_req_brand_model"
        await message.answer("Шаг 2️⃣: Введите марку и модель устройства:", keyboard=get_contact_keyboard())
        return

    if state == "admin_req_brand_model":
        if len(text) < 2:
            await message.answer("Слишком короткий ввод. Попробуйте снова:", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["brand_model"] = text
        user_prev_state[uid] = "admin_req_brand_model"
        user_state[uid] = "admin_req_problem"
        device_type = user_data.get(uid, {}).get("device_type", "")
        await message.answer("Шаг 3️⃣: Выберите тип проблемы:", keyboard=get_problem_keyboard_for(device_type))
        return

    if state == "admin_req_problem":
        device_type = user_data.get(uid, {}).get("device_type", "")
        if "смартфон" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["smartphone"]
        elif "ноутбук" in (device_type or "").lower() or "компьютер" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["computer"]
        elif "принтер" in (device_type or "").lower() or "мфу" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["printer"]
        elif "телевизор" in (device_type or "").lower() or "монитор" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["tv_monitor"]
        elif "приставка" in (device_type or "").lower() or "игровая" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["console"]
        else:
            allowed_opts = DEVICE_PROBLEMS["default"]

        if text in allowed_opts:
            if text == "🔄 Другое":
                user_data.setdefault(uid, {})["problem"] = "🔄 Другое"
                user_prev_state[uid] = "admin_req_problem"
                user_state[uid] = "admin_req_problem_other"
                await message.answer("Опишите проблему:", keyboard=get_contact_keyboard())
            else:
                user_data.setdefault(uid, {})["problem"] = text
                user_prev_state[uid] = "admin_req_problem"
                user_state[uid] = "admin_req_client_name"
                await message.answer("Шаг 4️⃣: Введите имя и фамилию клиента:", keyboard=get_contact_keyboard())
        else:
            await message.answer("❌ Пожалуйста, выберите одну из предложенных проблем или нажмите '⬅️ Назад'.", keyboard=get_problem_keyboard_for(device_type))
        return

    if state == "admin_req_problem_other":
        if len(text) < 3:
            await message.answer("Описание слишком короткое (минимум 3 символа). Попробуйте снова:", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["problem"] = f"🔄 Другое: {text}"
        user_prev_state[uid] = "admin_req_problem_other"
        user_state[uid] = "admin_req_client_name"
        await message.answer("Шаг 4️⃣: Введите имя и фамилию клиента:", keyboard=get_contact_keyboard())
        return

    if state == "admin_req_client_name":
        if len(text) < 2:
            await message.answer("Пожалуйста, введите имя и фамилию клиента (минимум 2 символа):", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["client_name"] = text.strip()
        user_prev_state[uid] = "admin_req_client_name"
        user_state[uid] = "admin_req_contact"
        await message.answer("Шаг 5️⃣: Введите контактный номер телефона (или нажмите ❌ Пропустить контакт для пропуска):", keyboard=get_contact_skip_keyboard())
        return

    if state == "admin_req_contact":
        contact = ""
        contact_normalized = ""

        if text == "❌ Пропустить контакт" or text.lower() in ["пропустить", "нет", "без номера", "skip", "no"]:
            contact = ""
            contact_normalized = ""
        else:
            res = validate_and_format_phone(text, default_region=DEFAULT_REGION)
            if res is None:
                await message.answer("❌ Неверный формат номера. Попробуйте снова или нажмите ❌ Пропустить контакт:", keyboard=get_contact_skip_keyboard())
                return
            contact = res["display"]
            contact_normalized = res["e164"]

        user_data.setdefault(uid, {})["contact"] = contact
        user_data[uid]["contact_normalized"] = contact_normalized
        user_prev_state[uid] = "admin_req_contact"
        user_state[uid] = "admin_req_confirm"

        preview = (
            f"📋 ПРЕДВАРИТЕЛЬНЫЙ ПРОСМОТР ЗАЯВКИ:\n\n"
            f"📱 Устройство: {user_data[uid].get('device_type')}\n"
            f"🏷️ Модель: {user_data[uid].get('brand_model')}\n"
            f"⚠️ Проблема: {user_data[uid].get('problem')}\n"
            f"👤 Клиент: {user_data[uid].get('client_name')}\n"
            f"📞 Контакт: {contact or 'Не указан'}\n\n"
            f"Если всё верно — подтвердите создание заявки."
        )
        await message.answer(preview, keyboard=get_confirm_creation_keyboard())
        return

    if state == "admin_req_confirm":
        if text == "✅ Подтвердить создание":
            device_type = user_data[uid].get("device_type", "Не указано")
            brand_model = user_data[uid].get("brand_model", "Не указано")
            problem = user_data[uid].get("problem", "Не указано")
            contact = user_data[uid].get("contact", "")
            client_name = user_data[uid].get("client_name", "Клиент")

            request_id = await create_and_save_request(
                uid="admin_manual",
                device_type=device_type,
                brand_model=brand_model,
                problem=problem,
                contact=contact,
                client_name=client_name
            )

            clear_user_session(uid)
            admin_state[uid] = "admin_menu"
            await message.answer(f"✅ Заявка #{request_id} успешно создана! Администраторы уведомлены.", keyboard=get_admin_keyboard())
        else:
            await message.answer("❌ Создание отменено.", keyboard=get_admin_keyboard())
            clear_user_session(uid)
            admin_state[uid] = "admin_menu"
        return

    # ========== ОБЫЧНЫЙ ПОЛЬЗОВАТЕЛЬ ==========
    if state is None:
        if text.lower() in ["начать", "привет", "старт", "start", "начало"]:
            keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
            await message.answer("👋 Добро пожаловать в сервисный центр!\nВы можете создать заявку на ремонт или связаться с администратором.", keyboard=keyboard)
        else:
            keyboard = get_admin_keyboard() if is_admin(uid) else get_main_keyboard()
            await message.answer("👋 Используйте кнопки меню для навигации.\nНажмите «Создать заявку» чтобы начать.", keyboard=keyboard)
        return

    if state == "device_type":
        allowed = ["📱 Смартфон / Телефон", "💻 Ноутбук / Компьютер", "🖨️ Принтер / МФУ", "📺 Телевизор / Монитор", "🎮 Игровая приставка", "🔄 Другое"]
        if text in allowed:
            if text == "🔄 Другое":
                user_prev_state[uid] = "device_type"
                user_state[uid] = "device_type_other"
                await message.answer("Введите, пожалуйста, тип вашего устройства (например: Электронная книга, Смарт-часы и т.п.):", keyboard=get_contact_keyboard())
            else:
                user_prev_state[uid] = "device_type"
                user_data.setdefault(uid, {})["device_type"] = text
                user_state[uid] = "brand_model"

                examples = DEVICE_EXAMPLES.get(text, "")
                prompt_msg = f"📝 Введите марку и модель устройства.\n\n💡 Примеры: {examples}\n\nℹ️ Эти данные можно найти на задней части устройства или в инструкции по эксплуатации."

                await message.answer(prompt_msg, keyboard=get_contact_keyboard())
        else:
            await message.answer("Вы ошиблись при заполнении заявки: начните заново, нажмите «назад» или «связь с администратором».", keyboard=get_error_keyboard())
        return

    if state == "device_type_other":
        if len(text) < 2:
            await message.answer("Пожалуйста, введ��те название типа устройства (минимум 2 символа) или нажмите «⬅️ Назад».", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["device_type"] = f"🔄 Другое: {text}"
        user_prev_state[uid] = "device_type"
        user_state[uid] = "brand_model"
        await message.answer("📝 Введите марку и модель устройства (например: Samsung Galaxy S23).\n\nℹ️ Эти данные можно найти на задней части устройства или в инструкции по эксплуатации.", keyboard=get_contact_keyboard())
        return

    if state == "brand_model":
        if len(text) < 2:
            await message.answer("Вы ошиблись при заполнении заявки: начните заново, нажмите «назад» или «связь с администратором».", keyboard=get_error_keyboard())
            return
        user_prev_state[uid] = "brand_model"
        user_data.setdefault(uid, {})["brand_model"] = text
        user_state[uid] = "problem"
        device_type = user_data.get(uid, {}).get("device_type", "")
        await message.answer("Что у вас не работает? Выберите проблему:", keyboard=get_problem_keyboard_for(device_type))
        return

    if state == "problem":
        device_type = user_data.get(uid, {}).get("device_type", "")
        if "смартфон" in (device_type or "").lower() or "телефон" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["smartphone"]
        elif "ноутбук" in (device_type or "").lower() or "компьютер" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["computer"]
        elif "принтер" in (device_type or "").lower() or "мфу" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["printer"]
        elif "телевизор" in (device_type or "").lower() or "монитор" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["tv_monitor"]
        elif "приставка" in (device_type or "").lower() or "игровая" in (device_type or "").lower():
            allowed_opts = DEVICE_PROBLEMS["console"]
        else:
            allowed_opts = DEVICE_PROBLEMS["default"]

        if text in allowed_opts:
            if text == "🔄 Другое":
                user_prev_state[uid] = "problem"
                user_state[uid] = "problem_other"
                user_data.setdefault(uid, {})["problem"] = "🔄 Другое"
                await message.answer("Опишите, пожалуйста, проблему своими словами (коротко):", keyboard=get_contact_keyboard())
            else:
                user_prev_state[uid] = "problem"
                user_data.setdefault(uid, {})["problem"] = text
                user_state[uid] = "contact"
                await message.answer("📞 Введите ваш контактный номер телефона для связи:", keyboard=get_contact_skip_keyboard())
        else:
            kb = get_problem_keyboard_for(device_type)
            await message.answer("❌ Пожалуйста, выберите одну из предложенных проблем или нажмите '⬅️ Назад'.", keyboard=kb)
        return

    if state == "problem_other":
        if len(text) < 3:
            await message.answer("Описание слишком короткое. Пожалуйста, опишите проблему подробнее (минимум 3 символа) или нажмите «⬅️ Назад».", keyboard=get_contact_keyboard())
            return
        user_data.setdefault(uid, {})["problem_other_text"] = text
        user_data[uid]["problem"] = f"🔄 Другое: {text}"
        user_prev_state[uid] = "problem_other"
        user_state[uid] = "contact"
        await message.answer("📞 Введите ваш контактный номер телефона для связи:", keyboard=get_contact_skip_keyboard())
        return

    if state == "contact":
        if text == "❌ Пропустить контакт" or text.lower() in ["пропустить", "нет", "без номера", "skip", "no"]:
            user_prev_state[uid] = "contact"
            user_data.setdefault(uid, {})["contact"] = ""
            user_data[uid]["contact_normalized"] = ""
            user_data[uid]["contact_provided"] = False
            user_data[uid]["photos"] = []
            user_state[uid] = "photo"
            await message.answer("📷 Можете приложить фотографии к заявке (до 10 шт.). Если не нужно — нажмите «❌ Пропустить фото».", keyboard=get_photo_keyboard())
            return

        res = validate_and_format_phone(text, default_region=DEFAULT_REGION)
        if res is None:
            await message.answer("❌ Неверный формат номера. Пожалуйста, введите корректный номер (пример: +7 916 123-45-67 или 8 (916) 1234567) или нажмите «❌ П��опустить контакт».", keyboard=get_contact_skip_keyboard())
            return

        user_prev_state[uid] = "contact"
        user_data.setdefault(uid, {})["contact"] = res["display"]
        user_data[uid]["contact_normalized"] = res["e164"]
        user_data[uid]["contact_provided"] = True
        user_data[uid]["photos"] = []
        user_state[uid] = "photo"
        await message.answer("📷 Можете приложить фотографии к заявке (до 10 шт.). Если не нужно — нажмите «❌ Пропустить фото».", keyboard=get_photo_keyboard())
        return

    if state == "photo":
        photos = user_data.setdefault(uid, {}).get("photos", [])
        if text == "❌ Пропустить фото" or text.lower() in ["нет", "без фото", "пропустить", "no", "skip"]:
            user_data[uid]["photos"] = []
        else:
            photos_added = False
            if message.attachments:
                for att in message.attachments:
                    if hasattr(att, "photo") and att.photo:
                        try:
                            max_size_photo = max(att.photo.sizes, key=lambda s: (getattr(s, "width", 0) * getattr(s, "height", 0)))
                            photo_url = getattr(max_size_photo, "url", None)
                            if photo_url:
                                photos.append(photo_url)
                                photos_added = True
                        except Exception:
                            # Попытка более устойчивого доступа
                            try:
                                for s in att.photo.sizes:
                                    if hasattr(s, "url"):
                                        photos.append(s.url)
                                        photos_added = True
                                        break
                            except Exception:
                                continue
                user_data[uid]["photos"] = photos[:10]
            if not photos_added and not photos:
                await message.answer("Пожалуйста, приложите фотографию или нажмите «❌ Пропустить фото», чтобы продолжить без фото.", keyboard=get_photo_keyboard())
                return

        data = user_data[uid]
        photos_list = data.get("photos", [])
        photos_block = ""
        if photos_list:
            photos_block = "\n📷 Фото:\n" + "\n".join(photos_list)
        preview = (
            f"📋 ПРЕДВАРИТЕЛЬНЫЙ ПРОСМОТР ВАШЕЙ ЗАЯВКИ:\n\n"
            f"📱 Устройство: {data.get('device_type')}\n"
            f"🏷️ Мо��ель: {data.get('brand_model')}\n"
            f"⚠️ Проблема: {data.get('problem')}\n"
            f"📞 Контакт: {data.get('contact') or 'Не указан'}\n"
            f"{photos_block}\n\n"
            f"Если всё верно — подтвердите создание заявки."
        )
        user_prev_state[uid] = "photo"
        user_state[uid] = "photo_confirm"
        await message.answer(preview, keyboard=get_confirm_creation_keyboard())
        return

    if state == "photo_confirm":
        if text == "✅ Подтвердить создание":
            data = user_data.get(uid, {})
            request_id = await create_and_save_request(
                uid=uid,
                device_type=data.get('device_type'),
                brand_model=data.get('brand_model'),
                problem=data.get('problem'),
                contact=data.get('contact'),
                photos=data.get("photos", [])
            )
            await message.answer(f"✅ Ваша заявка #{request_id} принята!\nСкоро с вами свяжется администратор.\nСпасибо за обращение! 🙏", keyboard=get_main_keyboard())
            clear_user_session(uid)
            return
        else:
            await message.answer("❌ Соз��ание заявки отменено. Вы вернулись в главное меню.", keyboard=get_main_keyboard())
            clear_user_session(uid)
            return

    # ========== Просмотр своей заявки пользователем (fallback ручной ввод ID) ==========
    if state == "user_view_req":
        req_id = text.strip().upper()
        if req_id not in requests_db:
            await message.answer(f"❌ Заявка {req_id} не найдена. Попробуйте ещё раз или нажмите ❌ Отмена:", keyboard=get_step_keyboard())
            return
        req = requests_db[req_id]
        # Проверяем, что заявка принадлежит пользователю либо пользователь — админ
        owner = req.get("user_id")
        if owner != uid and not is_admin(uid):
            await message.answer("❌ У вас нет доступа к этой заявке.", keyboard=get_main_keyboard())
            user_state[uid] = None
            return

        data = req.get("data", {})
        user_for_preview = req.get("user_id")
        client_name = data.get("client_name") or ""
        client_display = client_name if client_name else (f"@id{user_for_preview}" if isinstance(user_for_preview, int) else str(user_for_preview))
        assigned = req.get("assigned_master")
        assigned_name = req.get("assigned_master_name")
        if assigned:
            assigned_text = f"{assigned_name} (@id{assigned})" if assigned_name else f"@id{assigned}"
        else:
            assigned_text = "Не назначен"
        warranty_days = req.get("warranty_days")
        warranty_end = req.get("warranty_end_time")
        warranty_line = ""
        if warranty_days and warranty_end:
            try:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн. (до {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(warranty_end)))})"
            except Exception:
                warranty_line = f"\n⏰ Гарантия: {warranty_days} дн."

        photos = data.get("photos", []) or []
        photos_block = ""
        if photos:
            photos_block = "\n\n📷 Фото:\n" + "\n".join(photos)

        full = (
            f"📋 ПОЛНЫЙ ПРОСМОТР ЗАЯВКИ #{req_id}\n\n"
            f"Статус: {req.get('status')}{warranty_line}\n"
            f"👤 Клиент: {client_display}\n"
            f"📱 Тип устройства: {data.get('device_type')}\n"
            f"🏷️ Марка/модель: {data.get('brand_model')}\n"
            f"⚠️ Проблема: {data.get('problem')}\n"
            f"📞 Контакт: {data.get('contact') or 'Не указан'}\n"
            f"👨‍🔧 Мастер: {assigned_text}\n"
            f"{photos_block}\n\n"
            f"ID пользователя: {user_for_preview}"
        )

        user_state[uid] = None
        await message.answer(full, keyboard=get_main_keyboard())
        return


# ========== Команды для ручного назначения мастера ==========
@labeler.message(command="assign")
async def cmd_assign(message: Message):
    """
    /assign REQ-ID MASTER_ID
    """
    uid = message.from_id
    if not is_admin(uid):
        return
    parts = message.text.split()
    if len(parts) < 3:
        await message.answer("❌ Формат: /assign REQ-ID MASTER_ID", keyboard=get_admin_keyboard())
        return
    req_id = parts[1].strip().upper()
    try:
        master_id = int(parts[2].strip())
    except Exception:
        await message.answer("❌ MASTER_ID должен быть числом.", keyboard=get_admin_keyboard())
        return
    if req_id not in requests_db:
        await message.answer("❌ Заявка не найдена.", keyboard=get_admin_keyboard())
        return
    await assign_master_to_request(req_id, master_id)
    # Отправим подтверждение с именем мастера, если есть
    assigned_name = requests_db[req_id].get("assigned_master_name")
    if assigned_name:
        await message.answer(f"✅ Мастер {assigned_name} (@id{master_id}) назначен на {req_id}.", keyboard=get_admin_keyboard())
    else:
        await message.answer(f"✅ Мастер @id{master_id} назначен на {req_id}.", keyboard=get_admin_keyboard())


@labeler.message(command="unassign")
async def cmd_unassign(message: Message):
    """
    /unassign REQ-ID
    """
    uid = message.from_id
    if not is_admin(uid):
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("❌ Формат: /unassign REQ-ID", keyboard=get_admin_keyboard())
        return
    req_id = parts[1].strip().upper()
    if req_id not in requests_db:
        await message.answer("❌ Заявка не найдена.", keyboard=get_admin_keyboard())
        return
    assigned = requests_db[req_id].get("assigned_master")
    if assigned and assigned in master_assignments:
        try:
            master_assignments[assigned].discard(req_id)
        except Exception:
            pass
    requests_db[req_id]["assigned_master"] = None
    requests_db[req_id]["assigned_master_name"] = None
    try:
        await save_requests_db_to_file()
    except Exception:
        logging.exception("Failed to save requests DB after unassign")
    await message.answer(f"✅ Назначение для {req_id} удалено.", keyboard=get_admin_keyboard())


# ========== Запуск ==========
# Загружаем данные из файла при старте (синхронно)
load_requests_db_from_file()

bot.labeler = labeler

if __name__ == "__main__":
    logging.info("Bot started")
    logging.info(f"Admins: {ADMIN_IDS}")

    # Попытка восстановить таймеры гарантии и удаления выполненных заявок (если есть). Планируем задачу в loop перед запуском.
    try:
        loop = asyncio.get_event_loop()
        try:
            loop.create_task(restore_warranty_timers_from_db())
        except RuntimeError:
            # если loop не запущен/не доступен для create_task, попытаемся отложить через asyncio
            try:
                asyncio.create_task(restore_warranty_timers_from_db())
            except Exception as e:
                logging.error(f"Failed to schedule restoration task: {e}")
    except Exception as e:
        logging.error(f"Failed to prepare restoration: {e}")

    bot.run_forever()