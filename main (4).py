import os
import sys
import json
import socket
import datetime
import time
import tempfile
import threading
import random
import string
import requests
import telebot
import subprocess
import hashlib
import uuid
from pathlib import Path
from queue import Queue
import socks
import socket
from dataclasses import dataclass
from typing import Dict, Optional
import logging

socks.set_default_proxy(
    socks.SOCKS5,
    "62.84.168.200",  # адрес прокси
    59101,  # порт
    username="primebox",  # ваш логин
    password="abMsYBq5G2"  # ваш пароль
)
socket.socket = socks.socksocket

# ==================== КОНФИГУРАЦИЯ ====================
BOT_TOKEN = "5437935266:AAGP39DzMzi8tfOnAYDfItj5-Lgc7ftIJbk"
ADMIN_CHAT_IDS = [1909724918]
BOT_USERNAME = "JoksonBot"

VERSION = "25.3"
CODE_LIFETIME = 120  # 2 минуты
CHECK_INTERVAL = 1
AUTHORIZED_FLAG_FILE = "authorized.flag"  # Файл-флаг авторизации

# ==================== ПУТИ ====================
TEMP_DIR = os.path.join(tempfile.gettempdir(), "SessionLogger")
SESSION_FILE = os.path.join(TEMP_DIR, "current_session.json")
PHOTOS_DIR = os.path.join(TEMP_DIR, "photos")
QR_CODES_DIR = os.path.join(TEMP_DIR, "qr_codes")
LOG_FILE = os.path.join(TEMP_DIR, "service.log")
PID_FILE = os.path.join(TEMP_DIR, "service.pid")
CODES_DIR = os.path.join(TEMP_DIR, "active_codes")
VERIFY_QUEUE_DIR = os.path.join(TEMP_DIR, "verify_queue")
SESSIONS_DIR = os.path.join(TEMP_DIR, "sessions")
AUTHORIZED_FILE = os.path.join(TEMP_DIR, AUTHORIZED_FLAG_FILE)

# Создаем все папки
for dir_path in [TEMP_DIR, PHOTOS_DIR, QR_CODES_DIR, CODES_DIR, VERIFY_QUEUE_DIR, SESSIONS_DIR]:
    Path(dir_path).mkdir(parents=True, exist_ok=True)

# ==================== НАСТРОЙКА ЛОГГИРОВАНИЯ ====================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


# ==================== ФУНКЦИИ ДЛЯ РАБОТЫ С СИСТЕМОЙ ====================
def get_computer_serial():
    """Получить серийный номер компьютера через wmic"""
    try:
        # Пробуем разные кодировки
        for encoding in ['cp866', 'utf-8', 'cp1251']:
            try:
                result = subprocess.run(['wmic', 'bios', 'get', 'serialnumber'],
                                        capture_output=True, text=True, encoding=encoding, timeout=5)
                lines = result.stdout.strip().split('\n')
                if len(lines) >= 2:
                    serial = lines[1].strip()
                    if serial and serial not in ["To be filled by O.E.M.", "To be filled by O.E.M", "Default string",
                                                 "None"]:
                        logger.info(f"✅ Получен серийный номер через wmic: {serial}")
                        return serial
            except:
                continue

        # Если wmic не дал результат, пробуем через PowerShell
        try:
            result = subprocess.run(
                ['powershell', '-Command', 'Get-WmiObject win32_bios | Select-Object -ExpandProperty SerialNumber'],
                capture_output=True, text=True, encoding='utf-8', timeout=5)
            serial = result.stdout.strip()
            if serial and serial not in ["To be filled by O.E.M.", "To be filled by O.E.M", "Default string", "None"]:
                logger.info(f"✅ Получен серийный номер через PowerShell: {serial}")
                return serial
        except:
            pass

        # Если ничего не получилось, используем имя компьютера
        computer_name = socket.gethostname()
        logger.warning(f"⚠️ Не удалось получить серийный номер, использую имя компьютера: {computer_name}")
        return computer_name

    except Exception as e:
        logger.error(f"❌ Ошибка получения серийного номера: {e}")
        computer_name = socket.gethostname()
        return computer_name


def is_authorized():
    """Проверить, авторизован ли компьютер"""
    return os.path.exists(AUTHORIZED_FILE)


def mark_authorized():
    """Отметить компьютер как авторизованный"""
    try:
        with open(AUTHORIZED_FILE, 'w') as f:
            f.write(f"Authorized at: {datetime.datetime.now().isoformat()}\n")
            f.write(f"Computer: {COMPUTER_SERIAL}\n")
        logger.info(f"✅ Компьютер {COMPUTER_SERIAL} отмечен как авторизованный")
        return True
    except Exception as e:
        logger.error(f"Ошибка отметки авторизации: {e}")
        return False


def reset_authorization():
    """Сбросить авторизацию"""
    try:
        if os.path.exists(AUTHORIZED_FILE):
            os.remove(AUTHORIZED_FILE)
            logger.info(f"🔄 Авторизация сброшена для {COMPUTER_SERIAL}")
            return True
        return False
    except Exception as e:
        logger.error(f"Ошибка сброса авторизации: {e}")
        return False


