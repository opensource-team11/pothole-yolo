"""포트홀 분석 웹서버 (Flask)

로컬 실행:
    python app.py                # http://localhost:5000
    python app.py --https        # 같은 Wi-Fi 의 폰에서 GPS 쓰려면 (자체 서명 인증서)

웹서버(배포) 실행:
    gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120
    (Render 는 render.yaml 이 이 명령을 자동으로 사용)

화면:
    /          스마트폰 신고(촬영·업로드) 페이지
    /map       지도 대시보드
API:
    POST   /api/report          multipart: image, lat, lng, gps_source, memo
    GET    /api/reports?only=pothole
    PATCH  /api/reports/<id>    {"status": "처리중"}   ← 관리자 토큰 필요 (ADMIN_TOKEN 설정 시)
    DELETE /api/reports/<id>                          ← 관리자 토큰 필요
    GET    /api/model           현재 분석 방식
    POST   /api/model/reload                          ← 관리자 토큰 필요
    GET    /healthz             서버 상태 확인 (배포 플랫폼용)

환경변수 (모두 선택):
    DATA_DIR        DB·사진 저장 폴더 (기본: 현재 폴더)
    ADMIN_TOKEN     설정하면 상태 변경·삭제에 이 값이 필요 (공개 서버에서는 꼭 설정)
    YOLO_MODEL      YOLO ONNX 모델 경로 (기본 models/pothole.onnx)
    YOLO_CONF       YOLO 신뢰도 기준 (기본 0.35)
    UPLOAD_LIMIT    IP 하나가 10분 동안 올릴 수 있는 사진 수 (기본 30)
    MAX_UPLOAD_MB   업로드 최대 크기 MB (기본 15)
    TRUST_PROXY     1 이면 프록시(Render, Cloudflare)가 넘겨준 실제 접속 IP 사용
"""
import argparse
import hmac
import io
import os
import socket
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime
from functools import wraps

import cv2
import numpy as np
from flask import Flask, jsonify, render_template, request, send_from_directory
from PIL import Image, ImageOps

import database as db
from classifier import PotholeClassifier
from gps_utils import extract_gps

# ------------------------------------------------------------------ 설정
DATA_DIR = os.environ.get("DATA_DIR", ".")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
UPLOAD_LIMIT = int(os.environ.get("UPLOAD_LIMIT", "30"))
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "15"))
MAX_SIDE = 1600                      # 저장할 사진의 긴 변 (용량·분석 속도)
ALLOWED = {"jpg", "jpeg", "png", "bmp", "webp"}
STATUSES = ("접수", "처리중", "완료")

app = Flask(__name__)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
if os.environ.get("TRUST_PROXY") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

os.makedirs(UPLOAD_DIR, exist_ok=True)
db.DB_PATH = os.path.join(DATA_DIR, "potholes.db")
db.init_db()
clf = PotholeClassifier()
print(f" 분석 방식: {clf.method}  |  데이터 폴더: {os.path.abspath(DATA_DIR)}  |  관리자 토큰: {'설정됨' if ADMIN_TOKEN else '없음'}")


# ------------------------------------------------------------------ 보조 기능
def _float(v):
    try:
        f = float(v) if v not in (None, "", "null") else None
    except ValueError:
        return None
    return f if f is None or np.isfinite(f) else None

def require_admin(fn):
    """관리자 토큰이 설정되어 있고 요청 토큰이 일치해야 통과한다."""
    @wraps(fn)
    def wrapper(*a, **kw):
        if not ADMIN_TOKEN:
            return jsonify(
                error="관리자 기능이 비활성화되어 있습니다.",
                need_token=True
            ), 503

        token = request.headers.get("X-Admin-Token", "")

        if not hmac.compare_digest(token, ADMIN_TOKEN):
            return jsonify(
                error="관리자 토큰이 필요합니다.",
                need_token=True
            ), 401

        return fn(*a, **kw)

    return wrapper

_hits = defaultdict(deque)
_hits_lock = threading.Lock()
_hits_cleanup_at = 0


def rate_limited(ip, limit=UPLOAD_LIMIT, window=600):
    """IP별 최근 업로드 수를 제한하고 만료된 IP 기록을 정리한다."""
    global _hits_cleanup_at

    now = time.time()

    with _hits_lock:
        if now - _hits_cleanup_at >= window:
            expired_before = now - window

            for old_ip in list(_hits):
                old_q = _hits[old_ip]

                while old_q and old_q[0] < expired_before:
                    old_q.popleft()

                if not old_q:
                    del _hits[old_ip]

            _hits_cleanup_at = now

        q = _hits[ip]

        while q and q[0] < now - window:
            q.popleft()

        if len(q) >= limit:
            return True

        q.append(now)
        return False


def normalize_image(raw_bytes):
    """사진을 바로 세우고(EXIF 회전), 긴 변 MAX_SIDE 로 줄이고, EXIF(기기·위치 정보)를 지운 JPEG 으로."""
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    return buf.getvalue(), bgr


# ------------------------------------------------------------------ 화면
@app.route("/")
def upload_page():
    return render_template("upload.html", upload_limit=UPLOAD_LIMIT, max_mb=MAX_UPLOAD_MB)


@app.route("/map")
def dashboard():
    return render_template("dashboard.html", statuses=STATUSES, admin_required=bool(ADMIN_TOKEN))


@app.route("/uploads/<path:name>")
def uploaded_file(name):
    resp = send_from_directory(UPLOAD_DIR, name)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/healthz")
