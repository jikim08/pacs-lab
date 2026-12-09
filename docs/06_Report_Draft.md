# 교육용 웹 PACS 프로토타입 — Term Project 보고서 (뼈대)

> 뼈대 작성일: 2026-12-07 · 기준 커밋: `main` `ccfa920` (PR #54) · 저장소: https://github.com/jikim08/pacs-lab · 배포: http://s.jedutools.io:20184/
> 목차는 안내문 12쪽 필수 구성(01~06)의 번호·제목을 유지하고, 안내문 2~10쪽 요구를 각 장에 배치했다. 목표 분량 약 29쪽(부록 제외).
>
> **절마다 표기:** `쓸 내용`(무엇을 쓸지) · `근거`(docs·코드 위치) · `자료`(준비 상태)
> **자료 상태:** ✅ 있음 · 🧪 실험 필요 · 📷 그림·캡처 필요 · 👥 팀원 자료 대기 · ⏳ 구현·작업 후
> 코드 줄 번호는 `ccfa920` 기준. 최종본 작성 직전에 다시 확인한다.
> `초안` 블록은 이전 초안에서 옮긴 문장·표로, 그대로 쓰거나 다듬는다.

---

## 표지 · 요약 · 목차 (2쪽)

- **쓸 내용**
  - 표지: 과목·분반, 프로젝트명, 팀명, 팀원(이름·학번), 제출일
  - 요약(핵심 결과 한눈에): 한 문단 소개 + 표 1개
    - 구현 현황(기능 명세 57개 중 구현 수), 배포 URL, 제출 커밋 SHA
    - 알고리즘 3종(CLAHE·Median·Canny), 특화 기능 2종(폐 분할·거리 측정)
    - 테스트 결과(통과 수), 시연 영상 링크
  - 목차
- **자료:** 👥 팀 정보 · ⏳ 최종 SHA·테스트 수·영상 링크

---

## 01. 문제와 업무 흐름 (3쪽)

### 1.1 프로젝트 개요와 목표

- **쓸 내용:** 공개 영상과 모의 케이스로 등록 → 배정 → 검토 → 처리 → 기록을 잇는 교육용 웹 PACS. 결과는 교육용이며 진단 근거가 아님.
- **근거:** `docs/01_Project_Plan.md` 1절
- **자료:** ✅

### 1.2 대상 사용자와 영상 활용의 불편

- **쓸 내용:** 역할 3종의 업무와 불편 표 → 특화 기능 동기 2문단(04장으로 연결)
- **근거:** `docs/03_Workflow_RBAC.md` 1절, 안내문 6쪽
- **자료:** ✅ (팀 의도와 맞는지 확인)

> 초안
>
> | 사용자 | 역할 코드 | 업무 | 불편 |
> |---|---|---|---|
> | 등록 담당자 | `REGISTRAR` | 검사(케이스) 접수, 원본 영상 등록 | 같은 영상의 중복 등록, 잘못된 형식·손상 파일 접수 |
> | 관리자 | `ADMIN` | 검토 담당자 배정, 진행 현황 확인 | 담당자별 남은 업무 파악, 동시에 배정할 때 충돌 |
> | 검토 담당자 | `REVIEWER` | 영상 열람·처리·분석, 메모·리포트, 검토 완료 | 처리 설정과 결과가 흩어져 재현이 어려움, 폐 영역을 직접 찾아야 함, 길이를 픽셀로만 알 수 있음 |
>
> 팀은 검토 담당자가 흉부 X선을 볼 때 겪는 두 가지 불편에 집중했다.
>
> 첫째, **폐 영역을 따로 보기 어렵다.** 폐렴 등 폐 안의 음영을 확인하려면 폐 영역에 시선을 집중해야 하지만, 흉부 X선에는 갈비뼈·심장·횡격막·배경이 함께 찍혀 있다. 기본 뷰어의 ROI는 사각형이라 불규칙한 폐 경계를 따라갈 수 없고, 좌우 폐를 보려면 여러 번 지정해야 한다. 지정 위치가 사람마다, 매번 달라 같은 영상을 다시 봐도 같은 영역을 재현하기 어렵다.
>
> 둘째, **영상 위 길이를 실제 크기로 알 수 없다.** 화면에서는 픽셀 수만 알 수 있고, 픽셀 하나의 실제 크기(픽셀 간격)는 영상마다 다르다. mm로 환산하려면 DICOM 태그를 따로 열어 계산해야 한다.
>
> 이를 해결하기 위해 사전학습 모델로 폐 영역을 한 번에 분리하는 **폐 분할(SPEC-01)**과, DICOM 픽셀 간격으로 두 점 사이 거리를 mm로 보여 주는 **거리 측정(SPEC-02)**을 특화 기능으로 구현했다(04장).

### 1.3 PACS 구현 범위와 지원 형식

- **쓸 내용:** 구현 범위·제외 범위, 지원 형식, **DICOM·장비 연동 범위 명시**(안내문 1쪽), 모의 데이터·교육용 결과 표시(안내문 7쪽)
- **근거:** `docs/02_Requirements_SRS.md` 2절, `src/config.py` 31~33행(확장자·20MB), `src/ui/case_register.py` 48행(등록 화면 DICOM)
- **자료:** ✅

> 초안
>
> | 구분 | 범위 |
> |---|---|
> | 구현 | 영상 저장·검색·조회, 이미지 뷰어, 영상처리 3종 + 폐 분할, ROI 분석, 검토 상태·메모·리포트·이력, 특화 기능 2종 |
> | 지원 형식 | 등록 화면은 DICOM(`.dcm`, 단일 프레임 회색조 8/16비트), 20MB 이하. 업로드 서비스와 뷰어는 PNG·JPEG도 처리. 처리 결과는 PNG |
> | DICOM 범위 | 파일 업로드·픽셀 디코딩·픽셀 간격(mm) 읽기. DICOM 네트워크(C-STORE 등)·장비 연동·메타데이터 자동 입력은 제외 |
> | 데이터 | 공개 흉부 X선 영상(RSNA)과 모의 환자·케이스. 실제 환자정보 미사용 |

### 1.4 요구사항

- **쓸 내용:** 7개 영역 + 특화 기능 기능 수, P0/P1 기준, 구현 현황 표, 미구현 사유
- **근거:** `docs/02_Requirements_SRS.md` 12.1절
- **자료:** ⏳ AUTH-04·CASE-08 구현 후 표 갱신

> 초안 (12/06 기준)
>
> | 영역 | 기능 수 | 구현 | 부분 | 미구현 |
> |---|---|---|---|---|
> | 사용자·권한 (AUTH) | 6 | 4 | 1 | 1 |
> | 케이스 관리 (CASE) | 9 | 6 | 1 | 2 |
> | 의료영상 관리 (FILE) | 8 | 8 | 0 | 0 |
> | 뷰어 (VIEW) | 8 | 8 | 0 | 0 |
> | 영상처리 (PROC) | 9 | 9 | 0 | 0 |
> | 검토 (REV) | 9 | 8 | 0 | 1 |
> | 현황·기록 (HIST) | 6 | 5 | 1 | 0 |
> | 특화 기능 (SPEC) | 2 | 2 | 0 | 0 |
>
> 미구현: AUTH-04 역할 관리, CASE-08 조회 전용 권한, CASE-09 케이스 삭제, REV-08 재검토. AUTH-04·CASE-08은 P0로 유지하고 마감 전 구현 예정. CASE-06 검사 수정은 PR #52로 연결 완료(표 갱신 필요).

### 1.5 업무 흐름과 상태전이도

- **쓸 내용:** 전체 업무 흐름, 상태전이도(**실행 주체·조건 표시**, 안내문 3쪽), 상태별 허용 동작 표
- **근거:** `docs/03_Workflow_RBAC.md` 4절, `src/services/review.py` `assign_reviewer` 205행·`start_review` 264행·`complete_review` 292행
- **자료:** 📷 상태전이도 그림

> 초안
>
> ```text
> 케이스 등록 → 원본 업로드 → 담당자 배정 → 검토 시작 → 영상처리·ROI 분석 → 결과 저장 → 메모·리포트 → 검토 완료 → 기록 조회
> ```
>
> | 전이 | 실행 주체 | 조건 | 기록 |
> |---|---|---|---|
> | (등록) → 미배정 | REGISTRAR | 환자·진료과 존재, 필수값 | `cases.created_at` |
> | 미배정 → 배정 완료 | ADMIN | 대상이 REVIEWER | 상태·배정 이력 |
> | 배정 완료 → 배정 완료 (재배정) | ADMIN | 다른 REVIEWER | 배정 이력 |
> | 배정 완료 → 검토 중 | 배정된 REVIEWER | 본인 배정 | 상태 이력 |
> | 검토 중 → 검토 완료 | 배정된 REVIEWER | 리포트 1건 이상 | 상태 이력 |
>
> ```mermaid
> flowchart LR
>     U[미배정] -->|ADMIN 배정| A[배정 완료]
>     A -->|ADMIN 재배정| A
>     A -->|담당자 검토 시작| R[검토 중]
>     R -->|담당자 검토 완료 / 리포트 필요| D[검토 완료]
> ```
>
> 상태별 허용 동작 표 `[작성: 미배정=등록자 수정 / 배정 완료=재배정·검토 시작 / 검토 중=처리·메모·리포트·완료 / 검토 완료=조회만]`

---

## 02. 서비스·데이터 설계와 핵심 기능 (8.5쪽)

### A. 설계

### 2.1 시스템 구성도

- **쓸 내용:** 브라우저 → JCloud(Streamlit) → Firebase Auth·Firestore·서버 파일 저장소. 별도 API 서버 없이 UI가 Service를 직접 호출. 안내문 7쪽 구성과 대응
- **근거:** `docs/05_File_Architecture.md` 1·4절
- **자료:** 📷 구성도 그림

> 초안
>
> ```text
> 사용자 브라우저 ──▶ JCloud: Streamlit 앱 (app.py → ui → services → repositories / processing)
>                                    │                         │
>                                    ▼                         ▼
>                      Firebase Authentication      Cloud Firestore (10개 컬렉션)
>                                                   서버 파일 저장소 (FILE_STORAGE_ROOT)
> ```

### 2.2 기술 선택 이유

- **쓸 내용:** 기술별 선택 이유 표
  - Streamlit: Python만으로 화면·처리 구현, 팀 역량
  - Firebase Auth: 안내문 지정, 토큰 기반 로그인
  - Firestore: 안내문 지정. 초기 PostgreSQL 설계에서 전환(컬렉션·문서 ID 참조로 재설계)
  - 파일 저장: Firestore에는 메타데이터만, 영상은 서버 파일 저장소. `file_storage.py`만 바꾸면 Firebase Storage로 전환 가능
  - OpenCV·pydicom·torchxrayvision: 검증된 라이브러리
- **근거:** `docs/01_Project_Plan.md` 3절, `docs/04_Architecture_Data.md` 10절
- **자료:** ✅

### 2.3 계층 구조와 코드 구성

- **쓸 내용:** 계층별 책임 표, 의존 방향(ui → services → repositories), Processing은 Firebase에 의존하지 않는 순수 함수
- **근거:** `docs/05_File_Architecture.md` 2·4절
- **자료:** ✅ (`app.py` 계층 정리 U-3 반영 여부 확인 ⏳)

> 초안
>
> | 계층 | 위치 | 책임 |
> |---|---|---|
> | UI | `src/ui/` | 화면, 입력, 결과 표시, Service 호출 |
> | 인증 | `src/auth/` | Firebase 로그인, 토큰 검증·갱신, 세션 복원 |
> | Service | `src/services/` | 권한·입력·상태 검사, 처리 순서, 실패 정리 |
> | Processing | `src/processing/` | 디코딩, 알고리즘, ROI·거리, 폐 분할 (Firebase 비의존) |
> | Repository | `src/repositories/` | Firestore·파일 저장소 접근 |

### 2.4 Firestore 구조 + 안내문 데이터 항목 대응표

- **쓸 내용:** 컬렉션 10개 표, 관계도, **안내문 7쪽 데이터 항목 → 컬렉션·필드 대응표**
- **근거:** `docs/04_Architecture_Data.md` 2~4절
- **자료:** 📷 컬렉션 관계도

> 초안 — 컬렉션
>
> | 컬렉션 | 문서 ID | 주요 필드 |
> |---|---|---|
> | `users` | Firebase UID | name, role, department_id |
> | `departments` | 진료과 ID | name |
> | `patients` | 환자 ID | name, birth_date, sex |
> | `cases` | `C-0001` 순번 | patient_id, department_id, exam_type, exam_info, created_by, status, created_at |
> | `counters` | `cases` | next |
> | `case_assignees` | 케이스 ID | user_id, assigned_by, assigned_at |
> | `review_records` | UUID | case_id, kind(MEMO/REPORT), content, author_id, file_id, processing_result_id, created_at |
> | `case_history` | UUID | case_id, kind, before_value, after_value, changed_by, created_at |
> | `processing_results` | UUID | case_id, processing_type_id, algorithm_version, parameters, input_file_id, performed_by, roi, statistics, started_at, completed_at |
> | `files` | UUID | case_id, processing_result_id, kind(ORIGINAL/RESULT), storage_path, content_type, size_bytes, sha256, uploaded_by |
>
> 초안 — 안내문 데이터 항목 대응
>
> | 안내문 항목 | 요구 정보 | 저장 위치 |
> |---|---|---|
> | 케이스 | 모의 ID, 검사 구분, 등록일, 담당자, 상태 | `cases`(id·exam_type·created_at·status) + `case_assignees`(user_id) |
> | 영상 | 케이스 ID, 원본 위치, 형식·크기, 등록자·시간 | `files`(case_id·storage_path·content_type·size_bytes·uploaded_by·created_at) |
> | 처리 이력 | 영상 ID, 알고리즘·버전, 파라미터, ROI, 결과 위치·특징값, 실행자·시간 | `processing_results`(input_file_id·processing_type_id·algorithm_version·parameters·roi·statistics·performed_by·completed_at) + 결과 `files` |
> | 메모·리포트 | 케이스·영상·처리 이력 연결, 내용, 작성자·시간, 변경 기록 | `review_records`(case_id·file_id·processing_result_id·content·author_id·created_at), 수정은 새 기록 추가 |
> | 사용자·권한 | UID, 역할, 담당 범위 | `users`(role) + `case_assignees` |

### 2.5 영상 저장 방식

- **쓸 내용:** 저장 경로 규칙, 원본 보존(덮어쓰기 금지), **파일 검증(확장자·크기·디코딩 손상 확인)**, SHA-256 중복 방지, 경로 조작 차단, **영구 저장과 재시작 후 재조회**(안내문 7쪽)
- **근거:** `src/services/image.py` `upload_original_image` 73행·`file_sha256` 58행, `src/repositories/file_storage.py`, `src/processing/image_io.py` `decode_image` 48행
- **자료:** ✅ / ⏳ 서버 실제 저장 경로·재시작 확인 결과

> 초안
>
> - 원본은 변환 없이 `cases/{case_id}/files/{file_id}.{ext}`에, 처리 결과는 PNG로 같은 폴더에 별도 파일로 저장한다. 원본은 덮어쓰지 않는다.
> - Firestore `files`에는 경로·형식·크기·업로더·SHA-256만 저장한다. SHA-256으로 같은 영상의 중복 등록을 막는다.
> - 저장소 접근은 `src/repositories/file_storage.py`의 `save_file`·`read_file`·`delete_file`로만 하며, 경로 조작(`..`)을 차단한다.
> - 배포 환경에서는 JCloud 서버 파일시스템의 `FILE_STORAGE_ROOT` 아래에 저장한다. `[서버 경로, 재시작 후 재조회 결과]`

### 2.6 역할별 접근 권한과 검사 위치

- **쓸 내용:** 권한 매트릭스, 검사 함수와 위치, **화면 숨김과 별개로 Service에서 재검사**(Admin SDK는 Security Rules를 거치지 않음, 안내문 3쪽), 권한 없음은 `PermissionDeniedError`
- **근거:** `src/services/access_policy.py` `require_case_registration` 8행·`require_case_access` 87행·`require_case_processing` 104행·`require_case_review` 117행·`require_case_assignment` 127행
- **자료:** ✅ / ⏳ CASE-08 구현 시 조회 전용 열 추가

> 초안
>
> | 기능 | REGISTRAR | ADMIN | REVIEWER(배정) | REVIEWER(미배정) |
> |---|---|---|---|---|
> | 목록·검색 | O | O | O | O |
> | 등록·업로드·수정(본인·미배정) | O | X | X | X |
> | 상세·영상·기록 조회 | O | O | O | X |
> | 배정·업무 현황 | X | O | X | X |
> | 검토 시작 | X | X | 배정 완료 | X |
> | 영상처리·ROI·메모·리포트 | X | X | 검토 중 | X |
> | 검토 완료 | X | X | 검토 중 + 리포트 | X |

### 2.7 저장 일관성과 동시성

- **쓸 내용:** 안내문 3쪽 "저장 실패 시 결과 파일과 기록이 어긋나는 상황" 대응 표
  - 원본 업로드: 파일 저장 후 메타데이터 실패 → 파일 삭제
  - 처리 결과: `processing_results` + 결과 `files`를 batch로 한 번에
  - 케이스 등록: 순번 발급 트랜잭션(`C-0001`)
  - 검사 수정: 트랜잭션에서 `미배정` 재확인
  - 상태 변경: 이전 상태 확인 + 이력을 한 트랜잭션 → 동시 배정·중복 시작 거부
  - 기록은 덮어쓰지 않고 `create`(같은 ID면 `ConflictError`)
- **근거:** `src/repositories/case.py` `save_case` 27행·`update_case` 77행, `src/repositories/review.py` `change_status_with_history` 156행, `src/repositories/processing.py` `save_processing_result_with_file` 40행
- **자료:** ✅

### B. 핵심 기능 구현

> B의 각 절은 "기능 → 화면 캡처 → 동작 설명 → 코드 위치" 순서로 쓴다.

### 2.8 역할별 화면 흐름

- **쓸 내용:** 로그인 후 역할별 메뉴와 이동 흐름 그림, 화면 목록 표, 세션 유지(새로고침 후 복원, 8시간)
- **근거:** `app.py` `render_page` 166행, `src/ui/components/layout.py`, `src/auth/session.py` `get_current_user` 96행
- **자료:** 📷 화면 흐름 그림

> 초안
>
> | 화면 | 파일 | 사용자 | 주요 기능 |
> |---|---|---|---|
> | 로그인 | `src/ui/login.py` | 전체 | 이메일·비밀번호 로그인 |
> | 검사 목록 | `src/ui/case_list.py` | 전체 | 상태 카드, 검색·필터, 내 담당 탭, 상세 패널 |
> | 검사 등록·수정 | `src/ui/case_register.py` | REGISTRAR | 환자 조회, 검사 정보, 영상 첨부, 본인 미배정 검사 수정 |
> | 검토 배정 | `src/ui/review_assign.py` | ADMIN | 미배정/배정 완료 탭, 배정, 검토자 업무 현황 |
> | 영상 뷰어 | `src/ui/case_detail.py`, `components/image_viewer.py` | 조회 권한자 | 영상 조작, 처리, 비교, ROI, 이력, 메모·리포트 |

### 2.9 케이스·영상 관리

- **쓸 내용:** 환자 조회 등록, 검색(환자명·ID·케이스 ID)과 필터(등록일·장비·상태), 검사 수정(본인·미배정), 업로드 검증과 실패 안내
- **근거:** `src/services/case.py` `create_case` 29행·`update_case` 124행·`search_case_list` 227행, `src/services/image.py` `upload_original_image` 73행
- **자료:** 📷 등록·목록·검색 캡처

### 2.10 이미지 뷰어

- **쓸 내용:** 확대·축소·이동·초기화, 밝기·대비, 원본/결과 나란히 비교, 원본 선택
- **근거:** `src/ui/components/image_viewer.py` `render_images` 156행, `src/ui/case_detail.py`
- **자료:** 📷 뷰어·비교 캡처

### 2.11 검토 업무

- **쓸 내용:** 배정·재배정, 검토자별 업무 현황, 상태 카드와 "내 담당 검사"로 **처리할 업무와 완료된 업무 구분**(안내문 2쪽), 검토 시작·완료(리포트 없으면 완료 불가 안내)
- **근거:** `src/ui/review_assign.py` `reviewer_workload` 159행, `src/services/review.py` 205·264·292행·`get_completion_block_reason` 282행
- **자료:** 📷 배정 화면·상태 카드 캡처

### 2.12 메모·리포트·처리 이력

- **쓸 내용:** 영상별 메모·케이스 리포트(작성자·시간), 수정은 새 기록 추가, 처리 이력에서 **원본·알고리즘·파라미터·ROI 추적**(안내문 4쪽), 이력에서 결과 다시 열기, 배정·상태 변경 이력
- **근거:** `src/services/review.py` `save_memo` 328행·`save_report` 354행, `src/services/processing.py` `list_image_processing_history` 175행·`open_processing_result` 182행
- **자료:** 📷 메모·리포트·이력 캡처

---

## 03. 알고리즘 3종 이상 (6쪽)

### 3.1 알고리즘 선정 기준

- **쓸 내용:** 안내문 4쪽 3분류(명암·분포 / 노이즈·평활화 / 영역·경계)에 각각 1종씩 대응시켜 "파라미터만 바꾼 1종"이 아님을 표로 제시. 폐 분할은 04장 특화 기능으로 따로 다룸
- **근거:** `src/services/processing.py` `_ALGORITHMS`
- **자료:** ✅

> 초안
>
> | 안내문 분류 | 선택 알고리즘 | 처리 목적 |
> |---|---|---|
> | 명암·분포 조정 | CLAHE | 국소 대비 개선 |
> | 노이즈·평활화 | Median Filter | 점 잡음 제거, 경계 보존 |
> | 영역·경계 추출 | Canny | 구조물 경계 검출 |

### 3.2 처리 흐름과 실험 설계

- **쓸 내용**
  - 처리 흐름: 입력(8비트 회색조) → 파라미터 검증 → 미리보기 → 저장 → 이력
  - 실험 설계(안내문 5쪽): **조건이 다른 영상** 2~3장(예: 정상 밝기 / 어두운·저대비 / 잡음 추가), 같은 원본·같은 ROI로 비교
  - ROI 좌표·크기 기록, 특징값(평균·분산·히스토그램), "보기 좋은 화면"이 아니라 수치로 판단
- **근거:** `src/services/processing.py` `create_processing_preview` 75행·`save_processing_preview` 125행, `src/processing/image_io.py` `decode_image` 48행
- **자료:** 🧪 실험 영상 선정

> 실험 영상·ROI 기록 양식
>
> | 영상 ID | 조건 | 크기(px) | ROI (x, y, w, h) | ROI 위치 설명 |
> |---|---|---|---|---|
> | E1 | 정상 밝기 | | | 예) 우측 폐 중간 |
> | E2 | 저대비 | | | |
> | E3 | 잡음 추가 | | | |