# ==================== ДАТАКЛАССЫ ====================
@dataclass
class Session:
    """Информация о сессии"""
    session_id: str
    computer_serial: str
    code: str
    qr_path: str
    bot_link: str
    created_at: float
    expires_at: float
    verified: bool = False
    verified_by: Optional[int] = None
    unlock_event: Optional[threading.Event] = None

    def is_expired(self) -> bool:
        return time.time() > self.expires_at

    def to_dict(self) -> dict:
        return {
            'session_id': self.session_id,
            'computer_serial': self.computer_serial,
            'code': self.code,
            'qr_path': self.qr_path,
            'bot_link': self.bot_link,
            'created_at': self.created_at,
            'expires_at': self.expires_at,
            'verified': self.verified,
            'verified_by': self.verified_by
        }

    @classmethod
    def from_dict(cls, data: dict) -> 'Session':
        session = cls(
            session_id=data['session_id'],
            computer_serial=data['computer_serial'],
            code=data['code'],
            qr_path=data['qr_path'],
            bot_link=data['bot_link'],
            created_at=data['created_at'],
            expires_at=data['expires_at']
        )
        session.verified = data.get('verified', False)
        session.verified_by = data.get('verified_by')
        session.unlock_event = threading.Event()
        return session


# ==================== МЕНЕДЖЕР СЕССИЙ ====================
class SessionManager:
    """Управление множественными сессиями"""

    def __init__(self):
        self.sessions: Dict[str, Session] = {}
        self.lock = threading.Lock()
        self.cleanup_thread = threading.Thread(target=self._cleanup_loop, daemon=True)
        self.cleanup_thread.start()
        logger.info("SessionManager инициализирован")

    def create_session(self, computer_serial: str) -> Optional[Session]:
        """Создать новую сессию"""
        # Если компьютер уже авторизован, не создаем сессию
        if is_authorized():
            logger.info(f"Компьютер {computer_serial} уже авторизован, сессия не создается")
            return None

        with self.lock:
            # Проверяем, нет ли уже активной сессии для этого компьютера
            for session in self.sessions.values():
                if session.computer_serial == computer_serial and not session.verified and not session.is_expired():
                    logger.warning(f"Компьютер {computer_serial} уже имеет активную сессию")
                    return session  # Возвращаем существующую сессию

            # Генерируем уникальный код
            code = self._generate_unique_code()
            session_id = str(uuid.uuid4())

            # Создаем QR код
            qr_path, bot_link = self._generate_qr(computer_serial, code)
            if not qr_path:
                logger.error(f"Не удалось создать QR для {computer_serial}")
                return None

            # Создаем сессию
            session = Session(
                session_id=session_id,
                computer_serial=computer_serial,
                code=code,
                qr_path=qr_path,
                bot_link=bot_link,
                created_at=time.time(),
                expires_at=time.time() + CODE_LIFETIME,
                unlock_event=threading.Event()
            )

            self.sessions[session_id] = session
            self._save_session_to_file(session)

            # Отправляем уведомление админам
            self._notify_admins(session)

            logger.info(f"✅ Создана сессия для {computer_serial} с кодом {code}")
            logger.info(f"🔗 ССЫЛКА В QR: {bot_link}")
            return session

    def _generate_unique_code(self) -> str:
        """Сгенерировать уникальный код"""
        while True:
            code = ''.join(random.choices(string.digits, k=8))
            # Проверяем уникальность
            unique = True
            for session in self.sessions.values():
                if session.code == code:
                    unique = False
                    break
            if unique:
                return code

    def _generate_qr(self, computer_serial: str, code: str):
        """Сгенерировать QR код"""
        try:
            import qrcode
            from PIL import Image

            # ВАЖНО: используем ТОЛЬКО серийный номер, а не имя компьютера
            # Формат: https://t.me/JoksonBot?start=СЕРИЙНЫЙ_НОМЕР|КОД
            bot_link = f"https://t.me/{BOT_USERNAME}?start={computer_serial}|{code}"
            logger.info(f"🔗 СОЗДАЮ QR ДЛЯ ССЫЛКИ: {bot_link}")

            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_L,
                box_size=10,
                border=4,
            )
            qr.add_data(bot_link)
            qr.make(fit=True)

            img = qr.make_image(fill_color="black", back_color="white")

            filename = f"QR_{computer_serial}_{code}.png"
            filepath = os.path.join(QR_CODES_DIR, filename)
            img.save(filepath)

            logger.info(f"✅ QR код сохранен: {filepath}")
            return filepath, bot_link

        except Exception as e:
            logger.error(f"❌ Ошибка создания QR: {e}")
            return None, None

    def _notify_admins(self, session: Session):
        """Уведомить админов о новой сессии"""
        try:
            global bot_instance
            if bot_instance:
                for admin_id in ADMIN_CHAT_IDS:
                    try:
                        bot_instance.send_message(
                            admin_id,
                            f"🆕 <b>НОВАЯ СЕССИЯ</b>\n\n"
                            f"💻 Серийный номер: <code>{session.computer_serial}</code>\n"
                            f"🔑 Код: <code>{session.code}</code>\n"
                            f"🆔 ID: <code>{session.session_id[:8]}</code>\n"
                            f"🔗 Ссылка: {session.bot_link}",
                            parse_mode='HTML'
                        )
                    except Exception as e:
                        logger.error(f"Ошибка отправки уведомления админу: {e}")
        except Exception as e:
            logger.error(f"Ошибка уведомления админов: {e}")

    def verify_session(self, computer_serial: str, code: str, user_id: int) -> tuple[bool, Optional[Session]]:
        """Верифицировать сессию по серийному номеру и коду"""
        with self.lock:
            logger.info(f"🔍 ПРОВЕРКА: computer={computer_serial}, code={code}")

            # Ищем сессию с такими параметрами
            for session in self.sessions.values():
                if session.computer_serial == computer_serial and session.code == code:
                    if session.is_expired():
                        logger.warning(f"Сессия {session.session_id} истекла")
                        return False, None

                    if session.verified:
                        logger.warning(f"Сессия {session.session_id} уже верифицирована")
                        return False, None

                    # Верифицируем
                    session.verified = True
                    session.verified_by = user_id
                    if session.unlock_event:
                        session.unlock_event.set()

                    # Отмечаем компьютер как авторизованный
                    mark_authorized()

                    self._save_session_to_file(session)
                    logger.info(f"✅✅✅ СЕССИЯ {session.session_id} ВЕРИФИЦИРОВАНА! ✅✅✅")
                    logger.info(f"✅✅✅ КОМПЬЮТЕР {computer_serial} РАЗБЛОКИРОВАН! ✅✅✅")
                    return True, session

            logger.warning(f"❌ Не найдена сессия для {computer_serial} с кодом {code}")
            return False, None

    def get_active_sessions(self) -> list[Session]:
        """Получить все активные сессии"""
        with self.lock:
            return [s for s in self.sessions.values() if not s.verified and not s.is_expired()]

    def get_stats(self) -> dict:
        """Получить статистику"""
        with self.lock:
            active = len([s for s in self.sessions.values() if not s.verified and not s.is_expired()])
            verified = len([s for s in self.sessions.values() if s.verified])
            expired = len([s for s in self.sessions.values() if s.is_expired()])
            total = len(self.sessions)

            return {
                'active': active,
                'verified': verified,
                'expired': expired,
                'total': total,
                'sessions': [s.to_dict() for s in self.sessions.values()]
            }

    def _save_session_to_file(self, session: Session):
        """Сохранить сессию в файл"""
        try:
            session_file = os.path.join(SESSIONS_DIR, f"{session.session_id}.json")
            with open(session_file, 'w', encoding='utf-8') as f:
                json.dump(session.to_dict(), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка сохранения сессии: {e}")

    def _cleanup_loop(self):
        """Очистка устаревших сессий"""
        while True:
            time.sleep(30)  # Проверяем каждые 30 секунд
            with self.lock:
                expired = []
                for session_id, session in self.sessions.items():
                    if session.is_expired():
                        expired.append(session_id)
                        logger.info(f"🗑 Удалена истекшая сессия {session_id}")

                for session_id in expired:
                    del self.sessions[session_id]

    def load_sessions(self):
        """Загрузить сохраненные сессии"""
        try:
            for session_file in Path(SESSIONS_DIR).glob("*.json"):
                try:
                    with open(session_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    session = Session.from_dict(data)
                    self.sessions[session.session_id] = session
                    logger.info(f"📂 Загружена сессия {session.session_id}")
                except Exception as e:
                    logger.error(f"Ошибка загрузки сессии: {e}")
        except Exception as e:
            logger.error(f"Ошибка загрузки сессий: {e}")


# ==================== КАМЕРА ====================
class Camera:
    """Работа с камерой"""

    @staticmethod
    def take_photo(save_path):
        try:
            import cv2
            logger.info(f"📸 Делаем фото...")

            for camera_id in [0, 1]:
                cap = cv2.VideoCapture(camera_id, cv2.CAP_DSHOW)
                if cap.isOpened():
                    for i in range(5):
                        ret, frame = cap.read()
                        time.sleep(0.1)

                    if ret and frame is not None:
                        cv2.imwrite(save_path, frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                        cap.release()
                        logger.info(f"✅ Фото сохранено: {save_path}")
                        return True
                    cap.release()
            return False
        except Exception as e:
            logger.error(f"❌ Camera error: {e}")
            return False


# ==================== ДИСПЛЕЙ ДЛЯ КОМПЬЮТЕРА ====================
class ComputerDisplay:
    """Отображение для конкретного компьютера"""

    def __init__(self, session: Session, computer_serial: str):
        self.session = session
        self.computer_serial = computer_serial
        self.unlock_event = session.unlock_event
        self.running = True

    def show(self) -> bool:
        """Показать QR на весь экран"""
        try:
            import tkinter as tk
            from PIL import Image, ImageTk
            import webbrowser

            root = tk.Tk()
            root.title(f"АВТОРИЗАЦИЯ - {self.computer_serial}")
            root.attributes('-fullscreen', True)
            root.attributes('-topmost', True)
            root.protocol("WM_DELETE_WINDOW", lambda: None)

            # Блокируем комбинации
            root.bind('<Alt-F4>', lambda e: 'break')
            root.bind('<Control-q>', lambda e: 'break')
            root.bind('<Control-w>', lambda e: 'break')
            root.bind('<Escape>', lambda e: 'break')

            # Основной фрейм
            main_frame = tk.Frame(root, bg='#2c3e50')
            main_frame.pack(fill='both', expand=True)

            # Заголовок
            tk.Label(
                main_frame,
                text="🔐 АВТОРИЗАЦИЯ ЧЕРЕЗ TELEGRAM",
                font=('Arial', 32, 'bold'),
                bg='#2c3e50',
                fg='white',
                pady=20
            ).pack()

            # QR-код
            if self.session.qr_path and os.path.exists(self.session.qr_path):
                try:
                    pil_image = Image.open(self.session.qr_path)
                    screen_width = root.winfo_screenwidth()
                    screen_height = root.winfo_screenheight()
                    max_size = min(screen_width - 200, screen_height - 400)
                    pil_image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                    photo = ImageTk.PhotoImage(pil_image)

                    qr_container = tk.Frame(main_frame, bg='white', padx=20, pady=20)
                    qr_container.pack(pady=10)

                    qr_label = tk.Label(qr_container, image=photo, bg='white', cursor='hand2')
                    qr_label.image = photo

                    def open_link(event):
                        webbrowser.open(self.session.bot_link)

                    qr_label.bind('<Button-1>', open_link)
                    qr_label.pack()

                    tk.Label(
                        qr_container,
                        text="👆 Нажмите на QR или отсканируйте",
                        font=('Arial', 12),
                        bg='white',
                        fg='#7f8c8d'
                    ).pack(pady=5)

                except Exception as e:
                    logger.error(f"❌ Ошибка загрузки QR: {e}")

            # Информация о компьютере (серийный номер)
            info_frame = tk.Frame(main_frame, bg='#34495e', padx=30, pady=20)
            info_frame.pack(pady=10)

            tk.Label(
                info_frame,
                text=f"СЕРИЙНЫЙ НОМЕР: {self.computer_serial}",
                font=('Arial', 14, 'bold'),
                bg='#34495e',
                fg='#3498db'
            ).pack()

            # Код для ручного ввода
            code_frame = tk.Frame(main_frame, bg='#2c3e50')
            code_frame.pack(pady=20)

            tk.Label(
                code_frame,
                text="Или введите в Telegram:",
                font=('Arial', 12),
                bg='#2c3e50',
                fg='white'
            ).pack()

            # Большой код
            code_label = tk.Label(
                code_frame,
                text=self.session.code,
                font=('Courier', 48, 'bold'),
                bg='#2c3e50',
                fg='#e74c3c'
            )
            code_label.pack()

            # Команда с серийным номером
            cmd_text = f"@ {BOT_USERNAME}  /start {self.computer_serial}|{self.session.code}"
            tk.Label(
                code_frame,
                text=cmd_text,
                font=('Courier', 11),
                bg='#2c3e50',
                fg='#3498db'
            ).pack(pady=5)

            # Статус
            status_label = tk.Label(
                main_frame,
                text="⏳ ОЖИДАНИЕ АВТОРИЗАЦИИ...",
                font=('Arial', 16, 'bold'),
                bg='#2c3e50',
                fg='#f1c40f',
                pady=20
            )
            status_label.pack()

            # Таймер
            time_label = tk.Label(
                main_frame,
                text="",
                font=('Arial', 12),
                bg='#2c3e50',
                fg='#95a5a6'
            )
            time_label.pack()

            # Функция обновления таймера
            start_time = time.time()

            def update_timer():
                if self.unlock_event.is_set():
                    return
                elapsed = int(time.time() - start_time)
                remaining = max(0, CODE_LIFETIME - elapsed)
                minutes = remaining // 60
                seconds = remaining % 60
                time_label.config(text=f"⏱ Код действителен: {minutes:02d}:{seconds:02d}")

                if remaining > 0 and not self.unlock_event.is_set():
                    root.after(1000, update_timer)
                elif remaining <= 0 and not self.unlock_event.is_set():
                    status_label.config(
                        text="⏰ ВРЕМЯ ИСТЕКЛО! ОЖИДАНИЕ НОВОГО КОДА...",
                        fg='#e74c3c'
                    )

            update_timer()

            # Ожидание разблокировки
            def check_unlock():
                if self.unlock_event.is_set():
                    status_label.config(
                        text="✅ АВТОРИЗАЦИЯ ПОДТВЕРЖДЕНА!",
                        fg='#2ecc71'
                    )
                    # Делаем фото после разблокировки
                    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    photo_path = os.path.join(PHOTOS_DIR, f"UNLOCK_{self.computer_serial}_{timestamp}.jpg")
                    Camera.take_photo(photo_path)

                    root.after(2000, root.destroy)
                    return True
                else:
                    root.after(500, check_unlock)

            root.after(500, check_unlock)

            # Запуск
            root.mainloop()
            return self.unlock_event.is_set()

        except Exception as e:
            logger.error(f"❌ Ошибка отображения: {e}")
            return False


# ==================== TELEGRAM БОТ ====================
class TelegramBot:
    """Телеграм бот с поддержкой множественных сессий"""

    def __init__(self, session_manager: SessionManager):
        self.bot = telebot.TeleBot(BOT_TOKEN)
        self.session_manager = session_manager
        self._setup_handlers()
        logger.info("Telegram бот инициализирован")

    def _setup_handlers(self):
        """Настройка обработчиков"""

        @self.bot.message_handler(commands=['start'])
        def handle_start(message):
            self._handle_start(message)

        @self.bot.message_handler(commands=['help'])
        def handle_help(message):
            self._handle_help(message)

        @self.bot.message_handler(commands=['status'])
        def handle_status(message):
            self._handle_status(message)

        @self.bot.message_handler(commands=['admin'])
        def handle_admin(message):
            self._handle_admin(message)

        @self.bot.message_handler(commands=['sessions'])
        def handle_sessions(message):
            self._handle_sessions(message)

        @self.bot.message_handler(commands=['reset'])
        def handle_reset(message):
            self._handle_reset(message)

        @self.bot.callback_query_handler(func=lambda call: True)
        def handle_callback(call):
            self._handle_callback(call)

        @self.bot.message_handler(func=lambda message: True)
        def handle_all(message):
            self._handle_all(message)

    def _handle_start(self, message):
        """Обработка команды /start"""
        try:
            text = message.text.strip()
            parts = text.split()

            logger.info(f"📨 Получена команда от {message.from_user.id}: {text}")

            if len(parts) > 1:
                # Формат: /start computer_serial|code
                start_param = parts[1]

                if '|' in start_param:
                    computer_serial, code = start_param.split('|', 1)
                    logger.info(f"📌 Разобрано (через |): computer={computer_serial}, code={code}")
                else:
                    # Если нет разделителя, пробуем разобрать иначе
                    if len(parts) > 2:
                        computer_serial = parts[1]
                        code = parts[2]
                        logger.info(f"📌 Разобрано (2 части): computer={computer_serial}, code={code}")
                    else:
                        # Пытаемся определить: если строка из 8 цифр - это код
                        if start_param.isdigit() and len(start_param) == 8:
                            # Если только код, ищем сессию с таким кодом
                            logger.info(f"📌 Получен только код: {start_param}")
                            for session in self.session_manager.get_active_sessions():
                                if session.code == start_param:
                                    computer_serial = session.computer_serial
                                    code = start_param
                                    logger.info(f"📌 Найдена сессия: computer={computer_serial}, code={code}")
                                    break
                            else:
                                computer_serial = None
                                code = start_param
                        else:
                            computer_serial = start_param
                            code = None
                            logger.info(f"📌 Неверный формат: {start_param}")

                if computer_serial and code:
                    # Верифицируем сессию
                    success, session = self.session_manager.verify_session(
                        computer_serial, code, message.from_user.id
                    )

                    if success:
                        response = (
                            f"✅ <b>АВТОРИЗАЦИЯ ПОДТВЕРЖДЕНА!</b>\n\n"
                            f"💻 Серийный номер: <code>{session.computer_serial}</code>\n"
                            f"🔑 Код: <code>{session.code}</code>\n"
                            f"🆔 ID сессии: <code>{session.session_id[:8]}</code>\n\n"
                            f"🟢 Компьютер разблокирован и больше не будет блокироваться до перезагрузки!"
                        )
                        self.bot.reply_to(message, response, parse_mode='HTML')

                        # Уведомляем админов
                        for admin_id in ADMIN_CHAT_IDS:
                            if admin_id != message.chat.id:
                                try:
                                    self.bot.send_message(
                                        admin_id,
                                        f"🔔 <b>УСПЕШНАЯ АВТОРИЗАЦИЯ</b>\n"
                                        f"👤 {message.from_user.first_name} (@{message.from_user.username})\n"
                                        f"💻 {session.computer_serial}\n"
                                        f"🔑 {session.code}\n"
                                        f"✅ Компьютер разблокирован",
                                        parse_mode='HTML'
                                    )
                                except:
                                    pass
                    else:
                        response = (
                            f"❌ <b>ОШИБКА АВТОРИЗАЦИИ</b>\n\n"
                            f"💻 Серийный номер: <code>{computer_serial}</code>\n"
                            f"🔑 Код: <code>{code}</code>\n"
                            f"⚠️ Причина: Неверный код или компьютер\n\n"
                            f"🔄 Проверьте данные и попробуйте снова"
                        )
                        self.bot.reply_to(message, response, parse_mode='HTML')
                else:
                    response = (
                        f"❌ <b>НЕВЕРНЫЙ ФОРМАТ</b>\n\n"
                        f"Используйте:\n"
                        f"<code>/start СЕРИЙНЫЙ_НОМЕР|КОД</code>\n"
                        f"или отсканируйте QR-код\n\n"
                        f"Пример: <code>/start {COMPUTER_SERIAL}|12345678</code>"
                    )
                    self.bot.reply_to(message, response, parse_mode='HTML')
            else:
                # Просто /start без параметров
                markup = telebot.types.InlineKeyboardMarkup()
                markup.add(
                    telebot.types.InlineKeyboardButton("📊 Статус", callback_data="status"),
                    telebot.types.InlineKeyboardButton("❓ Помощь", callback_data="help")
                )

                response = (
                    f"👋 <b>Добро пожаловать!</b>\n\n"
                    f"Этот бот используется для авторизации на компьютерах.\n\n"
                    f"📱 <b>Чтобы разблокировать компьютер:</b>\n"
                    f"1️⃣ Отсканируйте QR-код на экране\n"
                    f"2️⃣ Или отправьте: /start СЕРИЙНЫЙ_НОМЕР|КОД\n\n"
                    f"🤖 Бот: @{BOT_USERNAME}"
                )
                self.bot.reply_to(message, response, parse_mode='HTML', reply_markup=markup)

        except Exception as e:
            logger.error(f"Ошибка в handle_start: {e}")
            self.bot.reply_to(message, f"❌ Ошибка: {str(e)}")

    def _handle_help(self, message):
        """Справка"""
        help_text = (
            "📚 <b>ПОМОЩЬ</b>\n\n"
            "<b>Команды:</b>\n"
            "/start - Начать работу\n"
            "/help - Эта справка\n"
            "/status - Статус системы\n"
            "/sessions - Активные сессии (админ)\n"
            "/reset - Сброс авторизации (админ)\n\n"
            "<b>Авторизация:</b>\n"
            "• Отсканируйте QR-код на компьютере\n"
            "• Или отправьте: /start СЕРИЙНЫЙ_НОМЕР|КОД\n\n"
            f"<b>Ваш серийный номер:</b> <code>{COMPUTER_SERIAL}</code>\n\n"
            "<b>Время жизни кода:</b> 2 минуты\n"
            "<b>После авторизации:</b> Компьютер разблокируется и больше не будет блокироваться до перезагрузки"
        )
        self.bot.reply_to(message, help_text, parse_mode='HTML')

    def _handle_status(self, message):
        """Статус системы"""
        global COMPUTER_SERIAL
        stats = self.session_manager.get_stats()

        auth_status = "✅ АВТОРИЗОВАН" if is_authorized() else "❌ НЕ АВТОРИЗОВАН"

        status_text = (
            "📊 <b>СТАТУС СИСТЕМЫ</b>\n\n"
            f"🤖 Бот: <b>АКТИВЕН</b>\n"
            f"🆔 @{self.bot.get_me().username}\n"
            f"💻 Серийный номер: <code>{COMPUTER_SERIAL}</code>\n"
            f"🔐 Статус: {auth_status}\n"
            f"📈 <b>Статистика сессий:</b>\n"
            f"🟢 Активных: {stats['active']}\n"
            f"✅ Верифицировано: {stats['verified']}\n"
            f"⏰ Истекло: {stats['expired']}\n"
            f"📁 Всего: {stats['total']}\n"
            f"⏰ {time.strftime('%H:%M:%S %d.%m.%Y')}"
        )
        self.bot.reply_to(message, status_text, parse_mode='HTML')

    def _handle_admin(self, message):
        """Админ-команды"""
        if message.chat.id not in ADMIN_CHAT_IDS:
            self.bot.reply_to(message, "⛔ Доступ запрещен")
            return

        parts = message.text.split()
        if len(parts) < 2:
            self.bot.reply_to(
                message,
                "📋 <b>Админ команды:</b>\n\n"
                "/admin stats - Подробная статистика\n"
                "/admin sessions - Список сессий\n"
                "/reset - Сброс авторизации текущего компьютера",
                parse_mode='HTML'
            )
            return

        command = parts[1].lower()

        if command == "stats":
            stats = self.session_manager.get_stats()
            response = (
                f"📊 <b>ПОДРОБНАЯ СТАТИСТИКА</b>\n\n"
                f"🟢 Активных: {stats['active']}\n"
                f"✅ Верифицировано: {stats['verified']}\n"
                f"⏰ Истекло: {stats['expired']}\n"
                f"📁 Всего сессий: {stats['total']}\n\n"
                f"<b>Активные сессии:</b>\n"
            )
            for session in stats['sessions']:
                if not session.get('verified') and session.get('expires_at', 0) > time.time():
                    remaining = int(session['expires_at'] - time.time())
                    response += f"• {session['computer_serial']} - {session['code']} ({remaining}с)\n"

            self.bot.reply_to(message, response, parse_mode='HTML')

        elif command == "sessions":
            stats = self.session_manager.get_stats()
            if stats['active'] == 0:
                response = "📭 Нет активных сессий"
            else:
                response = "📋 <b>АКТИВНЫЕ СЕССИИ</b>\n\n"
                for session in stats['sessions']:
                    if not session.get('verified') and session.get('expires_at', 0) > time.time():
                        remaining = int(session['expires_at'] - time.time())
                        response += (
                            f"<b>💻 {session['computer_serial']}</b>\n"
                            f"🔑 Код: {session['code']}\n"
                            f"⏱ Осталось: {remaining}с\n"
                            f"🆔 ID: {session['session_id'][:8]}\n\n"
                        )
            self.bot.reply_to(message, response, parse_mode='HTML')

    def _handle_sessions(self, message):
        """Показать активные сессии"""
        if message.chat.id not in ADMIN_CHAT_IDS:
            self.bot.reply_to(message, "⛔ Доступ запрещен")
            return

        stats = self.session_manager.get_stats()
        if stats['active'] == 0:
            response = "📭 Нет активных сессий"
        else:
            response = "📋 <b>АКТИВНЫЕ СЕССИИ</b>\n\n"
            for session in stats['sessions']:
                if not session.get('verified') and session.get('expires_at', 0) > time.time():
                    remaining = int(session['expires_at'] - time.time())
                    response += (
                        f"<b>💻 {session['computer_serial']}</b>\n"
                        f"🔑 Код: {session['code']}\n"
                        f"⏱ Осталось: {remaining}с\n"
                        f"🔗 <code>https://t.me/{BOT_USERNAME}?start={session['computer_serial']}|{session['code']}</code>\n\n"
                    )
        self.bot.reply_to(message, response, parse_mode='HTML')

    def _handle_reset(self, message):
        """Сброс авторизации"""
        if message.chat.id not in ADMIN_CHAT_IDS:
            self.bot.reply_to(message, "⛔ Доступ запрещен")
            return

        try:
            if reset_authorization():
                response = "✅ Авторизация сброшена. Компьютер будет заблокирован при следующем запуске."
                logger.info(f"Админ {message.from_user.id} сбросил авторизацию")
            else:
                response = "ℹ️ Авторизация не была установлена"

            self.bot.reply_to(message, response, parse_mode='HTML')
        except Exception as e:
            self.bot.reply_to(message, f"❌ Ошибка: {e}")

    def _handle_callback(self, call):
        """Обработка кнопок"""
        if call.data == "help":
            self.bot.answer_callback_query(call.id, "Открываю справку...")
            self._handle_help(call.message)
        elif call.data == "status":
            self.bot.answer_callback_query(call.id, "Загружаю статус...")
            self._handle_status(call.message)

    def _handle_all(self, message):
        """Обработка всех сообщений"""
        text = message.text.strip()
        # Если прислали просто код, ищем сессию
        if text.isdigit() and len(text) == 8:
            for session in self.session_manager.get_active_sessions():
                if session.code == text:
                    # Создаем ссылку для авто-разблокировки
                    message.text = f"/start {session.computer_serial}|{session.code}"
                    self._handle_start(message)
                    return

        self.bot.reply_to(message, "❓ Используйте /help для справки")

    def run(self):
        """Запуск бота"""
        try:
            logger.info("Telegram бот запущен")
            self.bot.infinity_polling()
        except Exception as e:
            logger.error(f"Ошибка бота: {e}")


# ==================== ОСНОВНАЯ СЛУЖБА ====================
class SessionService:
    """Основная служба"""

    def __init__(self):
        global COMPUTER_SERIAL
        self.computer_serial = COMPUTER_SERIAL
        self.running = True
        self.session_manager = SessionManager()
        self.bot = TelegramBot(self.session_manager)
        self.current_display_thread = None
        self.current_session = None

        # Сохраняем глобальную ссылку на бота для уведомлений
        global bot_instance
        bot_instance = self.bot.bot

        # Загружаем сохраненные сессии
        self.session_manager.load_sessions()

        logger.info(f"Служба инициализирована для компьютера с серийным номером: {self.computer_serial}")

    def run(self):
        """Запуск службы"""
        try:
            # Сохраняем PID
            with open(PID_FILE, 'w') as f:
                f.write(str(os.getpid()))

            # Запускаем бота в отдельном потоке
            bot_thread = threading.Thread(target=self.bot.run, daemon=True)
            bot_thread.start()

            logger.info("🚀 Служба запущена")

            # Проверяем, авторизован ли компьютер
            if is_authorized():
                logger.info(f"✅ Компьютер {self.computer_serial} УЖЕ АВТОРИЗОВАН")
                logger.info(f"🔓 Режим ожидания - компьютер разблокирован")
                logger.info(f"💡 Для сброса авторизации используйте команду /reset в боте")

                # Если авторизован, просто ждем в фоне
                while self.running:
                    time.sleep(10)
                    # Периодически проверяем, не был ли сброшен флаг
                    if not is_authorized():
                        logger.info("🔄 Авторизация сброшена, перезапускаем блокировку...")
                        # Выходим из цикла, чтобы начать блокировку
                        break
            else:
                logger.info(f"🔒 Компьютер {self.computer_serial} НЕ АВТОРИЗОВАН")
                logger.info(f"📱 Запускаем блокировку и ожидаем авторизацию...")

                # Основной цикл блокировки
                while self.running and not is_authorized():
                    # Создаем и показываем сессию
                    self.create_and_show_session()

                    # Ждем разблокировки или истечения времени
                    timeout = CODE_LIFETIME + 10
                    wait_time = 0
                    while wait_time < timeout and not is_authorized() and self.running:
                        time.sleep(1)
                        wait_time += 1

                    # Если после ожидания все еще не авторизованы, создаем новую сессию
                    if not is_authorized() and self.running:
                        logger.info("🔄 Время истекло, создаем новую сессию...")
                        # Закрываем старый дисплей
                        if self.current_display_thread and self.current_display_thread.is_alive():
                            # Дисплей закроется сам при создании нового
                            pass

                if is_authorized():
                    logger.info(f"✅✅✅ КОМПЬЮТЕР {self.computer_serial} УСПЕШНО АВТОРИЗОВАН! ✅✅✅")
                    logger.info(f"🔓 КОМПЬЮТЕР РАЗБЛОКИРОВАН И БОЛЬШЕ НЕ БУДЕТ БЛОКИРОВАТЬСЯ ДО ПЕРЕЗАГРУЗКИ!")

                    # Уведомляем админов об успешной авторизации
                    try:
                        for admin_id in ADMIN_CHAT_IDS:
                            bot_instance.send_message(
                                admin_id,
                                f"✅ <b>КОМПЬЮТЕР РАЗБЛОКИРОВАН</b>\n\n"
                                f"💻 Серийный номер: <code>{self.computer_serial}</code>\n"
                                f"🔓 Компьютер разблокирован и больше не будет блокироваться до перезагрузки",
                                parse_mode='HTML'
                            )
                    except:
                        pass

                    # Ждем в фоне, проверяя, не был ли сброшен флаг
                    while self.running:
                        time.sleep(10)
                        if not is_authorized():
                            logger.info("🔄 Авторизация сброшена, перезапускаем блокировку...")
                            # Перезапускаем цикл блокировки
                            continue

        except KeyboardInterrupt:
            logger.info("👋 Получен сигнал завершения")
        except Exception as e:
            logger.error(f"❌ Ошибка в службе: {e}")
        finally:
            if os.path.exists(PID_FILE):
                os.remove(PID_FILE)

    def create_and_show_session(self):
        """Создать и показать сессию"""
        try:
            # Создаем сессию
            session = self.session_manager.create_session(self.computer_serial)

            if not session:
                logger.error("❌ Не удалось создать сессию")
                return False

            self.current_session = session

            # Создаем и запускаем дисплей
            display = ComputerDisplay(session, self.computer_serial)

            # Запускаем в отдельном потоке
            self.current_display_thread = threading.Thread(
                target=display.show,
                name=f"Display_{self.computer_serial}",
                daemon=True
            )
            self.current_display_thread.start()

            logger.info(f"✅ Сессия создана и дисплей запущен для {self.computer_serial}")
            return True

        except Exception as e:
            logger.error(f"❌ Ошибка создания сессии: {e}")
            return False


# ==================== ТОЧКА ВХОДА ====================
bot_instance = None  # Глобальная переменная для доступа к боту
COMPUTER_SERIAL = get_computer_serial()  # Получаем серийный номер при запуске


def main():
    """Главная функция"""

    print("=" * 70)
    print(f"🚀 SESSION BOT ALL-IN-ONE v{VERSION}")
    print("=" * 70)
    print(f"💻 СЕРИЙНЫЙ НОМЕР: {COMPUTER_SERIAL}")
    print(f"🤖 Бот: @{BOT_USERNAME}")
    print(f"📁 Папка: {TEMP_DIR}")
    print("=" * 70)
    print("✨ Поддержка множественных сессий")
    print("✨ Идентификация ПО СЕРИЙНОМУ НОМЕРУ")
    print("✨ Проверка по серийному номеру и коду")
    print("✨ Автоматическая блокировка при запуске")
    print("✨ После авторизации - больше не блокируется до перезагрузки")
    print("=" * 70)

    # Проверяем статус авторизации
    if is_authorized():
        print("✅ КОМПЬЮТЕР УЖЕ АВТОРИЗОВАН!")
        print("🔓 Режим ожидания - компьютер разблокирован")
        print("💡 Для сброса авторизации используйте команду /reset в боте")
    else:
        print("🔒 КОМПЬЮТЕР НЕ АВТОРИЗОВАН")
        print("📱 Отсканируйте QR-код или введите код для разблокировки")
        print(f"🔗 Формат ссылки: https://t.me/{BOT_USERNAME}?start={COMPUTER_SERIAL}|XXXXXX")

    print("=" * 70)

    # Проверяем не запущен ли уже
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, 'r') as f:
                old_pid = int(f.read().strip())
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x100000, False, old_pid)
            if handle:
                kernel32.CloseHandle(handle)
                print("⚠️ Программа уже запущена!")
                sys.exit(0)
        except:
            pass

    # Запускаем службу
    service = SessionService()

    try:
        service.run()
    except KeyboardInterrupt:
        print("\n👋 Завершение работы...")
        sys.exit(0)


if __name__ == "__main__":
    main()