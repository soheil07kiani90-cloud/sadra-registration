"""لایه‌ی ذخیره‌سازی: SQLite + فایل‌های عکس داخل پوشه‌ی data."""

from __future__ import annotations

import json
import secrets
import sqlite3
from pathlib import Path

import config
from utils import jalali_from_iso, to_ascii_digits, utc_now_iso


class DuplicateNationalIdError(Exception):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tracking_code TEXT NOT NULL UNIQUE,
    student_name TEXT NOT NULL,
    national_id TEXT NOT NULL UNIQUE,
    father_name TEXT NOT NULL,
    mother_name TEXT NOT NULL,
    father_phone TEXT NOT NULL,
    mother_phone TEXT NOT NULL,
    eitaa_phone TEXT NOT NULL,
    address TEXT NOT NULL,
    primary_school TEXT NOT NULL,
    weak_subjects TEXT NOT NULL DEFAULT '[]',
    student_photo_file TEXT NOT NULL,
    report_card_file TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_registrations_created_at ON registrations(created_at);
"""

_SEARCH_FIELDS = (
    "student_name",
    "father_name",
    "national_id",
    "tracking_code",
    "primary_school",
    "father_phone",
    "eitaa_phone",
)

_LIST_COLUMNS = (
    "id, tracking_code, student_name, father_name, national_id, father_phone, eitaa_phone, "
    "primary_school, weak_subjects, created_at"
)


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    conn = _connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def _record(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["weak_subjects"] = json.loads(item["weak_subjects"] or "[]")
    item["candidate_no"] = f"{item['id']:04d}"
    item["created_at_persian"] = jalali_from_iso(item["created_at"])
    return item


def create_registration(
    data: dict,
    student_photo_bytes: bytes,
    student_photo_ext: str,
    report_card_bytes: bytes,
    report_card_ext: str,
) -> dict:
    conn = _connect()
    written: list[Path] = []
    try:
        exists = conn.execute(
            "SELECT 1 FROM registrations WHERE national_id = ?", (data["national_id"],)
        ).fetchone()
        if exists:
            raise DuplicateNationalIdError()

        created_at = utc_now_iso()
        for _ in range(30):
            code = f"{config.CODE_PREFIX}-{secrets.randbelow(100000):05d}"
            if conn.execute("SELECT 1 FROM registrations WHERE tracking_code = ?", (code,)).fetchone():
                continue

            photo_name = f"{code}_photo.{student_photo_ext}"
            report_name = f"{code}_report.{report_card_ext}"
            photo_path = config.UPLOADS_DIR / photo_name
            report_path = config.UPLOADS_DIR / report_name
            try:
                photo_path.write_bytes(student_photo_bytes)
                written.append(photo_path)
                report_path.write_bytes(report_card_bytes)
                written.append(report_path)
                cursor = conn.execute(
                    """
                    INSERT INTO registrations (
                        tracking_code, student_name, national_id, father_name, mother_name,
                        father_phone, mother_phone, eitaa_phone, address, primary_school,
                        weak_subjects, student_photo_file, report_card_file, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        data["student_name"],
                        data["national_id"],
                        data["father_name"],
                        data["mother_name"],
                        data["father_phone"],
                        data["mother_phone"],
                        data["eitaa_phone"],
                        data["address"],
                        data["primary_school"],
                        json.dumps(data["weak_subjects"], ensure_ascii=False),
                        photo_name,
                        report_name,
                        created_at,
                    ),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM registrations WHERE id = ?", (cursor.lastrowid,)
                ).fetchone()
                written.clear()
                return _record(row)
            except sqlite3.IntegrityError as exc:
                conn.rollback()
                for path in written:
                    path.unlink(missing_ok=True)
                written.clear()
                if "national_id" in str(exc).lower():
                    raise DuplicateNationalIdError() from exc
                # برخورد کد پیگیری؛ دوباره تلاش می‌کنیم
                continue
            except Exception:
                conn.rollback()
                for path in written:
                    path.unlink(missing_ok=True)
                written.clear()
                raise
        raise RuntimeError("Could not generate a unique tracking code")
    finally:
        for path in written:
            path.unlink(missing_ok=True)
        conn.close()


def get_by_id(reg_id: int) -> dict | None:
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM registrations WHERE id = ?", (reg_id,)).fetchone()
        return _record(row) if row else None
    finally:
        conn.close()


def get_by_tracking_code(tracking_code: str) -> dict | None:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM registrations WHERE tracking_code = ?", (tracking_code,)
        ).fetchone()
        return _record(row) if row else None
    finally:
        conn.close()


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_registrations(q: str = "", limit: int = 50, offset: int = 0) -> dict:
    conn = _connect()
    try:
        where = ""
        params: list[str] = []
        query = (q or "").strip()
        if query:
            like = f"%{_escape_like(query)}%"
            clauses = [f"{field} LIKE ? ESCAPE '\\'" for field in _SEARCH_FIELDS]
            params.extend([like] * len(_SEARCH_FIELDS))
            digits = to_ascii_digits(query).replace("-", "")
            if digits and digits != query:
                clauses.append("REPLACE(REPLACE(national_id, '-', ''), ' ', '') LIKE ? ESCAPE '\\'")
                params.append(f"%{_escape_like(digits)}%")
                clauses.append("REPLACE(tracking_code, '-', '') LIKE ? ESCAPE '\\'")
                params.append(f"%{_escape_like(digits)}%")
            where = "WHERE " + " OR ".join(clauses)

        total = conn.execute(f"SELECT COUNT(*) AS c FROM registrations {where}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT {_LIST_COLUMNS} FROM registrations {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [_record(row) for row in rows],
        }
    finally:
        conn.close()


def all_registrations() -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM registrations ORDER BY id ASC").fetchall()
        return [_record(row) for row in rows]
    finally:
        conn.close()