### 3.3 CLAHE — 명암 개선

- **쓸 내용:** 원리 · 선택 이유 · 핵심 코드 · 파라미터 · 전후 비교 · ROI 통계 · 결과 해석(효과 있던 조건 / 정보 손실 조건) · 한계
- **근거:** `src/processing/algorithm.py` `apply_clahe` 13행
- **자료:** ✅ 설명 / 🧪 실험

> 초안
>
> | 항목 | 내용 |
> |---|---|
> | 원리 | 영상을 타일로 나누어 타일별 히스토그램 평활화를 하고, 대비 제한값으로 잡음 증폭을 억제한 뒤 경계를 쌍선형 보간 |
> | 선택 이유 | 흉부 X선은 폐·종격동·뼈의 밝기 범위가 달라 전역 평활화는 일부가 과포화됨. 국소 대비 개선이 적합 |
> | 핵심 코드 | `cv2.createCLAHE(clipLimit, tileGridSize).apply(image)` |
> | 파라미터 | `clip_limit` 0.1~10 (기본 2.0), `tile_grid_size` 4·8·16 (기본 8) |
>
> 실험 표 양식
>
> | 영상 | clip_limit | tile | 결과 이미지 | ROI 평균 | ROI 분산 | 관찰 |
> |---|---|---|---|---|---|---|
> | E2 | 원본 | — | | | | |
> | E2 | 1.0 | 8 | | | | |
> | E2 | 2.0 | 8 | | | | |
> | E2 | 4.0 | 8 | | | | |
> | E2 | 2.0 | 4 / 16 | | | | |

