# 🕳️ YOLO 기반 포트홀 탐지 및 지도 시각화 웹 서비스

스마트폰으로 도로 사진을 찍어 올리면 YOLO 객체 탐지 모델이 포트홀의 위치를 찾고,
촬영 위치(GPS)를 지도에 표시하는 웹 서비스입니다. 다른 사람도 폰 브라우저로 접속해 바로 사용할 수 있도록
공개 https 주소로 배포했습니다.

> 실행 방법만 필요하면 [docs/USAGE.md](docs/USAGE.md)를 보세요.

---

## 1. 개요

### 1.1 배경

도로 포트홀은 차량 파손과 사고의 원인이 되지만, 발견과 신고가 사람의 눈과 전화 신고에 의존하는 경우가 많습니다.
누구나 스마트폰으로 사진을 찍어 올리면 자동으로 포트홀 여부와 위치가 기록되고,
관리자는 지도에서 처리 현황을 한눈에 볼 수 있는 시스템을 목표로 했습니다.

### 1.2 구현 기능

| 기능 | 설명 |
|---|---|
| 이미지·GPS 수신 | 스마트폰 브라우저에서 카메라 촬영, 브라우저 GPS → 실패 시 지도에서 직접 선택 → 사진 EXIF GPS 순으로 위치 확보 |
| 포트홀 탐지 | YOLO11n 모델이 사진 속 포트홀마다 상자(위치)와 신뢰도를 출력 |
| 지도 표시 | Leaflet + OpenStreetMap 지도에 신고 위치를 처리 상태별 색으로 표시, 팝업으로 탐지 사진 확인 |
| 관리 기능 | 처리 상태(접수 → 처리중 → 완료) 변경, 삭제 — 관리자 토큰으로 보호 |
| 공개 배포 | Cloudflare 터널로 공개 https 주소 연결 (Render 무료 호스팅 설정도 포함) |

### 1.3 사용 기술

| 영역 | 기술 |
|---|---|
| 웹 서버 | Python 3.12, Flask, gunicorn |
| 객체 탐지 | Ultralytics YOLO11n (학습), ONNX Runtime (서버 추론) |
| 이미지 처리 | OpenCV, Pillow |
| 저장소 | SQLite |
| 화면 | HTML/CSS/JavaScript, Leaflet, OpenStreetMap |
| 학습 환경 | Google Colab (Tesla T4 GPU) |
| 개발 환경 | Windows + WSL Ubuntu, VS Code |
| 배포 | Cloudflare Quick Tunnel / Render (Blueprint) |

---

## 2. 시스템 구성

```
 [스마트폰 브라우저]                         [Flask 웹서버 (app.py)]
  /  신고 화면                                 │
  ├ 카메라 촬영                                ├ 사진 정리: EXIF 회전 보정, 1600px 축소, 기기·위치 메타데이터 제거
  ├ 브라우저 GPS / 지도 선택   ──사진+좌표──▶  ├ classifier.py: YOLO → (없으면) SVM → (없으면) 규칙 기반
  └ 결과 카드 (상자 그린 사진)  ◀──JSON────── ├ yolo_detector.py: ONNX Runtime 추론 + NMS
                                               └ database.py: SQLite 저장
 [아무 브라우저]                                     │
  /map 지도 대시보드          ◀──JSON (10초마다)───┘
  └ 마커·통계·필터·상태 변경

 공개 접속: 다른 사람 폰 ──https──▶ Cloudflare ──터널──▶ 노트북의 localhost:5000
```

### 2.1 파일 구성

| 파일 | 역할 |
|---|---|
| `app.py` | Flask 웹서버: 화면, REST API, 관리자 토큰, 업로드 한도, 사진 정리 |
| `yolo_detector.py` | YOLO ONNX 추론: 레터박스 전처리, 출력 해석, NMS, 원본 좌표 복원, 상자 그리기 |
| `classifier.py` | 사용 가능한 판별 방식 자동 선택 (YOLO → SVM → 규칙 기반) |
| `database.py` | SQLite 저장·조회·상태 변경, 예전 DB 자동 마이그레이션 |
| `reset_dev.py` | 개발용 신고 데이터베이스 및 관련 이미지 초기화 |
| `gps_utils.py` | 사진 EXIF에서 GPS 좌표 추출 (도·분·초 → 십진수) |
| `train_yolo.py` | YOLO 학습 → ONNX 변환 → 시험 |
| `train.py`, `make_demo_data.py` | 초기 SVM 방식 학습·데모 데이터 |
| `templates/upload.html` | 스마트폰 신고 화면 |
| `templates/dashboard.html` | 지도 대시보드 |
| `render.yaml` | Render 무료 호스팅 배포 설정 |
| `docs/colab_training.md` | Colab 학습 절차 |
| `docs/USAGE.md` | 설치·실행·배포 방법 |
| `reset_dev.py` | 개발용 신고 데이터베이스 및 관련 이미지 초기화 |

