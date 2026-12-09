# 파일 구조 설계서

> 버전: v2.0 · 개정일: 2026-12-03
> 기준: `main` 최신 구현(`ccfa920`, PR #54 머지 시점). 이후 변경 사항은 추가로 반영한다.

## 1. 구성 원칙

Streamlit 화면이 Python Service 함수를 직접 호출하는 단일 앱 구조다. 별도 HTTP API 서버는 두지 않는다.

```text
app.py ─▶ ui ─▶ services ─▶ repositories ─▶ Firestore / 파일 저장소
                   │
                   └──▶ processing (Firebase에 의존하지 않는 계산)
```

| 계층 | 위치 | 책임 |
|---|---|---|
| 진입점 | `app.py` | 로그인 확인, 권한별 화면 목록 구성, 화면 전환 |
| UI | `src/ui/` | 화면 구성, 입력 수집, 결과 표시, Service 호출 |
| 인증 | `src/auth/` | Firebase 로그인, 토큰 검증·갱신, 로그인 세션 유지 |
| Service | `src/services/` | 권한·입력·상태 검사, 처리 순서 조정, 실패 시 정리 |
| Processing | `src/processing/` | 영상 디코딩·인코딩, 알고리즘, ROI·거리 계산, 폐 분할 |
| Repository | `src/repositories/` | Firestore 문서와 파일 저장소의 저장·조회·삭제 |
| 공통 | `src/*.py` | 설정, 데이터 구조, 예외, Firebase 연결 |

## 2. 디렉터리 구조

```text
pacs-lab/
├── app.py                          # 앱 실행, 로그인 확인, 권한별 화면 연결, 영상 뷰어 서비스 연결
│
├── src/
│   ├── config.py                   # 환경변수, 허용 확장자(png·jpg·jpeg·dcm), 업로드 제한(20MB), 저장 경로, CXAS 설정
│   ├── models.py                   # 공통 데이터 구조(TypedDict), 사용자 역할, 케이스 상태
│   ├── exception.py                # 공통 예외 (AppError 하위: NotFound, PermissionDenied, Authentication, Validation, Conflict, Storage)
│   ├── firebase_client.py          # Firebase Admin 초기화, Firestore 클라이언트 제공
│   │
│   ├── ui/
│   │   ├── login.py                # 로그인 화면
│   │   ├── case_list.py            # 검사 목록: 상태 카드, 검색 조건, 검사 표, 상세 패널, 내 담당 탭
│   │   ├── case_register.py        # 검사 등록·수정: 환자 조회, 검사 정보 입력, 원본 영상(DICOM 등) 첨부
│   │   ├── case_detail.py          # 영상 뷰어 본문: 환자·검사 정보, 원본 선택, 영상처리, 결과 비교, ROI 분석, 처리 이력, 메모·리포트
│   │   ├── review_assign.py        # 검토 배정: 미배정/배정 완료 검사, 담당자 배정, 검토자 업무 현황
│   │   └── components/
│   │       ├── layout.py           # 공통 틀: 사이드바 메뉴(권한별), 상단 바, 로그아웃 확인
│   │       ├── user.py             # 로그인 사용자 정보와 역할 표시
│   │       ├── exam_list.py        # 검사 목록 데이터 변환·캐시 (검사 목록·검토 배정 화면 공용)
│   │       ├── image_viewer.py     # 영상 표시, 확대·축소·이동·초기화, ROI 선택, 거리 측정, 히스토그램
│   │       └── widgets.py          # 서버 시각(한국 시간), 글자 칸, 아이콘, 등록일 달력 계산
│   │
│   ├── auth/
│   │   ├── firebase_auth.py        # 이메일·비밀번호 로그인, ID 토큰 검증과 갱신
│   │   ├── session.py              # Streamlit 로그인 상태 유지, 현재 사용자 조회, 로그아웃
│   │   └── session_store.py        # 새로고침 후 로그인 복원을 위한 서버 메모리 세션 (8시간)
│   │
│   ├── services/
│   │   ├── access_policy.py        # 역할·케이스 담당 여부·케이스 상태에 따른 권한 검사
│   │   ├── case.py                 # 케이스 등록·수정·목록·상세·검색 (환자·진료과 존재 확인)
│   │   ├── image.py                # 원본 영상 업로드·추가·삭제·조회·다운로드, 중복(SHA-256) 확인, 실패 시 정리
│   │   ├── processing.py           # 영상처리 미리보기·결과 저장, ROI 분석, 처리 이력 조회
│   │   └── review.py               # 담당자 배정, 검토 시작·완료, 메모·리포트 저장, 변경 이력
│   │
│   ├── processing/
│   │   ├── image_io.py             # PNG·JPEG·DICOM 디코딩, 손상 확인, 픽셀 간격 읽기, PNG 인코딩
│   │   ├── algorithm.py            # 영상처리 알고리즘: CLAHE(명암 개선), Median(노이즈 제거), Canny(경계 검출)
│   │   ├── roi.py                  # ROI 추출, 평균·분산·히스토그램, 두 점 사이 거리
│   │   └── segmentation.py         # 폐 분할: CXAS 사전학습 U-Net/ResNet-50 (가중치 자동 다운로드)
│   │
│   └── repositories/
│       ├── user.py                 # 사용자 조회, 검토 담당자 목록
│       ├── case.py                 # 케이스 저장·수정·조회·검색 (케이스 ID 생성 포함)
│       ├── patient.py              # 환자 존재 확인과 조회 (여러 명 일괄 조회 포함)
│       ├── department.py           # 진료과 존재 확인과 조회
│       ├── image.py                # files 문서(원본·결과 파일 메타데이터) 저장·조회·삭제
│       ├── processing.py           # 처리 결과(processing_results) 저장·조회, 결과 파일과 함께 저장
│       ├── review.py               # 담당자 배정, 검토 기록(메모·리포트), 변경 이력, 서버 시각 조회
│       └── file_storage.py         # 실제 파일 저장·읽기·삭제 (FILE_STORAGE_ROOT 기준, 경로 조작 차단)
│
├── assets/
│   └── style.css                   # 화면 스타일
│
├── data/
│   ├── samples/
│   │   ├── images/                 # 공개 샘플 영상
│   │   ├── cases.json              # 시연용 모의 케이스
│   │   └── README.md               # 샘플 출처와 이용 조건
│   ├── storage/                    # 로컬 파일 저장소 (실행 시 생성, Git 제외)
│   └── models/                     # CXAS 가중치 캐시 (실행 시 생성, Git 제외)
│
├── tests/                          # unittest, Firestore 없이 Mock으로 실행
│   ├── test_access_policy.py       # 역할·담당 여부별 권한 검사
│   ├── test_case_register.py       # 케이스 등록·상세 조회
│   ├── test_case_search.py         # 케이스 검색·필터
│   ├── test_case_service.py        # 케이스 서비스 (수정 등)
│   ├── test_image_access.py        # 영상 조회·다운로드의 케이스별 권한
│   ├── test_dicom_image_io.py      # DICOM 디코딩
│   ├── test_processing.py          # 영상 변환과 알고리즘 처리
│   ├── test_processing_repository.py # 처리 결과 저장소 규격
│   ├── test_viewer_result_storage.py # 처리 결과 저장 흐름
│   └── test_reviewer_list.py       # 검토 담당자 목록 (저장소 → 서비스 → 화면)
│
├── docs/
│   ├── 01_Project_Plan.md          # 프로젝트 기획서
│   ├── 02_Requirements_SRS.md      # 통합 기능 명세서
│   ├── 03_Workflow_RBAC.md         # 유스케이스·업무 흐름·권한 명세서
│   ├── 04_Architecture_Data.md     # Firestore DB 설계서
│   └── 05_File_Architecture.md     # 파일 구조 설계서 (이 문서)
│
├── .env.example                    # 환경변수 예시 (Firebase, 저장 경로, CXAS)
├── .gitignore
├── requirements.txt                # streamlit, firebase-admin, opencv, pydicom, torch, torchxrayvision 등
└── README.md                       # 프로젝트 소개, 설치, 실행
```

서비스 계정 키(`service-account.json`)와 `.env`는 저장소에 포함하지 않는다.

## 3. 화면 구성

`app.py`는 로그인 후 `layout.allowed_screens`로 사용자 권한에 맞는 화면만 메뉴에 보여 준다.

| 화면 | 파일 | 주요 사용자 |
|---|---|---|
| 로그인 | `ui/login.py` | 전체 |
| 검사 목록 | `ui/case_list.py` | 전체 (검토 담당자는 내 담당 탭) |
| 검사 등록·수정 | `ui/case_register.py` | 등록 담당자 (REGISTRAR). 검사 목록의 수정 버튼에서 수정 모드로 연결(PR #52) |
| 검토 배정 | `ui/review_assign.py` | 관리자 (ADMIN) |
| 영상 뷰어 | `ui/case_detail.py` + `components/image_viewer.py` | 전체 (케이스 접근 권한은 Service에서 검사) |

## 4. 계층 간 규칙

- UI는 Firestore와 파일 저장소에 직접 접근하지 않고 Service를 호출한다.
- 권한 판단은 `services/access_policy.py`에 모으고, 각 Service가 작업 전에 호출한다. UI의 메뉴·버튼 숨김은 보조 수단이다.
- Repository는 저장·조회만 하고 권한·화면 로직을 갖지 않는다.
- `processing/`은 NumPy 배열을 입력·출력하는 계산 함수로, Firebase와 권한 검사에 의존하지 않는다.
- 파일 저장소 접근은 `repositories/file_storage.py`의 `save_file`·`read_file`·`delete_file`로만 한다. 저장소를 바꿀 때는 이 파일 내부만 교체한다.
- 예외는 `src/exception.py`의 공통 예외를 사용하고, `app.py`가 마지막에 `AppError`를 받아 화면에 표시한다.

## 5. 초기 설계 대비 변경

| 초기 설계 | 최종 구현 | 이유 |
|---|---|---|
| `ui/admin.py` | `ui/review_assign.py` | 관리 화면을 검토 배정·업무 현황 화면으로 구체화 |
| `ui/components/sidebar.py` | `ui/components/layout.py` | 사이드바·상단 바·로그아웃을 하나의 공통 틀로 통합 |
| — | `ui/components/exam_list.py`, `user.py`, `widgets.py` | 여러 화면이 함께 쓰는 데이터 변환·사용자 정보·도우미 분리 |
| — | `auth/session_store.py` | 새로고침 후 로그인 유지 |
| `processing/algorithms.py` | `processing/algorithm.py` | 파일 이름 확정 |
| — | `processing/segmentation.py` | 특화 기능(폐 분할) 추가 |
| `exceptions.py` | `exception.py` | 파일 이름 확정 |
| `scripts/seed_demo_data.py` | 미포함 | 시드 스크립트를 저장소에 두지 않음 |
| `.streamlit/config.toml` | 미포함 | 기본 설정 사용 |
| `tests/fixtures/`, `test_review.py`, `test_input_validation.py` | 기능별 테스트 10개 | 입력 검증은 각 기능 테스트에 포함 |
| `docs/design.md` 등 4개 | `docs/01~05` 5개 | 문서 단위를 기획·명세·흐름·DB·파일 구조로 구분 |