### 3.4 Median Filter — 노이즈 제거

- **쓸 내용:** 3.3과 같은 구성
- **근거:** `src/processing/algorithm.py` `apply_median` 32행
- **자료:** ✅ 설명 / 🧪 실험

> 초안
>
> | 항목 | 내용 |
> |---|---|
> | 원리 | 커널 안 픽셀 값의 중앙값으로 대체. 임펄스 잡음 제거에 강하고 평균 필터보다 경계를 보존 |
> | 선택 이유 | 영상의 점 잡음을 줄이면서 구조 경계를 덜 흐리게 함 |
> | 핵심 코드 | `cv2.medianBlur(image, kernel_size)` |
> | 파라미터 | `kernel_size` 3~15 홀수 (기본 5) |
>
> 실험 표 양식: 영상(E1·E3) × kernel 3/5/9/15 → ROI 평균·분산, 관찰(분산 감소 vs 세부 손실)

### 3.5 Canny — 경계 검출

- **쓸 내용:** 3.3과 같은 구성. 특징값으로 검출 경계 픽셀 비율 추가 가능
- **근거:** `src/processing/algorithm.py` `apply_canny` 44행
- **자료:** ✅ 설명 / 🧪 실험

> 초안
>
> | 항목 | 내용 |
> |---|---|
> | 원리 | 5×5 가우시안 평활화 → 기울기 크기·방향 → 비최대 억제 → 이중 임계값과 연결성으로 경계 확정 |
> | 선택 이유 | 단일 임계값보다 잡음에 강하고 가는 경계를 연결된 선으로 얻을 수 있음 |
> | 핵심 코드 | `cv2.GaussianBlur` + `cv2.Canny(image, low, high)` |
> | 파라미터 | `low_threshold` < `high_threshold`, 0~255 (기본 10/30) |
>
> 실험 표 양식: 영상(E1·E3) × (10,30)/(30,90)/(50,150) → 경계 픽셀 비율, 관찰(낮은 임계값의 잡음 경계 vs 높은 임계값의 경계 끊김)

