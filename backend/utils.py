"""ابزارهای پاک‌سازی ورودی، اعتبارسنجی و تاریخ شمسی."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_TRANS = str.maketrans(PERSIAN_DIGITS + ARABIC_DIGITS, "0123456789" * 2)

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def to_ascii_digits(value: str) -> str:
    return (value or "").translate(_DIGIT_TRANS)


def clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def normalize_national_id(value: str | None) -> str:
    text = to_ascii_digits(clean_text(value))
    return re.sub(r"[\s\-–—]", "", text)


def is_valid_national_id(code: str) -> bool:
    """کد ملی ۱۰ رقمی ایران: رقم آخر با الگوریتم استاندارد چک می‌شود."""
    if not re.fullmatch(r"\d{10}", code):
        return False
    if len(set(code)) == 1:
        return False
    total = sum(int(code[i]) * (10 - i) for i in range(9))
    remainder = total % 11
    check = remainder if remainder < 2 else 11 - remainder
    return int(code[9]) == check


def normalize_phone(value: str | None) -> str:
    text = to_ascii_digits(clean_text(value))
    text = re.sub(r"[^\d+]", "", text)
    if text.startswith("+98"):
        text = "0" + text[3:]
    elif text.startswith("0098"):
        text = "0" + text[4:]
    elif text.startswith("98") and len(text) == 12:
        text = "0" + text[2:]
    return text


def is_valid_phone(phone: str) -> bool:
    # موبایل یا تلفن ثابت ایران: ۱۱ رقم و شروع با ۰
    return bool(re.fullmatch(r"0\d{10}", phone))


def is_valid_mobile(phone: str) -> bool:
    return bool(re.fullmatch(r"09\d{9}", phone))


def normalize_tracking_code(value: str | None) -> str:
    text = to_ascii_digits(clean_text(value))
    text = re.sub(r"[\s_–—]", "-", text)
    match = re.fullmatch(r"(\d{4})-?(\d{5})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
    return text


def parse_weak_subjects(raw: str | None) -> list[str]:
    """پذیرش آرایه JSON، رشته‌ی جداشده با ویرگول فارسی/انگلیسی، یا خالی."""
    if raw is None:
        return []
    text = raw.strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        items = data if isinstance(data, list) else [text]
    else:
        items = re.split(r"[,،\n]", text)
    result: list[str] = []
    for item in items:
        subject = clean_text(str(item))
        if subject and subject not in result:
            result.append(subject[:60])
    return result


def sniff_image(data: bytes) -> tuple[str | None, str | None]:
    """تشخیص فرمت عکس از روی امضای بایت‌ها (به Content-Type کلاینت اعتماد نمی‌کنیم)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None, None


# --- Jalali date (jalaali algorithm) ---

def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_days_in_month = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy - 1600
    gm2 = gm - 1
    gd2 = gd - 1
    g_day_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    g_day_no += g_days_in_month[gm2] + gd2
    if gm > 2 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        g_day_no += 1
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    if j_day_no < 186:
        jm = 1 + j_day_no // 31
        jd = 1 + j_day_no % 31
    else:
        jm = 7 + (j_day_no - 186) // 30
        jd = 1 + (j_day_no - 186) % 30
    return jy, jm, jd


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def jalali_from_iso(iso_text: str) -> str:
    """ISO UTC را به زمان تهران و تاریخ شمسی «۱۴۰۵/۱۰/۰۵ ۲۳:۴۵» (با ارقام لاتین) تبدیل می‌کند."""
    dt = datetime.fromisoformat(iso_text.replace("Z", "+00:00")).astimezone(TEHRAN_TZ)
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d} {dt.hour:02d}:{dt.minute:02d}"


def jalali_stamp_now() -> str:
    dt = datetime.now(timezone.utc).astimezone(TEHRAN_TZ)
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}{jm:02d}{jd:02d}"
