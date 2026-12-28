# بک‌اند پیش‌ثبت‌نام دبیرستان صدرا (Python)

FastAPI + SQLite. بدون سرور دیتابیس جدا؛ عکس‌ها در پوشه‌ی `data/uploads` و بقیه‌ی اطلاعات در `data/sadra.db` ذخیره می‌شود.

## اجرا

```bash
cd backend
pip install -r requirements.txt
python run.py
```

سرور روی `0.0.0.0:8000` بالا می‌آید و همه‌ی دستگاه‌های همان Wi‑Fi/هات‌اسپات می‌توانند با `http://<LAN-IP>:8000` به آن وصل شوند. IP در زمان اجرا چاپ می‌شود. مستندات تعاملی: `http://127.0.0.1:8000/docs`.

- رمز پیش‌فرض پنل مدیر: `sadra-admin`. برای استفاده‌ی واقعی `ADMIN_PASSWORD` را در `backend/.env` (نمونه: `.env.example`) عوض کنید.
- روی ویندوز، بار اول به پایتون اجازه‌ی دسترسی به شبکه (Private) بدهید یا پورت‌های TCP 8000 و UDP 45678 را در فایروال باز کنید.
- هر دو دستگاه باید در یک شبکه باشند و Client Isolation (جداسازی کلاینت‌ها در Wi‑Fi) خاموش باشد.

## پیدا کردن خودکار سرور (برای اپ کاتلین)

اپ نباید IP دستی بخواهد؛ دو راه هم‌زمان فعال است:

1. **mDNS / DNS-SD** (اولویت اول)
   - سرویس: `_sadra._tcp` (کامل: `_sadra._tcp.local.`)
   - نام نمونه: `Sadra Registration`
   - میزبان: `sadra.local` و پورت `8000`
   - TXT: `path=/api`, `ver=1`, `service=sadra-registration`
   - در اندروید با `NsdManager.discoverServices("_sadra._tcp", ...)` و بعد `resolveService` بگیرید؛ `host` و `port` را بردارید.
2. **UDP broadcast** (جایگزین مطمئن اگر mDNS در شبکه بسته بود)
   - به پورت UDP `45678` بسته‌ی `SADRA_DISCOVER_V1` را broadcast کنید (مثلاً به `255.255.255.255` یا broadcast ساب‌نت).
   - سرور از همان آدرسی که بسته آمده پاسخ JSON می‌دهد:
     `{"service":"sadra-registration","version":1,"name":"دبیرستان صدرا","port":8000,"path":"/api","mdns":"_sadra._tcp.local."}`
   - IP سرور = آدرس فرستنده‌ی پاسخ؛ پورت = مقدار `port` در پاسخ.
3. **شبیه‌ساز اندروید**: چون شبیه‌ساز در شبکه‌ی جدا است، `adb reverse tcp:8000 tcp:8000` بزنید و از `http://127.0.0.1:8000` استفاده کنید (همچنان بدون IP دستی).

پس از پیدا شدن سرور: `GET /api/health` (و بعد `GET /api/config`) را صدا بزنید.

## API

| متد | مسیر | احراز هویت | توضیح |
|---|---|---|---|
| GET | `/` | — | معرفی سرویس |
| GET | `/api/health` | — | سلامت سرویس + IPهای شبکه |
| GET | `/api/config` | — | متن‌ها، اطلاعات مدرسه/آزمون، دروس، محدودیت عکس |
| POST | `/api/registrations` | — | ثبت‌نام (multipart) → کارت ورود به جلسه + کد پیگیری |
| GET | `/api/track/{code}` | — | دریافت کارت با کد پیگیری (ارقام فارسی هم قبول است) |
| GET | `/api/track/{code}/photo` | — | عکس دانش‌آموز برای کارت |
| POST | `/api/admin/login` | — | `{"password":"..."}` → توکن Bearer |
| POST | `/api/admin/logout` | Bearer | خروج |
| GET | `/api/admin/registrations?q=&limit=&offset=` | Bearer | فهرست ثبت‌نام‌ها + جستجو |
| GET | `/api/admin/registrations/{id}` | Bearer | جزئیات کامل + آدرس عکس‌ها |
| GET | `/api/admin/registrations/{id}/photo` | Bearer یا `?token=` | عکس دانش‌آموز |
| GET | `/api/admin/registrations/{id}/report-card` | Bearer یا `?token=` | عکس کارنامه |
| GET | `/api/admin/export.csv` | Bearer یا `?token=` | خروجی CSV با BOM (قابل باز شدن در اکسل) |