### 3.6 ROI 분석과 3종 종합 비교

- **쓸 내용:** ROI 지정·범위 검증, 평균·분산·32구간 히스토그램, 원본/결과 동시 표시, 저장·복원. 3종을 목적·효과·부작용·적합 영상으로 비교한 종합 표. 공통 한계(사각형 ROI, 저장 시에만 ROI 기록)
- **근거:** `src/processing/roi.py` `extract_roi` 14행·`analyze_roi` 33행, `src/ui/components/image_viewer.py` `render_histograms` 349행
- **자료:** ✅ 설명 / 🧪 종합 표

---

## 04. 특화 기능과 결과 (3.5쪽)

> 각 기능은 안내문 5쪽 순서(업무 불편 → 기능 설계 → 사용 시나리오 → 개선 확인)로 쓴다.

### 4.1 차별점과 설계 동기

- **쓸 내용:** 1.2의 두 불편 요약, 기존 3종(화소 변환)과의 차이(해부학 영역 분리·실제 크기 환산), 안내문 6쪽 예시 아이디어와 다른 점, 참신성 기준(업무 단계 간소화·이해하기 쉬운 표현)과 연결
- **자료:** ✅

### 4.2 흉부 X선 폐 분할 (SPEC-01)

- **쓸 내용**
  - 업무 불편: 사각형 ROI로 폐 경계를 따라갈 수 없음, 재현 어려움
  - 기능 설계: CXAS U-Net/ResNet-50 사전학습 모델로 폐 확률 지도 → 임계값 마스크 → 원본 크기 복원. 출력 `masked`/`mask`, 설정과 함께 저장
  - 사용 시나리오: 흉부 X선 열기 → 폐 분할 실행 → 마스크 확인 → 저장 → 이력에서 재조회 (단계별 캡처)
  - 개선 확인: 임계값별 마스크 비교, 수작업 ROI 대비 단계 수·소요 시간, 흉부 외 영상 실패 사례
  - 한계: 흉부 정면 X선 전용, CPU 추론 시간, 첫 실행 가중치 약 294MB, 폐 영역만의 통계 미제공, 진단 근거 아님