---

## 3. 개발 과정

커밋 기록이 아래 단계와 같습니다 (`git log --oneline`).

| 단계 | 날짜 | 내용 |
|---|---|---|
| 1 | 11/14 | 프로젝트 초기 구성 (목표, 기술 선정) |
| 2 | 11/14 | 저장소(SQLite)와 사진 EXIF GPS 추출 |
| 3 | 11/14 | 1차 분류기: HOG·LBP·색상 특징 + SVM, 모델이 없을 때의 규칙 기반 판별 |
| 4 | 11/14 | Flask 웹서버, 스마트폰 신고 화면, 지도 대시보드 |
| 5 | 11/17 | WSL Ubuntu + VS Code 개발 환경 (작업·디버그 설정, headless OpenCV) |
| 6 | 11/24 | YOLO 학습·ONNX 변환 스크립트와 ONNX Runtime 추론 모듈 |
| 7 | 11/24 | 서버에 YOLO 적용, 상자 그린 결과 이미지, 공개 서버 대비 보안 기능 |
| 8 | 11/24 | 배포 설정 (Render Blueprint, gunicorn) |
| 9 | 11/30 | Cloudflare 터널로 공개 배포, 보고서 정리 |

### 3.1 1차 버전: SVM 분류 (단계 1~5)

처음에는 사진 한 장 전체를 "포트홀 / 정상"으로 나누는 **분류** 방식으로 만들었습니다.

- **특징 추출:** 128×128로 줄인 사진에서 HOG(가장자리 방향 = 모양), LBP(표면 질감), HSV 색상 히스토그램을 뽑아 약 1,900차원 벡터로 만듦
- **분류:** 표준화 + RBF 커널 SVM, 확률 보정(CalibratedClassifierCV), GridSearchCV로 하이퍼파라미터 탐색
- **규칙 기반 대체:** 모델이 없을 때는 적응형 이진화로 주변보다 어두운 영역을 찾고, 꽉 찬 정도·둥근 정도·명암 차이·크기 점수로 추정

**한계:** 사진에 포트홀이 몇 개 있는지, 어디에 있는지 알 수 없고, 그림자·맨홀·젖은 노면과 구분이 어려웠습니다.

### 3.2 2차 버전: YOLO 객체 탐지 (단계 6~7)

포트홀의 **위치와 개수**까지 알기 위해 객체 탐지 모델 YOLO로 바꿨습니다.

- **학습은 Colab, 추론은 ONNX Runtime:** ultralytics(PyTorch 포함)는 용량이 커서 서버에 두지 않고,
  학습한 모델을 ONNX로 변환해 서버는 `onnxruntime`만으로 추론합니다. 무료 호스팅(메모리 512MB)에도 들어가도록 하기 위한 선택입니다.
- **후처리 직접 구현 (`yolo_detector.py`):**
  1. 레터박스: 비율을 유지하며 640×640에 맞추고 남는 부분을 회색으로 채움
  2. 출력 `(1, 5, 8400)` 해석: 8,400개 후보 상자 × (중심x, 중심y, 너비, 높이, 포트홀 점수)
  3. 신뢰도 0.35 미만 제거 → NMS로 겹치는 상자 정리 → 레터박스 좌표를 원본 사진 좌표로 복원
  4. YOLO26·분할(seg) 모델의 다른 출력 형식도 처리하도록 일반화
- **분석 방식 자동 선택:** 모델 파일이 없거나 손상돼도 SVM → 규칙 기반으로 계속 동작

### 3.3 공개 배포 (단계 7~9)

다른 사람이 자기 폰으로 접속해 쓸 수 있도록 공개 https 주소가 필요했습니다.

| 시도 | 결과 |
|---|---|
| 같은 Wi-Fi에서 노트북 IP로 접속 | WSL은 내부 가상 네트워크라 폰에서 바로 접속 불가. 포트 전달·방화벽 설정이 필요하고 같은 Wi-Fi에서만 가능 |
| Hugging Face Spaces | Docker 앱은 유료 플랜이 필요해 제외 |
| Render 무료 호스팅 | 설정(`render.yaml`) 완료. 단, 15분 미사용 시 잠들고 그때 DB·사진이 초기화됨 |
| **Cloudflare Quick Tunnel** | **채택.** 노트북 서버에 공개 https 주소를 연결. 계정·공유기 설정 없이 정식 인증서로 열려 폰 카메라·GPS도 동작하고, 데이터가 노트북에 유지됨 |

