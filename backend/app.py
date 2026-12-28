"""بک‌اند FastAPI برای پیش‌ثبت‌نام آزمون ورودی دبیرستان صدرا."""

from __future__ import annotations

import csv
import hmac
import io
import logging
import secrets
import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

import config
import store
from discovery import get_lan_ips
from utils import (
    MEDIA_TYPES,
    clean_text,
    is_valid_mobile,
    is_valid_national_id,
    is_valid_phone,
    jalali_stamp_now,
    normalize_national_id,
    normalize_phone,
    normalize_tracking_code,
    parse_weak_subjects,
    sniff_image,
    utc_now_iso,
)

logger = logging.getLogger("sadra.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.init_db()
    yield


app = FastAPI(
    title="Sadra Registration API",
    description="بک‌اند پیش‌ثبت‌نام و کارت ورود به جلسه — دبیرستان صدرا",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "error", errors: dict | None = None):
        self.status_code = status_code
        self.detail = detail
        self.code = code
        self.errors = errors


@app.exception_handler(ApiError)
async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    body: dict = {"detail": exc.detail, "code": exc.code}
    if exc.errors:
        body["errors"] = exc.errors
    return JSONResponse(status_code=exc.status_code, content=body)


@app.exception_handler(RequestValidationError)
async def request_validation_handler(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "درخواست نامعتبر است.", "code": "invalid_request"},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "خطای داخلی سرور؛ لطفاً دوباره تلاش کنید.", "code": "server_error"},
    )


# ---------------------------------------------------------------------------
# Admin sessions (in-memory)
# ---------------------------------------------------------------------------

_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()
_login_failures: dict[str, list[float]] = defaultdict(list)

LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 10


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _extract_token(request: Request, allow_query: bool = False) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token:
            return token
    if allow_query:
        token = request.query_params.get("token", "").strip()
        if token:
            return token
    return None


def _require_admin(request: Request, allow_query: bool = False) -> str:
    token = _extract_token(request, allow_query=allow_query)
    if not token:
        raise ApiError(401, "برای دسترسی به این بخش باید به‌عنوان مدیر وارد شوید.", "unauthorized")
    now = time.time()
    with _sessions_lock:
        session = _sessions.get(token)
        if session is None or session["expires_at"] <= now:
            _sessions.pop(token, None)
            raise ApiError(401, "نشست شما منقضی شده است؛ دوباره وارد شوید.", "session_expired")
    return token


def _session_role(request: Request) -> str | None:
    """نقش نشست فعلی (admin یا owner) یا None اگر توکن معتبر نباشد."""
    token = _extract_token(request)
    if not token:
        return None
    now = time.time()
    with _sessions_lock:
        session = _sessions.get(token)
        if session is None or session["expires_at"] <= now:
            _sessions.pop(token, None)
            return None
        return session["role"]


def _prune_sessions(now: float) -> None:
    for token, session in list(_sessions.items()):
        if session["expires_at"] <= now:
            _sessions.pop(token, None)


# ---------------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------------

@app.get("/")
async def root() -> dict:
    return {
        "service": config.SERVICE_ID,
        "message": "Sadra registration backend",
        "health": "/api/health",
        "docs": "/docs",
    }


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "service": config.SERVICE_ID,
        "api_version": config.API_VERSION,
        "time": utc_now_iso(),
        "network": {
            "port": config.PORT,
            "ips": get_lan_ips(),
            "mdns_host": f"{config.MDNS_HOSTNAME}.local",
            "mdns_service": config.MDNS_SERVICE_TYPE,
            "udp_discovery_port": config.UDP_DISCOVERY_PORT,
        },
    }


