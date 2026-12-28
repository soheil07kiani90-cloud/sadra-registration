"""تنظیمات بک‌اند پیش‌ثبت‌نام دبیرستان صدرا.

مقادیر از متغیرهای محیطی یا فایل backend/.env خوانده می‌شوند.
"""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BACKEND_DIR / ".env")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _env_int(name: str, default: int, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = _env(name, str(default))
    try:
        value = int(raw)
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return default
    if maximum is not None and value > maximum:
        return default
    return value


# --- Server ---
HOST = _env("HOST", "0.0.0.0")
PORT = _env_int("PORT", 8000, 1, 65535)
DATA_DIR = Path(_env("DATA_DIR", str(BACKEND_DIR / "data")))
DB_PATH = DATA_DIR / "sadra.db"
UPLOADS_DIR = DATA_DIR / "uploads"

# --- School / landing texts ---
SCHOOL_NAME = _env("SCHOOL_NAME", "دبیرستان صدرا")
SCHOOL_SUB = _env("SCHOOL_SUB", "سامانه رسمی پذیرش پایه هفتم")
YEAR_LABEL = _env("YEAR_LABEL", "سال تحصیلی ۱۴۰۵–۱۴۰۶")
HERO_TITLE = _env("HERO_TITLE", "پیش‌ثبت‌نام آزمون ورودی")
HERO_TEXT = _env(
    "HERO_TEXT",
    "والدین گرامی، برای شرکت دانش‌آموزان پایه ششم در آزمون ورودی دبیرستان صدرا، لطفاً اطلاعات فردی، "
    "سوابق تحصیلی نوبت اول و تصویر مدارک مورد نیاز را در سامانه ثبت نمایید. بلافاصله پس از تکمیل فرم، "
    "کارت ورود به جلسه صادر می‌شود.",
)
DEADLINE_TEXT = _env("DEADLINE_TEXT", "مهلت پیش‌ثبت‌نام: تا ۲۵ اردیبهشت ۱۴۰۶")
DEADLINE_NOTE = _env("DEADLINE_NOTE", "تاریخ و ساعت برگزاری آزمون متعاقباً از طریق پیام‌رسان ایتا به اطلاع می‌رسد.")
SUPPORT_PHONE = _env("SUPPORT_PHONE", "۰۳۱-۵۲۶۳۹۷۷۹")
SUPPORT_PHONE_DIGITS = _env("SUPPORT_PHONE_DIGITS", "03152639779")
SUPPORT_HOURS = _env("SUPPORT_HOURS", "۸ تا ۱۴")

# --- Exam / admit card ---
EXAM_TITLE = _env("EXAM_TITLE", "آزمون ورودی پایه هفتم — سال تحصیلی ۱۴۰۵–۱۴۰۶")
EXAM_DATE = _env("EXAM_DATE", "جمعه ۳ خرداد ۱۴۰۵")
EXAM_TIME = _env("EXAM_TIME", "۰۸:۳۰")
EXAM_LOCATION = _env("EXAM_LOCATION", "فولادشهر، محله B2، روبروی ترمینال")
CARD_NOTE = _env(
    "CARD_NOTE",
    "توجه: حضور داوطلب ۳۰ دقیقه پیش از آغاز آزمون به همراه مداد سیاه نرم و کارت شناسایی معتبر الزامی است.",
)

# --- Registration rules ---
CODE_PREFIX = _env("CODE_PREFIX", "1405")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD", "sadra-admin")
# حساب ویژه‌ی تست (بالاترین نقش): دسترسی کامل مدیریت + ثبت‌نام آزمایشی بدون اعتبارسنجی
# اگر خالی باشد این حساب غیرفعال است. رمز را در .env یا متغیر محیطی بگذارید.
OWNER_PASSWORD = _env("OWNER_PASSWORD", "")
ADMIN_TOKEN_TTL_HOURS = _env_int("ADMIN_TOKEN_TTL_HOURS", 12, 1, 24 * 30)
MAX_UPLOAD_BYTES = _env_int("MAX_UPLOAD_BYTES", 6 * 1024 * 1024, 1024, 50 * 1024 * 1024)
MAX_WEAK_SUBJECTS = 15

SUBJECT_OPTIONS = [
    "ریاضی",
    "علوم تجربی",
    "فارسی",
    "نگارش فارسی",
    "مطالعات اجتماعی",
    "هدیه‌های آسمان",
    "آموزش قرآن",
    "کار و فناوری",
    "تفکر و پژوهش",
    "تربیت‌بدنی (ورزش)",
    "هنر",
    "شایستگی‌های عمومی",
]

# --- LAN auto-discovery ---
MDNS_HOSTNAME = _env("MDNS_HOSTNAME", "sadra")
MDNS_SERVICE_TYPE = "_sadra._tcp.local."
MDNS_INSTANCE_NAME = _env("MDNS_INSTANCE_NAME", "Sadra Registration")
UDP_DISCOVERY_PORT = _env_int("UDP_DISCOVERY_PORT", 45678, 1, 65535)
UDP_DISCOVERY_MAGIC = "SADRA_DISCOVER_V1"
SERVICE_ID = "sadra-registration"
API_VERSION = 1