공개 주소로 열리므로 다음 보호 기능을 넣었습니다.
- **관리자 토큰:** 상태 변경·삭제·모델 다시 불러오기는 `X-Admin-Token` 헤더의 토큰이 서버의 `ADMIN_TOKEN`과 일치해야 허용됩니다. 토큰이 설정되지 않은 경우에도 관리자 API는 비활성화됩니다 (`hmac.compare_digest`로 비교).
- **업로드 한도:** 같은 IP는 10분에 30장까지
- **사진 메타데이터 제거:** 업로드된 사진에서 기기 정보·촬영 위치 등 EXIF를 지우고 저장
- **업로드 크기 제한:** 15MB

---

## 4. 결과

### 4.1 모델 학습 결과

| 항목 | 값 |
|---|---|
| 데이터셋 | Roboflow Universe "Pothhole" v1 (YOLOv11 형식) |
| 모델 | YOLO11n (파라미터 약 260만 개, 6.4 GFLOPs) |
| 학습 | 50 epoch, 입력 640×640, Google Colab Tesla T4, 약 7분 |
| 검증 데이터 | 사진 133장, 포트홀 330개 |
| 정밀도(Precision) | **0.741** — 찾은 상자 중 실제 포트홀 비율 |
| 재현율(Recall) | **0.724** — 실제 포트홀 중 찾아낸 비율 |
| mAP50 | **0.788** |
| mAP50-95 | 0.498 |
| ONNX 모델 크기 | 10.2MB |
| 추론 속도 (T4 GPU) | 사진 1장당 약 4.5ms |

### 4.2 서비스 동작

- 노트북(WSL)에서 서버 실행 후 `분석 방식: yolo`로 모델 적용 확인
- Cloudflare 터널(서울 리전 연결)로 공개 https 주소를 만들어 다른 사람 폰에서 접속·신고 확인
- 서버 메모리 사용량: 모델 제외 약 144MB (무료 호스팅 512MB 이내)

> 실행 화면 캡처는 `docs/images/`에 넣고 아래에 연결하면 됩니다.
> 예: `![신고 화면](docs/images/upload.png)`

### 4.3 테스트

배포 전에 다음 항목을 자동 테스트로 확인했습니다.

- YOLO 후처리: YOLOv8/11, 분할 모델, 다중 클래스, end-to-end 출력 형식 각각에서 상자 좌표 복원과 NMS 확인
- 웹서버 24개 항목: YOLO 업로드, 상자 좌표, 결과 이미지 저장, EXIF 위치 대체, 잘못된 파일·확장자 거부,
  업로드 한도(429), 크기 초과(413), 관리자 토큰(401/200), 삭제 시 파일 정리, 예전 DB 마이그레이션, 모델 손상 시 대체 동작

---

## 5. 한계와 개선 방향

| 한계 | 개선 방향 |
|---|---|
| 사용자가 사진을 한 장씩 직접 찍어 올려야 함 | 카메라를 켜 두면 일정 간격으로 프레임을 자동 추출해 전송 |
| GPS 오차(수 m~수십 m)와 같은 포트홀의 중복 신고 | 촬영 시각 기준 GPS 보간, 거리·이동 방향으로 같은 포트홀 판정 |
| 작은 데이터셋으로 학습 (mAP50 0.79) | 국내 도로 사진 추가 수집, 더 큰 모델(YOLO11s) 시험 |
| 터널 주소가 실행할 때마다 바뀌고 노트북이 켜져 있어야 함 | Cloudflare 계정의 고정 터널, 또는 데이터 보존이 되는 서버에 배포 |
| Render 무료 요금제는 재시작 시 데이터 초기화 | 외부 DB·저장소 연결 |

---

## 6. 실행 방법 요약

```bash
cd ~/pothole
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# models/pothole.onnx 를 넣은 뒤
python app.py                                   # http://localhost:5000
```

공개 배포:
```bash
ADMIN_TOKEN=비밀번호 TRUST_PROXY=1 python app.py     # 터미널 1
cloudflared tunnel --url http://localhost:5000      # 터미널 2 → https://…trycloudflare.com
```

자세한 내용: [docs/USAGE.md](docs/USAGE.md), 모델 학습: [docs/colab_training.md](docs/colab_training.md)

> 참고: Ultralytics YOLO는 AGPL-3.0 라이선스입니다.