def healthz():
    return jsonify(ok=True, method=clf.method, reports=db.count())


# ------------------------------------------------------------------ API
@app.post("/api/report")
def api_report():
    if rate_limited(request.remote_addr or "?"):
        return jsonify(error="잠시 후 다시 시도해 주세요 (10분 업로드 한도 초과)."), 429

    f = request.files.get("image")
    if not f or not f.filename:
        return jsonify(error="image 파일이 필요합니다."), 400

    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else "jpg"
    if ext not in ALLOWED:
        return jsonify(error=f"허용되지 않는 형식입니다: {ext}"), 400

    raw = f.read()

    # 1) 위치 정보
    lat, lng = _float(request.form.get("lat")), _float(request.form.get("lng"))
    source = request.form.get("gps_source", "api")[:16]

    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        exif = extract_gps(io.BytesIO(raw))
        lat, lng, source = (exif[0], exif[1], "exif") if exif else (None, None, "none")

    # 2) 사진 정리
    try:
        jpg, bgr = normalize_image(raw)
    except Exception:
        return jsonify(error="이미지를 읽을 수 없습니다. JPG 또는 PNG 사진을 올려 주세요."), 400

    stem = f"{datetime.now(db.KST):%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
    name = f"{stem}.jpg"
    image_paths = [os.path.join(UPLOAD_DIR, name)]

    try:
        with open(image_paths[0], "wb") as out:
            out.write(jpg)

        # 3) 분석
        t0 = time.time()
        result = clf.predict(bgr)
        elapsed = time.time() - t0

        det_name = None
        if result["boxes"]:
            from yolo_detector import draw_boxes

            det_name = f"{stem}_det.jpg"
            det_path = os.path.join(UPLOAD_DIR, det_name)
            image_paths.append(det_path)

            if not cv2.imwrite(
                det_path,
                draw_boxes(bgr, result["boxes"]),
                [cv2.IMWRITE_JPEG_QUALITY, 85]
            ):
                raise OSError("탐지 결과 이미지 저장에 실패했습니다.")

        # 4) DB 저장
        rid = db.add_report(
            name, lat, lng, source, result,
            request.form.get("memo", "")[:200], det_name
        )

    except Exception:
        app.logger.exception("신고 처리 중 오류 발생")

        for file_path in image_paths:
            try:
                os.remove(file_path)
            except FileNotFoundError:
                pass
            except OSError:
                app.logger.exception("임시 이미지 파일 정리 실패: %s", file_path)

        return jsonify(error="신고 처리 중 오류가 발생했습니다."), 500

    print(f"  [신고 #{rid}] {result['method']} 포트홀={result['is_pothole']} "
          f"신뢰도={result['confidence']:.2f} 상자={len(result['boxes'])} ({elapsed:.1f}초) 위치={source}")

    rep = db.get_report(rid)
    rep["elapsed_sec"] = round(elapsed, 2)
    return jsonify(rep), 201


@app.get("/api/reports")
def api_reports():
    try:
        limit = int(request.args.get("limit", 100))
        offset = int(request.args.get("offset", 0))
    except (TypeError, ValueError):
        return jsonify(error="limit과 offset은 정수여야 합니다."), 400

    if not 1 <= limit <= 500 or offset < 0:
        return jsonify(error="limit은 1~500, offset은 0 이상이어야 합니다."), 400

    status = request.args.get("status") or None

    if status and status not in STATUSES:
        return jsonify(error="잘못된 상태값입니다."), 400

    return jsonify(
        db.list_reports(
            only_potholes=request.args.get("only") == "pothole",
            limit=limit,
            offset=offset,
            status=status
        )
    )
@app.patch("/api/reports/<int:rid>")
@require_admin
def api_update(rid):
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in STATUSES:
        return jsonify(error=f"status 는 {STATUSES} 중 하나"), 400
    if not db.update_status(rid, status):
        return jsonify(error="없는 신고"), 404
    return jsonify(db.get_report(rid))


@app.delete("/api/reports/<int:rid>")
@require_admin
def api_delete(rid):
    r = db.get_report(rid)
    if not r:
        return jsonify(error="없는 신고"), 404
    db.delete_report(rid)
    for fn in (r["filename"], r.get("det_filename")):
        if fn:
            try:
                os.remove(os.path.join(UPLOAD_DIR, fn))
            except OSError:
                pass
    return jsonify(ok=True)


@app.get("/api/model")
def api_model():
    return jsonify(clf.info())


@app.post("/api/model/reload")
@require_admin
def api_model_reload():
    clf.reload()
    return jsonify(clf.info())


@app.errorhandler(413)
def too_large(_):
    return jsonify(error=f"사진이 너무 큽니다 (최대 {MAX_UPLOAD_MB}MB)."), 413


# ------------------------------------------------------------------ 로컬 실행
def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5000)))
    ap.add_argument("--https", action="store_true", help="자체 서명 인증서로 HTTPS 실행")
    args = ap.parse_args()

    scheme = "https" if args.https else "http"
    print("=" * 56)
    print(f" 신고 화면 : {scheme}://localhost:{args.port}/   (같은 Wi-Fi: {scheme}://{local_ip()}:{args.port}/)")
    print(f" 지도 화면 : {scheme}://localhost:{args.port}/map")
    print("=" * 56)
    app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True,
            ssl_context="adhoc" if args.https else None)