def _public_config() -> dict:
    return {
        "service": config.SERVICE_ID,
        "api_version": config.API_VERSION,
        "school": {
            "name": config.SCHOOL_NAME,
            "sub": config.SCHOOL_SUB,
            "year_label": config.YEAR_LABEL,
        },
        "landing": {
            "title": config.HERO_TITLE,
            "text": config.HERO_TEXT,
            "deadline_text": config.DEADLINE_TEXT,
            "deadline_note": config.DEADLINE_NOTE,
            "support_phone": config.SUPPORT_PHONE,
            "support_phone_digits": config.SUPPORT_PHONE_DIGITS,
            "support_hours": config.SUPPORT_HOURS,
        },
        "exam": {
            "title": config.EXAM_TITLE,
            "date": config.EXAM_DATE,
            "time": config.EXAM_TIME,
            "location": config.EXAM_LOCATION,
            "note": config.CARD_NOTE,
        },
        "subjects": config.SUBJECT_OPTIONS,
        "limits": {
            "max_image_bytes": config.MAX_UPLOAD_BYTES,
            "max_weak_subjects": config.MAX_WEAK_SUBJECTS,
        },
        "discovery": {
            "service_type": config.MDNS_SERVICE_TYPE,
            "udp_port": config.UDP_DISCOVERY_PORT,
            "udp_magic": config.UDP_DISCOVERY_MAGIC,
        },
    }


@app.get("/api/config")
async def public_config() -> dict:
    return _public_config()


def _card_payload(record: dict) -> dict:
    return {
        "registration": {
            "tracking_code": record["tracking_code"],
            "candidate_no": record["candidate_no"],
            "student_name": record["student_name"],
            "father_name": record["father_name"],
            "national_id": record["national_id"],
            "primary_school": record["primary_school"],
            "student_photo_url": f"/api/track/{record['tracking_code']}/photo",
            "created_at": record["created_at"],
            "created_at_persian": record["created_at_persian"],
        },
        "school": {
            "name": config.SCHOOL_NAME,
            "sub": config.SCHOOL_SUB,
            "year_label": config.YEAR_LABEL,
        },
        "exam": {
            "title": config.EXAM_TITLE,
            "date": config.EXAM_DATE,
            "time": config.EXAM_TIME,
            "location": config.EXAM_LOCATION,
            "note": config.CARD_NOTE,
        },
    }


