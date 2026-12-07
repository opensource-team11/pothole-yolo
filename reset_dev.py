"""개발용 신고 데이터베이스 초기화 스크립트."""

import os
from pathlib import Path

import database as db


DATA_DIR = Path(os.environ.get("DATA_DIR", ".")).resolve()
UPLOAD_DIR = (DATA_DIR / "uploads").resolve()
DB_PATH = DATA_DIR / "potholes.db"

db.DB_PATH = str(DB_PATH)


def reset_database():
    if not DB_PATH.is_file():
        print(f"DB 파일을 찾을 수 없습니다: {DB_PATH}")
        return

    if not UPLOAD_DIR.is_dir():
        print(f"업로드 폴더를 찾을 수 없습니다: {UPLOAD_DIR}")
        return

    # 삭제 대상 이미지 파일 목록 조회
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT filename, det_filename FROM reports"
        ).fetchall()

    filenames = set()

    for row in rows:
        for filename in row:
            if filename:
                filenames.add(filename)

    print("\n초기화 대상")
    print(f"DB 파일: {DB_PATH}")
    print(f"업로드 폴더: {UPLOAD_DIR}")
    print(f"신고 데이터: {len(rows)}건")
    print(f"이미지 파일: {len(filenames)}개")

    print("\n주의: 이 작업은 되돌릴 수 없습니다.")
    confirm = input("초기화하려면 RESET-DEV-DATA를 입력하세요: ")

    if confirm != "RESET-DEV-DATA":
        print("초기화를 취소했습니다.")
        return

    # DB 데이터 및 자동 증가 ID 초기화
    with db.connect() as conn:
        conn.execute("DELETE FROM reports")
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name = 'reports'"
        )

    # DB에서 참조하던 이미지 파일 삭제
    deleted = 0
    failed = 0

    for filename in filenames:
        # 경로 조작 방지: uploads 바로 아래 파일만 삭제
        if Path(filename).name != filename:
            print(f"잘못된 파일 경로: {filename}")
            failed += 1
            continue

        path = (UPLOAD_DIR / filename).resolve()

        if path.parent != UPLOAD_DIR:
            print(f"허용되지 않는 경로: {filename}")
            failed += 1
            continue

        try:
            path.unlink(missing_ok=True)
            deleted += 1
        except OSError as error:
            print(f"파일 삭제 실패: {filename} ({error})")
            failed += 1

    print("\n초기화 완료")
    print("신고 데이터: 0건")
    print(f"이미지 삭제 성공: {deleted}개")
    print(f"이미지 삭제 실패: {failed}개")


if __name__ == "__main__":
    reset_database()