- **근거:** `src/processing/segmentation.py` `_predict_lung_probability` 137행·`apply_segmentation` 180행
- **자료:** ✅ 설계 / 🧪 개선 확인 / 📷 시나리오 캡처

> 개선 확인 양식
>
> | 방법 | 작업 단계 | 단계 수 | 소요 시간 | 같은 영역 재현 |
> |---|---|---|---|---|
> | 수작업 사각형 ROI | | | | |
> | 폐 분할 | | | | |
>
> | threshold | 마스크 이미지 | 관찰 |
> |---|---|---|
> | 0.3 / 0.5 / 0.7 | | |

### 4.3 DICOM 거리 측정 (SPEC-02)

- **쓸 내용**
  - 업무 불편: 길이를 픽셀로만 알 수 있음, 영상마다 픽셀 간격이 다름
  - 기능 설계: `PixelSpacing`(행·열 간격)을 읽어 두 점 거리를 mm로, 없으면 픽셀 단위
  - 사용 시나리오: 두 점 지정 → mm 표시 (캡처)
  - 개선 확인: 픽셀 간격을 아는 영상에서 손 계산값과 비교
  - 한계: 2차원 직선 거리만, 측정값 저장 안 함
- **근거:** `src/processing/image_io.py` `read_dicom_pixel_spacing` 29행, `src/processing/roi.py` `measure_distance` 44행, `src/ui/components/image_viewer.py` `render_images` 156행
- **자료:** ✅ 설계 / 🧪 계산 검증 / 📷 캡처