@app.post("/api/registrations", status_code=201)
async def create_registration(
    request: Request,
    student_name: str | None = Form(None),
    national_id: str | None = Form(None),
    father_name: str | None = Form(None),
    mother_name: str | None = Form(None),
    father_phone: str | None = Form(None),
    mother_phone: str | None = Form(None),
    eitaa_phone: str | None = Form(None),
    address: str | None = Form(None),
    primary_school: str | None = Form(None),
    weak_subjects: str | None = Form(None),
    student_photo: UploadFile | None = File(None),
    report_card: UploadFile | None = File(None),
) -> dict:
    # حساب ویژه (نقش owner) می‌تواند ثبت‌نام آزمایشی با داده‌های آزاد و بدون اعتبارسنجی انجام دهد.
    unrestricted = _session_role(request) == "owner"
    errors: dict[str, str] = {}

    if unrestricted:
        name = clean_text(student_name)[:80]
        nid = clean_text(national_id)[:40]
        father = clean_text(father_name)[:60]
        mother = clean_text(mother_name)[:80]
        f_phone = clean_text(father_phone)[:40]
        m_phone = clean_text(mother_phone)[:40]
        e_phone = clean_text(eitaa_phone)[:40]
        addr = clean_text(address)[:400]
        school = clean_text(primary_school)[:120]
    else:
        name = clean_text(student_name)
        if len(name) < 2:
            errors["student_name"] = "نام و نام خانوادگی دانش‌آموز را وارد کنید."
        elif len(name) > 80:
            errors["student_name"] = "نام و نام خانوادگی دانش‌آموز حداکثر ۸۰ کاراکتر باشد."

        nid = normalize_national_id(national_id)
        if not nid:
            errors["national_id"] = "کد ملی دانش‌آموز را وارد کنید."
        elif not is_valid_national_id(nid):
            errors["national_id"] = "کد ملی باید دقیقاً ۱۰ رقم معتبر باشد."

        father = clean_text(father_name)
        if len(father) < 2:
            errors["father_name"] = "نام پدر را وارد کنید."
        elif len(father) > 60:
            errors["father_name"] = "نام پدر حداکثر ۶۰ کاراکتر باشد."

        mother = clean_text(mother_name)
        if len(mother) < 2:
            errors["mother_name"] = "نام و نام خانوادگی مادر را وارد کنید."
        elif len(mother) > 80:
            errors["mother_name"] = "نام و نام خانوادگی مادر حداکثر ۸۰ کاراکتر باشد."

        f_phone = normalize_phone(father_phone)
        if not is_valid_phone(f_phone):
            errors["father_phone"] = "شماره تماس پدر باید ۱۱ رقم و با ۰ شروع شود."

        m_phone = normalize_phone(mother_phone)
        if not is_valid_phone(m_phone):
            errors["mother_phone"] = "شماره تماس مادر باید ۱۱ رقم و با ۰ شروع شود."

        e_phone = normalize_phone(eitaa_phone)
        if not is_valid_mobile(e_phone):
            errors["eitaa_phone"] = "شماره فعال در ایتا باید ۱۱ رقم و با ۰۹ شروع شود."

        addr = clean_text(address)
        if len(addr) < 5:
            errors["address"] = "آدرس کامل را وارد کنید."
        elif len(addr) > 400:
            errors["address"] = "آدرس حداکثر ۴۰۰ کاراکتر باشد."

        school = clean_text(primary_school)
        if len(school) < 2:
            errors["primary_school"] = "نام مدرسه دوره ششم را وارد کنید."
        elif len(school) > 120:
            errors["primary_school"] = "نام مدرسه دوره ششم حداکثر ۱۲۰ کاراکتر باشد."

    subjects = parse_weak_subjects(weak_subjects)[: config.MAX_WEAK_SUBJECTS]

    # --- عکس دانش‌آموز ---
    photo_bytes = b""
    photo_ext: str | None = None
    if student_photo is None or not (student_photo.filename or "").strip():
        if not unrestricted:
            errors["student_photo"] = "عکس دانش‌آموز الزامی است."
    else:
        photo_bytes = await student_photo.read(config.MAX_UPLOAD_BYTES + 1)
        if not photo_bytes:
            if not unrestricted:
                errors["student_photo"] = "عکس دانش‌آموز الزامی است."
        elif len(photo_bytes) > config.MAX_UPLOAD_BYTES:
            if unrestricted:
                photo_bytes = b""
            else:
                errors["student_photo"] = (
                    f"حجم عکس دانش‌آموز باید حداکثر {config.MAX_UPLOAD_BYTES // (1024 * 1024)} مگابایت باشد."
                )
        else:
            photo_ext, _ = sniff_image(photo_bytes)
            if photo_ext is None:
                if unrestricted:
                    photo_bytes = b""
                else:
                    errors["student_photo"] = "فرمت عکس دانش‌آموز باید JPG، PNG یا WebP باشد."

    # --- عکس کارنامه ---
    report_bytes = b""
    report_ext: str | None = None
    if report_card is None or not (report_card.filename or "").strip():
        if not unrestricted:
            errors["report_card"] = "عکس کارنامه نوبت اول الزامی است."
    else:
        report_bytes = await report_card.read(config.MAX_UPLOAD_BYTES + 1)
        if not report_bytes:
            if not unrestricted:
                errors["report_card"] = "عکس کارنامه نوبت اول الزامی است."
        elif len(report_bytes) > config.MAX_UPLOAD_BYTES:
            if unrestricted:
                report_bytes = b""
            else:
                errors["report_card"] = (
                    f"حجم عکس کارنامه باید حداکثر {config.MAX_UPLOAD_BYTES // (1024 * 1024)} مگابایت باشد."
                )
        else:
            report_ext, _ = sniff_image(report_bytes)
            if report_ext is None:
                if unrestricted:
                    report_bytes = b""
                else:
                    errors["report_card"] = "فرمت عکس کارنامه باید JPG، PNG یا WebP باشد."

    if errors:
        first_message = next(iter(errors.values()))
        raise ApiError(422, first_message, "validation_error", errors)

    data = {
        "student_name": name,
        "national_id": nid,
        "father_name": father,
        "mother_name": mother,
        "father_phone": f_phone,
        "mother_phone": m_phone,
        "eitaa_phone": e_phone,
        "address": addr,
        "primary_school": school,
        "weak_subjects": subjects,
    }
    try:
        if unrestricted:
            # در حالت آزمایشی تکرار کد ملی مجاز است؛ با نویسه‌ی نامرئی یکتا می‌شود.
            candidate_nid = nid
            record = None
            for _ in range(80):
                data["national_id"] = candidate_nid
                try:
                    record = store.create_registration(
                        data, photo_bytes, photo_ext or "jpg", report_bytes, report_ext or "jpg"
                    )
                    break
                except store.DuplicateNationalIdError:
                    candidate_nid += "\u200b"
            if record is None:
                raise ApiError(500, "ثبت‌نام انجام نشد؛ لطفاً دوباره تلاش کنید.", "server_error")
        else:
            record = store.create_registration(
                data,
                photo_bytes,
                photo_ext or "jpg",
                report_bytes,
                report_ext or "jpg",
            )
    except store.DuplicateNationalIdError:
        raise ApiError(
            409,
            "این کد ملی قبلاً ثبت‌نام شده است. از بخش «پیگیری کارت» با کد پیگیری قبلی اقدام کنید.",
            "duplicate_national_id",
        )
    except RuntimeError as exc:
        logger.exception("Storage failure: %s", exc)
        raise ApiError(500, "ثبت‌نام انجام نشد؛ لطفاً دوباره تلاش کنید.", "server_error")

    return _card_payload(record)


