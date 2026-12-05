# 교육용 PACS

검사 등록부터 담당자 배정, 의료영상 조회·처리, 검토 기록까지 연결하는 Streamlit 기반 교육용 PACS 프로젝트입니다.
CXAS U-Net / ResNet-50 모델을 이용해 흉부 X선 영상의 폐 영역을 분할할 수 있습니다.

## 주요 기능

| 화면·기능 | 내용 |
|---|---|
| 로그인 | Firebase 이메일·비밀번호 인증, 토큰 갱신, 새로고침 시 로그인 세션 복원 |
| 검사 목록 | 환자·검사 검색, 등록일·검사 장비·검토 상태 필터, 전체·내 담당 목록 |
| 검사 등록·수정 | 환자번호로 기존 환자 조회, 검사명·장비 입력, DICOM 원본 업로드, 본인 미배정 검사 수정 |
| 검토 배정 | 검토 담당자 조회, 검사 담당자 배정·변경, 배정 이력 기록 |
| 영상 뷰어 | 원본 영상 선택, 확대·이동·밝기·대비 조정, 원본·결과 비교 |
| ROI·거리 측정 | 관심 영역 선택과 통계, DICOM 픽셀 간격 기반 거리 측정 |
| 영상 처리 | CLAHE, Median, Canny, AI 폐 분할 및 처리 결과 저장 |
| 검토 기록 | 영상 메모·요약 리포트 저장, 검토 시작·완료, 상태 변경 이력 |

검사 상태는 `미배정 → 배정 완료 → 검토 중 → 검토 완료` 순서로 진행합니다.
검토를 완료하려면 요약 리포트가 저장되어 있어야 합니다.

### 역할과 권한

| 역할 | 주요 권한 |
|---|---|
| `REGISTRAR` | 검사 등록, 본인이 등록한 미배정 검사 수정, 검사 상세·영상 조회 |
| `REVIEWER` | 본인에게 배정된 검사 상세·영상 조회, 검토 및 영상 처리 |
| `ADMIN` | 검사 상세·영상 조회, 검토 담당자 배정·변경 |

영상 처리는 본인에게 배정된 `검토 중` 검사에서 수행할 수 있습니다.
목록 표시와 별도로 검사 상세 조회·파일 접근·저장 시 서비스 계층에서 권한을 확인합니다.

## 기술 구성

| 구분 | 사용 기술 |
|---|---|
| 앱·UI | Python, Streamlit, streamlit-cookies-controller |
| 인증 | Firebase Authentication |
| 업무 데이터·파일 메타데이터 | Cloud Firestore, Firebase Admin SDK |
| 영상 디코딩·처리 | pydicom, NumPy, OpenCV, Pillow |
| AI 폐 분할 | PyTorch 2.9.1, torchvision 0.24.1, TorchXRayVision 1.5.7 |
| 실제 영상·모델 파일 | 앱 실행 서버의 파일시스템 |
| 배포 대상 | 전북대학교 JCloud Ubuntu 서버 |

Streamlit 화면이 Python 서비스 함수를 직접 호출합니다. 별도의 HTTP API 서버는 사용하지 않습니다.

```text
Streamlit UI → Service → Repository → Cloud Firestore
                    ├→ File storage → 서버의 영상 파일
                    └→ Processing → 영상 처리·AI 추론
```

## 프로젝트 구조

