"""SQLite 저장소: 업로드된 신고(이미지, 위치, 분석 결과)를 보관한다.

DB 파일 위치는 app.py 가 DATA_DIR 환경변수에 맞춰 DB_PATH 를 정한다.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

DB_PATH = "potholes.db"
KST = timezone(timedelta(hours=9))   # 클라우드 서버는 보통 UTC 라서 한국 시간으로 고정

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT    NOT NULL,
    latitude    REAL,
    longitude   REAL,
    gps_source  TEXT,              -- browser / exif / manual / api / none
    is_pothole  INTEGER NOT NULL,  -- 1: 포트홀, 0: 정상
    confidence  REAL    NOT NULL,  -- 0~1 (YOLO: 가장 높은 상자 신뢰도)
    method      TEXT    NOT NULL,  -- yolo / svm / heuristic
    status      TEXT    NOT NULL DEFAULT '접수',  -- 접수 / 처리중 / 완료
    memo        TEXT,
    created_at  TEXT    NOT NULL
);
"""

# 예전 버전 DB 에 없던 컬럼 (있으면 건너뜀)
NEW_COLUMNS = {
    "det_filename": "TEXT",              # 상자를 그린 이미지
    "boxes": "TEXT",                     # YOLO 상자 JSON
    "n_detections": "INTEGER DEFAULT 0", # 찾은 포트홀 개수
}


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)
        have = {r["name"] for r in c.execute("PRAGMA table_info(reports)")}
        for col, typ in NEW_COLUMNS.items():
            if col not in have:
                c.execute(f"ALTER TABLE reports ADD COLUMN {col} {typ}")


def _row(r):
    d = dict(r)
    try:
        d["boxes"] = json.loads(d["boxes"]) if d.get("boxes") else []
    except ValueError:
        d["boxes"] = []
    return d


def add_report(filename, lat, lng, gps_source, result, memo="", det_filename=None):
    boxes = result.get("boxes") or []
    with connect() as c:
        cur = c.execute(
            "INSERT INTO reports (filename, det_filename, latitude, longitude, gps_source, is_pothole,"
            " confidence, method, boxes, n_detections, memo, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (filename, det_filename, lat, lng, gps_source, int(result["is_pothole"]),
             float(result["confidence"]), result["method"], json.dumps(boxes), len(boxes),
             memo, datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")),
        )
        return cur.lastrowid



def list_reports(only_potholes=False, limit=100, offset=0, status=None):
    conditions = []
    params = []

    if only_potholes:
        conditions.append("is_pothole = 1")

    if status:
        conditions.append("status = ?")
        params.append(status)

    where = " WHERE " + " AND ".join(conditions) if conditions else ""

    with connect() as c:
        total = c.execute(
            "SELECT COUNT(*) FROM reports" + where,
            params
        ).fetchone()[0]

        rows = c.execute(
            "SELECT * FROM reports"
            + where
            + " ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [limit, offset]
        ).fetchall()

        stats = c.execute("""
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(is_pothole), 0) AS potholes,
                COALESCE(SUM(CASE
                    WHEN is_pothole = 1 AND status != '완료'
                    THEN 1 ELSE 0 END), 0) AS waiting,
                COALESCE(SUM(CASE
                    WHEN is_pothole = 1 AND status = '완료'
                    THEN 1 ELSE 0 END), 0) AS done
            FROM reports
        """).fetchone()

    items = [_row(r) for r in rows]

    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "stats": {
            "total": stats["total"],
            "potholes": stats["potholes"],
            "waiting": stats["waiting"],
            "done": stats["done"]
        }
    }

def get_report(rid):
    with connect() as c:
        r = c.execute("SELECT * FROM reports WHERE id = ?", (rid,)).fetchone()
        return _row(r) if r else None


def update_status(rid, status):
    with connect() as c:
        return c.execute("UPDATE reports SET status = ? WHERE id = ?", (status, rid)).rowcount


def delete_report(rid):
    with connect() as c:
        return c.execute("DELETE FROM reports WHERE id = ?", (rid,)).rowcount


def count():
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