> 계산 검증 양식
>
> | 영상 | PixelSpacing (mm) | 두 점 좌표 | 픽셀 거리 | 손 계산 (mm) | 화면 값 (mm) | 일치 |
> |---|---|---|---|---|---|---|
> | | | | | | | |

### 4.4 사용자 의견과 반영

- **쓸 내용:** 팀원·지인 등에게 시연하고 받은 의견, 반영 여부. 받지 않았다면 이 절은 빼거나 "향후 과제"로 07장에
- **자료:** 👥 (선택)

---

## 05. 검증과 개발 과정 (4쪽)

### 5.1 자동화 테스트

- **쓸 내용:** 실행 방법, 테스트 파일별 범위 표, 실행 결과(통과 수 캡처). 안내문 9쪽 "핵심 계산·입력 검사·상태 규칙" 대응
- **근거:** `tests/`
- **자료:** ⏳ U-3 수정 후 재실행 (현재 100개 중 7개 오류) · 상태 규칙 단위 테스트 추가 여부 결정

> 초안
>
> `python -m unittest discover -s tests` — Firestore 없이 Mock으로 실행.
>
> | 테스트 파일 | 확인 내용 |
> |---|---|
> | `test_access_policy.py` | 로그인 사용자 확인, 등록 권한 허용·거부 |
> | `test_case_register.py`, `test_case_service.py` | 등록 필수값·참조 검증, 목록·상세, 미배정 검토자 거부 |
> | `test_case_search.py` | 검색 조건 조합, 상태·기간 검증 |
> | `test_image_access.py` | 영상 조회·다운로드 케이스 권한 |
> | `test_dicom_image_io.py` | DICOM 디코딩, 손상 파일 거부 |
> | `test_processing.py` | 알고리즘·파라미터 검증 |
> | `test_processing_repository.py`, `test_viewer_result_storage.py` | 처리 결과·결과 파일 연결 저장, 재조회 |
> | `test_reviewer_list.py` | 검토 담당자 목록 |
> | `test_review_permission.py` | 검토 버튼 권한 판단 (`can_review`) ⏳ |

### 5.2 배포와 재현

- **쓸 내용:** JCloud 서버 환경(Ubuntu·Python), 실행 방식(프로세스 유지), 저장 경로, README 기준 설치·실행, **다른 팀원의 실행 확인**, 재시작·복구 방법, 채점 기간 유지 계획, 배포 커밋 SHA
- **근거:** `README.md`, `.env.example`
- **자료:** ⏳ 서버 정보·README 개정(U-1 후)

### 5.3 시나리오 검증 (배포 환경)

- **쓸 내용:** 안내문 9쪽 6개 상황 × 준비·수행·예상·실제, 캡처
- **자료:** 🧪

> 양식
>
> | 검증 상황 | 준비 상태 | 수행 동작 | 예상 결과 | 실제 결과 |
> |---|---|---|---|---|
> | 정상 업무 흐름 | 역할별 계정, 모의 환자 | 등록 → 배정 → 검토 시작 → 처리·저장 → 메모·리포트 → 완료 → 재조회 | 모든 단계 연결, 상태 4단계 변경 | |
> | 로그인·권한 | 비로그인, 미배정 REVIEWER | 보호 화면 접근, 다른 케이스 뷰어 열기 | 거부 메시지 | |
> | 입력·처리 실패 | 지원하지 않는 파일, 잘못된 ROI·파라미터 | 업로드, 처리 실행 | 사유 안내, 저장 안 됨 | |
> | 상태·중복 동작 | 두 브라우저에서 같은 케이스 | 동시 배정, 같은 결과 연속 저장, 같은 영상 재등록 | 한쪽만 성공, 중복 기록 없음 | |
> | 저장·재현 | 결과 저장 후 | 새로고침, 앱 재시작 후 재조회 | 원본·설정·결과 그대로 | |
> | 특화 기능 | 흉부 X선 모의 케이스 | 폐 분할, 거리 측정 | 마스크 생성, mm 표시 | |