@app.get("/api/track/{code}")
async def track(code: str) -> dict:
    record = store.get_by_tracking_code(normalize_tracking_code(code))
    if not record:
        raise ApiError(404, "کد پیگیری یافت نشد. لطفاً صحت کد را بررسی کنید.", "not_found")
    return _card_payload(record)


@app.get("/api/track/{code}/photo")
async def track_photo(code: str) -> FileResponse:
    record = store.get_by_tracking_code(normalize_tracking_code(code))
    if not record:
        raise ApiError(404, "کد پیگیری یافت نشد. لطفاً صحت کد را بررسی کنید.", "not_found")
    return _image_response(record["student_photo_file"])


def _image_response(filename: str) -> FileResponse:
    uploads_dir = config.UPLOADS_DIR.resolve()
    path = (uploads_dir / (filename or "")).resolve()
    if not filename or path.parent != uploads_dir or not path.is_file():
        raise ApiError(404, "تصویر یافت نشد.", "not_found")
    media_type = MEDIA_TYPES.get(path.suffix.lstrip(".").lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=600"})


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------

class LoginPayload(BaseModel):
    password: str


@app.post("/api/admin/login")
async def admin_login(payload: LoginPayload, request: Request) -> dict:
    ip = _client_ip(request)
    now = time.time()
    with _sessions_lock:
        recent = [t for t in _login_failures.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
        _login_failures[ip] = recent
        if len(recent) >= LOGIN_MAX_FAILURES:
            raise ApiError(
                429,
                "تلاش‌های ناموفق زیاد بوده است؛ لطفاً چند دقیقه دیگر دوباره امتحان کنید.",
                "too_many_attempts",
            )

    def _matches(expected: str) -> bool:
        return hmac.compare_digest(payload.password.encode("utf-8"), expected.encode("utf-8"))

    if config.OWNER_PASSWORD and _matches(config.OWNER_PASSWORD):
        role = "owner"
    elif _matches(config.ADMIN_PASSWORD):
        role = "admin"
    else:
        with _sessions_lock:
            _login_failures[ip].append(time.time())
        raise ApiError(401, "رمز عبور نادرست است.", "invalid_password")

    with _sessions_lock:
        _login_failures.pop(ip, None)
        _prune_sessions(now)
        token = secrets.token_urlsafe(32)
        expires_in = config.ADMIN_TOKEN_TTL_HOURS * 3600
        _sessions[token] = {"expires_at": now + expires_in, "role": role}
    return {"token": token, "token_type": "Bearer", "expires_in": expires_in, "role": role}


@app.post("/api/admin/logout")
async def admin_logout(request: Request) -> dict:
    token = _require_admin(request)
    with _sessions_lock:
        _sessions.pop(token, None)
    return {"ok": True}


def _admin_photo_url(record_id: int, kind: str, token: str) -> str:
    return f"/api/admin/registrations/{record_id}/{kind}?token={token}"


@app.get("/api/admin/registrations")
async def admin_list(request: Request, q: str = "", limit: int = 50, offset: int = 0) -> dict:
    token = _require_admin(request)
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    result = store.list_registrations(q=clean_text(q)[:80], limit=limit, offset=offset)
    items = []
    for item in result["items"]:
        items.append(
            {
                "id": item["id"],
                "tracking_code": item["tracking_code"],
                "candidate_no": item["candidate_no"],
                "student_name": item["student_name"],
                "father_name": item["father_name"],
                "national_id": item["national_id"],
                "father_phone": item["father_phone"],
                "eitaa_phone": item["eitaa_phone"],
                "primary_school": item["primary_school"],
                "weak_subjects": item["weak_subjects"],
                "created_at": item["created_at"],
                "created_at_persian": item["created_at_persian"],
                "student_photo_url": _admin_photo_url(item["id"], "photo", token),
            }
        )
    return {
        "total": result["total"],
        "limit": result["limit"],
        "offset": result["offset"],
        "items": items,
    }


@app.get("/api/admin/registrations/{reg_id}")
async def admin_detail(reg_id: int, request: Request) -> dict:
    token = _require_admin(request)
    record = store.get_by_id(reg_id)
    if not record:
        raise ApiError(404, "داوطلب یافت نشد.", "not_found")
    return {
        "id": record["id"],
        "tracking_code": record["tracking_code"],
        "candidate_no": record["candidate_no"],
        "student_name": record["student_name"],
        "national_id": record["national_id"],
        "father_name": record["father_name"],
        "mother_name": record["mother_name"],
        "father_phone": record["father_phone"],
        "mother_phone": record["mother_phone"],
        "eitaa_phone": record["eitaa_phone"],
        "address": record["address"],
        "primary_school": record["primary_school"],
        "weak_subjects": record["weak_subjects"],
        "created_at": record["created_at"],
        "created_at_persian": record["created_at_persian"],
        "student_photo_url": _admin_photo_url(record["id"], "photo", token),
        "report_card_url": _admin_photo_url(record["id"], "report-card", token),
    }


@app.get("/api/admin/registrations/{reg_id}/photo")
async def admin_photo(reg_id: int, request: Request) -> FileResponse:
    _require_admin(request, allow_query=True)
    record = store.get_by_id(reg_id)
    if not record:
        raise ApiError(404, "داوطلب یافت نشد.", "not_found")
    return _image_response(record["student_photo_file"])


@app.get("/api/admin/registrations/{reg_id}/report-card")
async def admin_report_card(reg_id: int, request: Request) -> FileResponse:
    _require_admin(request, allow_query=True)
    record = store.get_by_id(reg_id)
    if not record:
        raise ApiError(404, "داوطلب یافت نشد.", "not_found")
    return _image_response(record["report_card_file"])


def _safe_text(value) -> str:
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _excel_text(value: str) -> str:
    """مقدار را متنی نگه می‌دارد تا اکسل صفرهای ابتدایی کد ملی/تلفن را حذف نکند."""
    return f'="{value}"'


CSV_HEADERS = [
    "ردیف",
    "کد پیگیری",
    "شماره داوطلب",
    "نام و نام خانوادگی دانش‌آموز",
    "کد ملی",
    "نام پدر",
    "نام و نام خانوادگی مادر",
    "تلفن پدر",
    "تلفن مادر",
    "شماره ایتا",
    "آدرس",
    "مدرسه دوره ششم",
    "دروس نیازمند تقویت (نوبت اول)",
    "تاریخ ثبت",
]


@app.get("/api/admin/export.csv")
async def admin_export_csv(request: Request) -> Response:
    _require_admin(request, allow_query=True)
    records = store.all_registrations()
    buffer = io.StringIO(newline="")
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADERS)
    for index, record in enumerate(records, start=1):
        writer.writerow(
            [
                index,
                _safe_text(record["tracking_code"]),
                _safe_text(record["candidate_no"]),
                _safe_text(record["student_name"]),
                _excel_text(record["national_id"]),
                _safe_text(record["father_name"]),
                _safe_text(record["mother_name"]),
                _excel_text(record["father_phone"]),
                _excel_text(record["mother_phone"]),
                _excel_text(record["eitaa_phone"]),
                _safe_text(record["address"]),
                _safe_text(record["primary_school"]),
                _safe_text("، ".join(record["weak_subjects"])),
                _safe_text(record["created_at_persian"]),
            ]
        )
    filename = f"sadra-registrations-{jalali_stamp_now()}.csv"
    return Response(
        content=buffer.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