```text
pacs-lab/
├── app.py                         # 앱 실행, 로그인 확인, 화면 이동·서비스 연결
├── src/
│   ├── config.py                  # 환경변수, 업로드 제한, 저장·모델 경로
│   ├── firebase_client.py         # Firebase 초기화와 Firestore 연결
│   ├── models.py                  # 공통 데이터 타입, 역할·상태 정의
│   ├── exception.py               # 공통 예외
│   ├── auth/
│   │   ├── firebase_auth.py       # 로그인, 토큰 검증·갱신
│   │   ├── session.py             # Streamlit 세션·쿠키 연동
│   │   └── session_store.py       # 서버 메모리 세션 저장소
│   ├── ui/
│   │   ├── login.py
│   │   ├── case_list.py
│   │   ├── case_register.py
│   │   ├── case_detail.py
│   │   ├── review_assign.py
│   │   └── components/
│   │       ├── layout.py         # 사이드바, 헤더, 공통 스타일
│   │       ├── exam_list.py      # 검사 목록 데이터와 화면용 변환
│   │       ├── image_viewer.py
│   │       ├── user.py
│   │       └── widgets.py
│   ├── services/
│   │   ├── access_policy.py      # 역할·배정·상태별 권한 검사
│   │   ├── case.py
│   │   ├── image.py
│   │   ├── processing.py
│   │   └── review.py
│   ├── processing/
│   │   ├── image_io.py           # DICOM·PNG·JPEG 디코딩, PNG 인코딩
│   │   ├── algorithm.py          # CLAHE, Median, Canny
│   │   ├── roi.py
│   │   └── segmentation.py       # CXAS 모델 다운로드·추론
│   └── repositories/
│       ├── user.py
│       ├── patient.py
│       ├── department.py
│       ├── case.py
│       ├── image.py
│       ├── processing.py
│       ├── review.py
│       └── file_storage.py
├── assets/
├── data/
│   ├── samples/                  # 시연 자료용 디렉터리
│   ├── storage/                  # 실행 중 생성되는 영상 저장소, Git 제외
│   └── models/cxas/              # 다운로드한 모델 가중치, Git 제외
├── tests/
├── docs/
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## 로컬 실행

Python 3.11 이상이 필요합니다. JCloud 서버 환경은 Ubuntu 24.04 / Python 3.12이며,
패키지는 해당 환경의 가상환경에 새로 설치합니다.
UI에서 사용하는 Streamlit API와 스타일의 호환성을 위해 현재 개발 환경의 `1.67.0`을 기준으로 설치합니다.

### 1. 코드와 가상환경 준비

```bash
git clone --branch main https://github.com/jikim08/pacs-lab.git
cd pacs-lab

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt "streamlit==1.67.0"
```

가상환경 활성화 명령은 macOS/Linux 기준입니다. Windows PowerShell에서는 `.venv\Scripts\Activate.ps1`을 사용합니다.
Linux CPU 서버의 설치 명령은 아래 JCloud 배포 준비를 참고합니다.

### 2. Firebase 및 환경변수 설정

Firebase Authentication의 이메일·비밀번호 로그인을 활성화하고 Cloud Firestore와 서비스 계정 키를 준비합니다.
프로젝트 루트에 `.env`가 없다면 예시 파일을 복사한 뒤 실제 값을 입력합니다.

```bash
cp .env.example .env
```

```dotenv
FIREBASE_PROJECT_ID=your-project-id
FIREBASE_WEB_API_KEY=your-web-api-key
GOOGLE_APPLICATION_CREDENTIALS=service-account.json
FILE_STORAGE_ROOT=data/storage
CXAS_CACHE_DIR=data/models/cxas
CXAS_DEVICE=cpu
```

| 설정 | 설명 |
|---|---|
| `FIREBASE_PROJECT_ID` | 사용하는 Firebase 프로젝트 ID |
| `FIREBASE_WEB_API_KEY` | 이메일·비밀번호 로그인 요청에 사용하는 웹 API 키 |
| `GOOGLE_APPLICATION_CREDENTIALS` | Firebase Admin SDK 서비스 계정 JSON 경로 |
| `FILE_STORAGE_ROOT` | 실제 원본·처리 결과 파일 저장 경로 |
| `CXAS_CACHE_DIR` | CXAS 모델 가중치 저장 경로 |
| `CXAS_DEVICE` | `cpu`, `cuda`, `mps`, `auto`; 기본값 `cpu` |

설정 파일은 프로젝트 루트의 `.env`에서 읽고, 이미 설정된 환경변수는 덮어쓰지 않습니다.
인증키·영상 저장소·모델 캐시의 상대 경로는 프로젝트 루트를 기준으로 해석합니다.
서비스 계정 키를 다른 위치에 두었다면 실제 경로로 변경합니다.
`.env`, 서비스 계정 키, 영상 파일과 모델 가중치는 Git에 올리지 않습니다.
Firebase Storage는 사용하지 않습니다.

### 3. 초기 업무 데이터 준비

환경변수를 설정해도 사용자·환자·진료과 데이터가 자동 생성되지는 않습니다.

- **로그인 계정:** Firebase Authentication에 이메일·비밀번호 계정을 준비합니다.
- **사용자 프로필:** Firestore의 `users/{Firebase UID}`에 `name`, `role`, `department_id` 등을 설정합니다. 역할 값은 위 표의 대문자 값을 사용합니다.
- **환자:** `patients/{patient_id}`에 환자 정보를 준비합니다. 주요 필드는 `name`, `birth_date`(`YYYY-MM-DD`), `sex`입니다.
- **진료과:** `departments/{department_id}`에 `name`을 설정하고, 등록 담당자 프로필의 `department_id`를 해당 문서 ID와 일치시킵니다.

현재 검사 등록은 입력한 환자번호로 Firestore의 기존 환자를 조회합니다.
DICOM 내부 환자 정보로 환자를 자동 생성하지 않으며, 환자번호를 DICOM의 PatientID와 비교하지 않습니다.
`data/samples/`는 실제 DB가 아니며 자동으로 Firestore에 등록되지 않습니다.
전체 필드 정의는 [src/models.py](src/models.py)를 참고합니다.

### 4. 앱 실행

```bash
python -m streamlit run app.py
```

기본 접속 주소는 `http://localhost:8501`입니다.