### 5.4 주요 문제 해결 사례 (팀 단위)

- **쓸 내용:** 문제 → 원인 → 해결 → 결과(PR) 형식으로 3~5건. 개인 단위 오류는 6.4로
- **근거:** `question.md` H-1~H-8, R-1~R-6, PR 기록
- **자료:** ✅ 후보

> 후보
>
> | 문제 | 원인 | 해결 | PR |
> |---|---|---|---|
> | 모듈마다 상태값이 달라 통합 시 화면·서비스 불일치 | 병렬 개발 중 상태값 정의 차이 | `CaseStatus`로 통일, 4단계 상태 | #28~#41 |
> | 권한 예외 종류가 섞임 | `PermissionError`·`PermissionDeniedError` 혼용 | `PermissionDeniedError`로 통일 | 통합 PR |
> | 저장 시각 기준이 모듈마다 다름 | 클라이언트 시각 사용 | Firestore 서버 시각 통일 | #41 |
> | 새로고침하면 로그인이 풀림 | Streamlit 세션이 새로고침 시 초기화 | 쿠키 + 서버 메모리 세션으로 복원 | #49 |
> | UI가 저장소를 직접 호출 | 버튼 표시 판단을 `app.py`에서 처리 | `services/review.can_review`로 이동 ⏳ | — |

### 5.5 알려진 오류와 한계

- **자료:** ✅

> 초안
>
> - 원본에서 ROI만 분석한 결과는 저장하지 않는다. ROI 통계는 영상처리 결과를 저장할 때 함께 기록되므로, 처리 없이 원본만 분석한 경우에는 화면에서 확인만 가능하다.
> - ROI는 사각형만 지원하며, 통계는 원본 픽셀 기준으로 계산한다. 폐 마스크 내부만의 통계는 제공하지 않는다.
> - 목록 화면은 케이스마다 담당자를 조회해 케이스가 많으면 느려질 수 있다.
> - 검토 담당자는 목록에서 전체 케이스를 보고, 상세를 열 때 권한을 검사한다.
> - 로그인 세션은 서버 메모리에 있어 앱 재시작 시 다시 로그인해야 한다.
> - 거리 측정값은 저장하지 않는다.
> - `[미구현 기능: CASE-09·REV-08 등, AUTH-04·CASE-08 구현 결과에 따라 갱신]`

### 5.6 보안·개인정보

- **쓸 내용:** 모의 데이터만 사용(RSNA 익명화 영상, 등록 시 파일 안 환자 정보 미사용), 서비스 계정 키·`.env`·비밀번호 미커밋, 테스트 계정은 LMS에만, 서버 권한 검사, HTTP 한계
- **근거:** `.gitignore`, `src/ui/case_register.py` 등록 안내 문구
- **자료:** ✅

### 5.7 데이터 출처·이용 조건

- **쓸 내용:** 데이터·모델·주요 라이브러리 출처와 이용 조건
- **자료:** ⏳ RSNA 이용 조건 확인

> 초안
>
> | 데이터·자료 | 출처 | 이용 조건 |
> |---|---|---|
> | 흉부 X선 DICOM | RSNA Pneumonia Detection Challenge (Kaggle) | `[대회 규정 확인 후 기입]` |
> | CXAS 사전학습 모델·가중치 | CXAS (Seibold et al.), torchxrayvision 래퍼 | CC BY-NC-SA (비상업) |
> | 환자·케이스 | 팀이 만든 모의 데이터 | 실제 환자정보 아님 |
> | 라이브러리 | OpenCV, NumPy, pydicom, PyTorch, torchxrayvision, Streamlit, firebase-admin | 각 오픈소스 라이선스 |

### 5.8 AI·외부 자료 활용

- **쓸 내용:** 팀원별 사용 도구, 사용 부분, 출처, 직접 수정·검증한 내용
- **자료:** 👥 팀원별 취합 대기

> 양식
>
> | 팀원 | 도구·출처 | 사용 부분 | 직접 수정·검증 |
> |---|---|---|---|
> | | | | |

### 5.9 개발 일정과 주요 의사결정

- **자료:** ✅ (12/06 이후 일정 추가 ⏳)

> 초안
>
> | 기간 | 단계 | 관련 PR |
> |---|---|---|
> | 11/10 ~ 11/14 | 저장소·구조·Firebase 연결 | #1 |
> | 11/16 ~ 11/19 | 설계 확정(Firestore 전환, DB 설계 v1.3), 로그인·세션·등록 기초 | #3 ~ #9 |
> | 11/19 ~ 11/26 | 기능별 구현(영상처리·뷰어·파일·케이스·검색) | #11 ~ #27 |
> | 11/28 · 11/30 | 협의 회의, 통합 점검 | — |
> | 11/30 ~ 12/01 | 검토 서비스, 권한·상태값 통합 | #28 ~ #41 |
> | 12/02 ~ 12/04 | 특화 기능, 앱 구성, 안정화 | #43 ~ #50 |
> | 12/05 ~ 12/06 | 검사 수정 연결, README 개정, JCloud 배포 | #51 ~ #54 |
>
> 주요 의사결정: PostgreSQL → Firestore, 상태 3단계 → 4단계(배정 완료 추가), 검토 기록 Array → 별도 컬렉션, 검사일 필드 제거(등록일 기준). 근거는 GitHub Issue #10과 `docs/04` 10절.

---

## 06. Git 협업·개인별 기여 (필수, 3.5쪽)

### 6.1 협업 방식