### فیلدهای ثبت‌نام (`POST /api/registrations`, `multipart/form-data`)

| فیلد | اجباری | توضیح |
|---|---|---|
| `student_name` | ✓ | نام و نام خانوادگی دانش‌آموز |
| `national_id` | ✓ | کد ملی ۱۰ رقمی معتبر (ارقام فارسی هم قبول است) |
| `father_name` | ✓ | نام پدر |
| `mother_name` | ✓ | نام و نام خانوادگی مادر |
| `father_phone` | ✓ | ۱۱ رقم، شروع با ۰ (مثل `09123456789`) |
| `mother_phone` | ✓ | ۱۱ رقم، شروع با ۰ |
| `eitaa_phone` | ✓ | موبایل ۱۱ رقمی، شروع با `09` |
| `address` | ✓ | آدرس کامل |
| `primary_school` | ✓ | نام مدرسه‌ی دوره ششم |
| `weak_subjects` | — | آرایه JSON مثل `["ریاضی","علوم تجربی"]` یا رشته‌ی جداشده با `،` |
| `student_photo` | ✓ | عکس دانش‌آموز، JPG/PNG/WebP، حداکثر ۶ مگابایت |
| `report_card` | ✓ | عکس کارنامه نوبت اول، JPG/PNG/WebP، حداکثر ۶ مگابایت |

پاسخ موفق (`201`):

```json
{
  "registration": {
    "tracking_code": "1405-84927",
    "candidate_no": "0001",
    "student_name": "امیرحسین رضایی",
    "father_name": "محمدرضا",
    "national_id": "0023456789",
    "student_photo_url": "/api/track/1405-84927/photo",
    "created_at": "2026-12-27T20:30:00Z",
    "created_at_persian": "1405/10/06 00:00"
  },
  "school": {"name": "دبیرستان صدرا", "sub": "...", "year_label": "سال تحصیلی ۱۴۰۵–۱۴۰۶"},
  "exam": {"title": "...", "date": "...", "time": "...", "location": "...", "note": "..."}
}
```

پاسخ خطا همیشه `{"detail": "پیام فارسی", "code": "..."}` است؛ برای خطای اعتبارسنجی `errors` هم می‌آید (کلید = نام فیلد):

- `422` `validation_error` — یکی از فیلدها/عکس‌ها مشکل دارد
- `409` `duplicate_national_id` — این کد ملی قبلاً ثبت شده است
- `404` `not_found` — کد پیگیری یا داوطلب پیدا نشد
- `401` `invalid_password` / `unauthorized` / `session_expired`
- `429` `too_many_attempts` — تلاش ناموفق زیاد برای ورود مدیر

نکته: تاریخ‌های نمایشی (`created_at_persian`) با ارقام لاتین و به وقت تهران هستند؛ اپ می‌تواند برای نمایش به ارقام فارسی تبدیل کند. کد ملی، تلفن‌ها و کد پیگیری هم به شکل لاتین برمی‌گردند.

## متغیرهای محیطی

همه در `backend/.env` قابل تنظیم‌اند (نمونه در `.env.example`): `PORT`, `ADMIN_PASSWORD`, `SCHOOL_NAME`, `SCHOOL_SUB`, `YEAR_LABEL`, `DEADLINE_TEXT`, `DEADLINE_NOTE`, `SUPPORT_PHONE`, `SUPPORT_PHONE_DIGITS`, `SUPPORT_HOURS`, `EXAM_TITLE`, `EXAM_DATE`, `EXAM_TIME`, `EXAM_LOCATION`, `CARD_NOTE`, `CODE_PREFIX`, `MAX_UPLOAD_BYTES`, `MDNS_HOSTNAME`, `MDNS_INSTANCE_NAME`, `UDP_DISCOVERY_PORT`.

## تست سریع

با سرور در حال اجرا:

```bash
python smoke_test.py
```

این اسکریپت ثبت‌نام، تکراری بودن کد ملی، پیگیری، کارت، پنل مدیر، خروجی CSV، mDNS و UDP broadcast را بررسی می‌کند.