## 영상 등록과 저장

검사 등록 화면은 `.dcm` 파일을 받으며, 파일 하나당 최대 크기는 20 MiB입니다.
영상 디코더와 저장 서비스는 DICOM·PNG·JPEG를 지원합니다.
DICOM은 단일 프레임 회색조 영상(`MONOCHROME1`, `MONOCHROME2`)을 대상으로 하며,
압축 방식에 따라 추가 디코딩 라이브러리가 필요할 수 있습니다.

```text
data/storage/
└── cases/{case_id}/files/{file_id}.{확장자}
```

- 실제 영상 파일은 `FILE_STORAGE_ROOT` 아래에 저장합니다.
- Firestore에는 파일 메타데이터와 `storage_path` 상대 경로를 저장합니다.
- 원본과 결과는 다른 파일 ID를 사용하고, 처리 결과는 PNG로 저장합니다.
- 결과 미리보기와 저장은 별도입니다. `처리 결과 저장`을 눌러야 결과 파일과 처리 기록이 저장됩니다.
- 다른 PC나 서버로 옮길 때 기존 영상을 열려면 저장 디렉터리도 같은 상대 경로 구조로 이전해야 합니다.
- Firestore 문서만 복사하거나 Git 코드를 내려받는 것으로 영상 파일이 이전되지는 않습니다.

## AI 폐 분할 — CXAS

영상 뷰어의 **영상처리 → Segmentation · AI 폐 분할**에서 실행합니다.
TorchXRayVision 1.5.7의 CXAS U-Net / ResNet-50 사전학습 모델을 사용하고,
159개 해부학적 출력 중 `lung` 채널을 추출합니다.

- 대상: 흉부 정면 X선 영상
- **폐 영역 영상:** 폐 안의 원본 픽셀을 유지하고 나머지를 검게 표시
- **이진 마스크:** 폐 영역을 흰색, 나머지를 검은색으로 표시
- 임계값 기본값: `0.5`; 낮추면 포함 영역이 늘고 높이면 줄어듦
- 모델 입력: 512 × 512; 출력은 원본 영상 크기로 복원
- 최초 실행 시 약 294 MB 가중치를 다운로드하고 SHA-256 검증
- 추론은 앱 실행 서버에서 수행하며, CPU 실행 지원

배포 전에 모델을 미리 다운로드할 수 있습니다.

```bash
python -m src.processing.segmentation --download
```

`CXAS_DEVICE=auto`는 CUDA 사용 가능 시 CUDA를, 그렇지 않으면 CPU를 선택합니다.
Apple Silicon에서 MPS를 사용하려면 `mps`를 지정합니다.

모델 출처:

- [CXAS 프로젝트](https://github.com/ConstantinSeibold/ChestXRayAnatomySegmentation)
- [TorchXRayVision 모델 문서](https://mlmed.org/torchxrayvision/models.html)
- [사용한 모델 래퍼](https://github.com/mlmed/torchxrayvision/blob/main/torchxrayvision/baseline_models/chestx_anatomy/__init__.py)

사용한 래퍼는 CXAS 모델과 가중치의 라이선스를 Creative Commons Attribution-NonCommercial-ShareAlike로 표기합니다.

## JCloud 배포 준비

배포 대상은 JCloud Ubuntu 서버이며, 배포 코드는 `main`을 기준으로 받습니다.
아래는 수동 실행 확인 절차입니다. systemd 서비스와 Nginx·HTTPS 설정 파일은 현재 저장소에 포함되어 있지 않습니다.

### 서버 패키지 설치

서버에서 Git과 Python 가상환경 도구를 준비하고 코드를 내려받습니다.
이미 저장소가 있다면 해당 폴더에서 변경 사항을 확인한 뒤 `main`을 최신 상태로 갱신합니다.

```bash
sudo apt update
sudo apt install -y git python3-venv

git clone --branch main https://github.com/jikim08/pacs-lab.git
cd pacs-lab
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --no-cache-dir --upgrade pip

python -m pip install --no-cache-dir \
  torch==2.9.1 torchvision==0.24.1 \
  --index-url https://download.pytorch.org/whl/cpu

python -m pip install --no-cache-dir \
  -r requirements.txt "streamlit==1.67.0"
```

맥이나 다른 PC의 `.venv`를 서버로 복사하지 않고 서버에서 새로 생성합니다.
CPU 서버에는 CPU용 PyTorch를 먼저 설치하고 캐시를 남기지 않아 디스크 사용량을 줄입니다.

### 설정·파일 이전 및 실행 확인

1. 서버에 `.env`와 서비스 계정 JSON을 별도로 준비합니다.
2. `FILE_STORAGE_ROOT`를 실제 사용할 저장 디렉터리로 지정합니다. 별도 영구 볼륨을 사용한다면 마운트된 경로를 확인합니다.
3. 기존 검사의 영상을 사용할 경우 로컬 저장소 파일도 이전합니다.
4. `python -m src.processing.segmentation --download`로 모델 가중치를 준비합니다.
5. 아래 명령으로 앱을 실행합니다.

```bash
python -m streamlit run app.py \
  --server.address=127.0.0.1 \
  --server.port=8501 \
  --server.headless=true
```

내 PC의 별도 터미널에서 SSH 터널을 열면 외부 공개 전에 접속할 수 있습니다.
키 파일·사용자·서버 주소는 실제 접속 정보로 바꿉니다.

```bash
ssh -i /path/to/jcloud.pem \
  -L 8502:127.0.0.1:8501 ubuntu@SERVER_ADDRESS
```

내 PC 브라우저에서 `http://localhost:8502`로 접속합니다.
공개 운영 시에는 systemd 자동 실행, Nginx의 WebSocket 프록시, HTTPS와 JCloud 외부 접속 설정을 구성해야 합니다.

### 운영 시 확인할 사항

- Firebase 통신과 최초 모델 다운로드에 서버의 외부 네트워크 연결이 필요합니다.
- AI 추론 시 메모리 사용량과 설치·영상 저장 후 디스크 여유 공간을 확인합니다.
- 로그인 세션은 서버 프로세스 메모리에 저장되고 로그인 시점부터 최대 8시간 유지됩니다. 앱 프로세스 재시작 시 다시 로그인해야 합니다.
- 현재 세션 저장소는 프로세스 간 공유되지 않으므로 초기 배포는 Streamlit 프로세스 하나로 구성합니다.
- GitHub 병합만으로 서버 코드가 자동 갱신되지 않습니다. 서버에서 코드 갱신, 변경된 의존성 설치 및 앱 재시작이 필요합니다.
- 로그인 → 검사 등록 → 담당자 배정 → 영상 조회·처리 → 결과·리포트 저장 → 검토 완료 흐름을 배포 환경에서 확인합니다.

## 현재 연결 범위

`app.py`에는 로그인, 검사 목록, 검사 등록·수정, 검토 배정, 영상 뷰어가 연결되어 있습니다.
검사 목록에서 수정할 검사를 선택하면 기존 정보와 원본 영상 목록을 수정 화면에 전달합니다.
등록 담당자가 본인이 등록한 미배정 검사의 검사명과 원본 영상을 수정할 수 있으며,
환자와 검사 장비는 유지합니다. 수정 저장 또는 취소 후 검사 목록으로 돌아갑니다.
배포 완료 여부와 테스트 통과 여부는 별도로 확인해야 합니다.

## 테스트

`tests/`에 권한, 검사 등록·검색, DICOM 디코딩, 영상 처리·저장 등의 단위 테스트가 있습니다.
가상환경에 의존성을 설치한 뒤 다음 명령으로 실행할 수 있습니다.

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

실제 Firebase 연동과 JCloud 배포 환경의 업무 흐름은 별도로 확인합니다.

## Git 협업

| 브랜치 | 용도 | 병합 대상 |
|---|---|---|
| `main` | 배포 기준 | — |
| `develop` | 개발 기능 통합 | `main` |
| `feature/*`, `feat/*` | 기능 개발 | `develop` |
| `fix/*` | 오류 수정 | `develop` |
| `hotfix/*` | 배포 버전 긴급 수정 | `main`, `develop` |

- 작업 브랜치는 최신 `develop`에서 생성하고 PR로 병합합니다.
- `main`, `develop`에 직접 푸시하거나 공유 브랜치에 강제 푸시하지 않습니다.
- 기능 작업 PR은 Squash merge, `develop → main` 배포 PR은 merge commit을 사용합니다.
- 작성자 외 1명 이상의 승인을 받고, 충돌과 검증 실패를 해결한 뒤 병합합니다.
- PR에는 변경 내용, 실제 수행한 검증, 추가 설정과 제한 사항을 기록합니다.
- 커밋 형식은 `type(scope): 작업 내용`이며 scope는 선택 사항입니다.

## 설계 문서

- [프로젝트 계획](docs/01_Project_Plan.md)
- [요구사항 정의](docs/02_Requirements_SRS.md)
- [업무 흐름과 권한](docs/03_Workflow_RBAC.md)
- [아키텍처와 데이터](docs/04_Architecture_Data.md)
- [파일 구성](docs/05_File_Architecture.md)

설계 문서에는 초기 계획이 포함될 수 있습니다. 현재 연결 범위와 실제 파일·함수는 소스 코드와 함께 확인합니다.