- **쓸 내용:** 브랜치 전략(`feat/`·`feature/`·`fix/`·`hotfix/` → `develop` → `main`), 커밋 메시지 규칙(`feat:`·`fix:`·`docs:`·`style:`), 본인 계정 커밋, PR 설명(목적·변경·검증), 팀장 확인 후 병합, Issue 활용 범위
- **근거:** `origin/deploy` README의 깃 협업 규칙(`0d3956d`), GitHub PR 목록
- **자료:** ✅

> 초안
>
> - 기능별 브랜치 → Pull Request → `develop` 병합 → `main` 반영.
> - Pull Request 50개, Issue 4개(2026-12-06 기준, 최신 PR #54).
> - 코드 리뷰: 각 팀원이 기능 브랜치에서 Pull Request를 올리면 팀장이 변경 내용을 확인한 뒤 병합했다.

### 6.2 Git 기록 요약

- **쓸 내용:** 팀원별 커밋·PR 수 표, 브랜치 그래프 캡처, 기간별 활동
- **자료:** 👥 팀원별 Git 기록 취합 대기 · 📷 그래프

### 6.3 개인별 기여 표

- **쓸 내용:** 안내문 12쪽 필수 7개 열
- **자료:** 👥

> 양식
>
> | 성명 | 학번 | GitHub | 담당 역할 | 실제 구현 내용과 코드 위치 | Issue·커밋·PR | 리뷰·검증 결과 |
> |---|---|---|---|---|---|---|
> | | | | | | | |
> | | | | | | | |
> | | | | | | | |
> | | | | | | | |

### 6.4 팀원별 담당 상세

- **쓸 내용:** 팀원마다 반 쪽 — 담당 코드(파일·함수), 담당 알고리즘·실험, 해결한 오류, 검증 결과. 안내문 13쪽 개인별 평가 원칙 대응
- **자료:** 👥 (취합 시 "담당 코드·해결한 오류·검증 결과"를 함께 받기)

### 6.5 역할 변경과 사유

- **쓸 내용:** 계획 역할 → 실제 역할, 변경 이유(예: 통합 담당 추가, 담당 인계)
- **근거:** `question.md` D-1, 12/01 통합 역할
- **자료:** 👥

---

## 07. 결론 (0.5쪽)

- **쓸 내용:** 성과(필수 기능·알고리즘·특화 기능·배포), 한계(5.5 요약), 향후 과제(P1 기능, Firebase Storage 전환, HTTPS, 폐 영역 통계)
- **자료:** ⏳ 마지막에 작성

---

## 부록 (쪽수 제외)

### A. 안내문 요구사항 대응표

- **쓸 내용:** 안내문 14쪽 제출 전 확인 항목 → 보고서 절 → 코드 위치
- **자료:** ⏳ 본문 완성 후

> 양식
>
> | 안내문 항목 | 보고서 절 | 코드·근거 |
> |---|---|---|
> | 영상 저장·검색·조회 | 2.5, 2.9 | `services/image.py`, `services/case.py` |
> | 뷰어 | 2.10 | `ui/components/image_viewer.py` |
> | 알고리즘 3종 이상 | 03장 | `processing/algorithm.py` |
> | ROI | 3.6 | `processing/roi.py` |
> | 검토 기록·이력 | 2.11, 2.12 | `services/review.py` |
> | 특화 기능 | 04장 | `processing/segmentation.py`, `processing/roi.py` |
> | JCloud·Firebase·권한·재조회 | 2.6, 5.2, 5.3 | `services/access_policy.py` |
> | 구조도·데이터 출처·기여 표 | 2.1, 5.7, 6.3 | — |

### B. 제출 정보

- 저장소 URL, 제출 커밋 SHA, 배포 URL. 테스트 계정은 LMS 제출란 참조(보고서·저장소에 비밀번호 미기재)
- **자료:** ⏳

### C. 시연 영상 구성

- 장면 목록(로그인 → 등록 → 배정 → 검토·처리 → 특화 기능 → 완료·재조회)과 영상 링크
- **자료:** ⏳ 12/8 촬영 후

### D. 전체 기능 명세 표

- `docs/02_Requirements_SRS.md` 기능 표 요약
- **자료:** ✅

---

## 준비물 체크리스트

| 구분 | 항목 | 들어갈 절 | 상태 |
|---|---|---|---|
| 그림 | 상태전이도 | 1.5 | 📷 |
| 그림 | 시스템 구성도 | 2.1 | 📷 |
| 그림 | Firestore 컬렉션 관계도 | 2.4 | 📷 |
| 그림 | 역할별 화면 흐름 | 2.8 | 📷 |
| 캡처 | 등록·목록·검색, 뷰어·비교, 배정·상태 카드, 메모·리포트·이력 | 2.9~2.12 | 📷 |
| 실험 | 실험 영상 3장 선정, ROI 좌표 기록 | 3.2 | 🧪 |
| 실험 | CLAHE·Median·Canny 파라미터 비교 이미지와 표 | 3.3~3.6 | 🧪 |
| 실험 | 폐 분할 임계값 비교, 단계·시간 비교, 실패 사례 | 4.2 | 🧪 |
| 실험 | 거리 계산 검증 | 4.3 | 🧪 |
| 검증 | 시나리오 6개 결과·캡처 | 5.3 | 🧪 |
| 검증 | 테스트 실행 결과 캡처 | 5.1 | ⏳ |
| 작업 | U-1 동기화, U-3 `can_review`, AUTH-04·CASE-08 | 1.4, 2.3, 5.1 | ⏳ |
| 팀원 | AI 활용 기록, 개인별 기여 표·Git 기록·담당 상세 | 5.8, 6.2~6.5 | 👥 |
| 팀 | 표지 팀 정보, 시연 영상 링크 | 표지, 부록 C | 👥 |
