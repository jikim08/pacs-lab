# 의료영상 처리 및 검토 업무 관리 시스템

## Firestore DB 설계서 v2.0

> 개정일: 2026-12-06
> 기준: `main` 최신 구현(`ccfa920`, PR #54 머지 시점)의 `src/models.py`와 `src/repositories/`. 이후 변경 사항은 추가로 반영한다.

---

### 1. 설계 개요

**데이터 저장 방식**

| 시스템 | 역할 |
| --- | --- |
| Firebase Authentication | 로그인, 사용자 인증(UID 발급) |
| Cloud Firestore | 사용자·환자·케이스·배정·검토 기록·변경 이력·처리 결과·파일 메타데이터 저장 |
| 파일 저장소 | 원본·처리 결과 영상 파일 저장. `repositories/file_storage.py`로만 접근 |

**설계 원칙**

1. 이미지 바이너리는 Firestore에 저장하지 않고, 저장소 기준 상대 경로(`storage_path`)와 메타데이터만 저장한다.
2. 문서 간 참조는 문서 ID 필드로 표현하고, 참조 대상의 존재와 일치 여부는 Service에서 검증한다.
3. 필드 이름과 값은 `src/models.py`의 정의를 따른다.
4. 기록성 데이터(검토 기록, 변경 이력, 처리 결과)는 수정하지 않고 새 문서로 추가해 이전 기록을 보존한다.
5. 저장 시각(`created_at`, `updated_at`, `assigned_at`)은 Firestore 서버 시각(`SERVER_TIMESTAMP`)으로 넣는다. 처리 실행 시각(`started_at`, `completed_at`)만 앱에서 측정한 값을 쓴다.
6. 여러 문서의 일관성이 필요한 작업은 트랜잭션 또는 일괄 쓰기(batch)로 처리한다(6절).

---

### 2. 컬렉션 구성

| 컬렉션 | 문서 ID | 용도 | 담당 Repository |
| --- | --- | --- | --- |
| `users` | Firebase UID | 사용자 이름·역할·소속 진료과 | `user.py` |
| `departments` | 진료과 ID | 진료과 이름 | `department.py` |
| `patients` | 환자 ID | 모의 환자 정보 | `patient.py` |
| `cases` | `C-0001` 형식 순번 | 검사(케이스)와 현재 상태 | `case.py`, `review.py`(상태만) |
| `counters` | `cases` | 케이스 ID 순번 | `case.py` |
| `case_assignees` | 케이스 ID | 케이스의 현재 검토 담당자 1명 | `review.py` |
| `review_records` | 자동 생성 ID(UUID) | 검토 메모·리포트 | `review.py` |
| `case_history` | 자동 생성 ID(UUID) | 담당자·상태 변경 이력 | `review.py` |
| `processing_results` | 자동 생성 ID(UUID) | 영상처리 실행 기록, ROI 분석 결과 | `processing.py` |
| `files` | 자동 생성 ID(UUID) | 원본·결과 영상 파일 메타데이터 | `image.py`, `processing.py`(결과 파일 일괄 저장) |

Repository 이름은 `src/repositories/` 기준이다. 사용자·진료과·환자 문서는 시연용 모의 데이터로 미리 준비하며, 앱에는 이 세 컬렉션의 등록·수정 기능이 없다.

---

### 3. 컬렉션별 세부 설계

#### 3.1 `users`

**문서 ID:** Firebase Authentication UID (`models.User`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| name | String | 사용자 이름 |
| role | String | `REGISTRAR`, `REVIEWER`, `ADMIN` (`UserRole`) |
| department_id | String / Null | 소속 진료과 ID. 케이스 등록 시 등록자의 진료과로 사용 |
| last_login_at | Timestamp / Null | 마지막 로그인 (모델 정의, 앱에서 갱신하지 않음) |
| created_at | Timestamp | 생성 시간 |
| updated_at | Timestamp | 수정 시간 |

| 역할 | 의미 |
| --- | --- |
| REGISTRAR | 등록 담당자: 케이스 등록·수정, 원본 영상 업로드 |
| REVIEWER | 검토 담당자: 배정된 케이스의 검토·영상처리·기록 작성 |
| ADMIN | 관리자: 검토 담당자 배정, 전체 케이스 조회 |

이 세 값 외의 역할을 가진 사용자는 로그인할 수 없다(`access_policy.get_current_user`).

#### 3.2 `departments`

**문서 ID:** 진료과 ID (`models.Department`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| name | String | 진료과 이름 |

#### 3.3 `patients`

**문서 ID:** 환자 ID(환자번호) (`models.Patient`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| name | String | 모의 환자 이름 |
| birth_date | String | 생년월일 `YYYY-MM-DD`. 화면에서 나이를 계산 |
| sex | String | 성별. `M`/`F` 사용 (화면은 `MALE`/`FEMALE`, `남`/`여`도 인식) |
| created_at | Timestamp | 등록 시간 |
| updated_at | Timestamp | 수정 시간 |

실제 환자 개인정보는 사용하지 않는다.

#### 3.4 `cases`

**문서 ID:** 등록 순번 `C-0001`, `C-0002`, … (`repositories/case.format_case_id`) (`models.Case`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| patient_id | String | 환자 ID |
| department_id | String | 진료과 ID (등록자의 소속 진료과) |
| exam_type | String | 검사 장비: `CT`, `MR`, `CR`, `US` 중 하나 (화면 선택값) |
| exam_info | String | 검사명 (최대 100자) |
| created_by | String | 등록자 UID |
| status | String | 검토 상태 (`CaseStatus`) |
| dicom_meta | Map / 없음 | DICOM 촬영 정보 (선택, `DicomMeta`). 현재 등록 시 저장하지 않으며, 있으면 뷰어가 `view_position`을 읽음 |
| created_at | Timestamp | 등록 시간 (목록 정렬·등록일 기간 필터 기준, 기간은 한국 날짜) |
| updated_at | Timestamp | 수정 시간 (검사 수정·상태 변경 시 갱신) |

검사일(`exam_at`)은 저장하지 않고 등록일(`created_at`)만 사용한다(2026-12-02 팀 결정).

**상태값** (`CaseStatus`)

| 값 | 의미 | 변경 주체 |
| --- | --- | --- |
| 미배정 | 등록 직후 초기 상태 | 케이스 등록 |
| 배정 완료 | 검토 담당자가 배정됨 | 관리자 첫 배정 |
| 검토 중 | 담당자가 검토를 시작함 | 배정된 검토 담당자 |
| 검토 완료 | 리포트 작성 후 검토를 완료함 | 배정된 검토 담당자 |

```text
미배정 ──(배정)──▶ 배정 완료 ──(검토 시작)──▶ 검토 중 ──(검토 완료, 리포트 1건 이상)──▶ 검토 완료
                    └─(재배정: 담당자만 교체, 상태 유지)
```

- 검사 수정(검사명·원본 영상)은 등록자 본인이 `미배정` 상태에서만 할 수 있다.
- 재배정은 `배정 완료` 상태에서만 할 수 있다.
- 상태 변경은 `case_history`의 `STATUS_CHANGED` 이력과 함께 한 트랜잭션으로 저장한다(6절).

**DICOM 메타데이터 구조** (`DicomMeta`, 모든 항목 선택)

| 키 | 설명 |
| --- | --- |
| modality, body_part_examined, view_position | 촬영 방식, 촬영 부위, 촬영 방향 |
| study_date, study_time | 검사 날짜·시각 원문 |
| rows, columns, pixel_spacing | 영상 크기, 픽셀 간격(mm) |
| photometric_interpretation, bits_allocated, bits_stored | 회색조 방식, 비트 수 |

#### 3.5 `counters`

**문서 ID:** `cases`

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| next | Number | 다음에 발급할 케이스 순번 (첫 등록 때 자동 생성, 1부터) |

케이스 생성과 순번 증가를 한 트랜잭션으로 처리해 동시에 등록해도 번호가 겹치지 않는다. 해당 번호의 케이스가 이미 있으면 다음 번호를 사용하고 덮어쓰지 않는다.

#### 3.6 `case_assignees`

**문서 ID:** 케이스 ID (케이스당 현재 담당자 1명) (`models.CaseAssignment`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| user_id | String | 배정된 검토 담당자 UID |
| assigned_by | String | 배정한 관리자 UID |
| assigned_at | Timestamp | 배정 시간 |

- 문서가 없으면 미배정이다. 재배정은 같은 문서를 새 담당자로 교체하고, 이전 담당자는 `case_history`에 남는다.
- 검토 담당자의 케이스 조회·영상처리·검토 권한은 이 문서의 `user_id`로 판단한다.

#### 3.7 `review_records`

**문서 ID:** 검토 기록 ID (UUID) (`models.ReviewRecord`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| case_id | String | 케이스 ID |
| kind | String | `MEMO` 또는 `REPORT` (`ReviewKind`) |
| content | String | 내용 |
| author_id | String | 작성자 UID |
| file_id | String / Null | 메모를 남긴 원본 영상 ID (리포트는 Null) |
| processing_result_id | String / Null | 메모를 남긴 처리 결과 ID (원본 영상 메모·리포트는 Null) |
| created_at | Timestamp | 작성 시간 |
| updated_at | Timestamp | 수정 시간 (작성 시간과 같음) |

- 메모는 원본 영상 또는 그 영상의 처리 결과에 연결하고, 리포트는 케이스 전체에 대해 작성한다.
- `검토 중` 상태에서 배정된 검토 담당자만 작성할 수 있다.
- 수정도 기존 문서를 덮어쓰지 않고 새 문서로 추가하며, 화면은 가장 최근 기록과 이전 기록을 함께 보여 준다.

#### 3.8 `case_history`

**문서 ID:** 이력 ID (UUID) (`models.CaseHistory`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| case_id | String | 케이스 ID |
| kind | String | `ASSIGNMENT_CHANGED` 또는 `STATUS_CHANGED` (`HistoryKind`) |
| before_value | String / Null | 변경 전 값 (상태명 또는 담당자 UID, 최초 배정이면 Null) |
| after_value | String / Null | 변경 후 값 |
| changed_by | String | 변경한 사용자 UID |
| created_at | Timestamp | 변경 시간 |

배정 이력 저장이 실패하면 화면 세션에 보관했다가 다음 배정 때 다시 저장한다. 같은 이력 ID가 이미 있으면 저장된 것으로 본다.

#### 3.9 `processing_results`

**문서 ID:** 처리 결과 ID (UUID) (`models.ProcessingResult`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| case_id | String | 케이스 ID |
| processing_type_id | String | 알고리즘: `CLAHE`, `Median`, `Canny`, `Segmentation` |
| algorithm_version | String | 알고리즘 버전 (`1`, 폐 분할은 CXAS 모델 버전) |
| parameters | Map | 실행 당시 설정값 |
| performed_by | String | 실행한 검토 담당자 UID |
| input_file_id | String | 입력 원본 영상 ID (`files`) |
| status | String | `PENDING`, `RUNNING`, `COMPLETED`, `FAILED` 중 하나. 현재는 저장한 결과만 기록하므로 `COMPLETED` |
| roi | Map / Null | ROI 영역 (원본 픽셀 좌표). Null이면 ROI 없음 |
| statistics | Map / Null | ROI 분석 통계 (원본 영상의 ROI 영역 기준) |
| error_message | String / Null | 실패 사유 |
| created_at | Timestamp | 저장 시간 |
| started_at | Timestamp | 처리 시작 시간 |
| completed_at | Timestamp | 처리 완료 시간 |

**알고리즘별 파라미터**

| 알고리즘 | 영역 | 파라미터 (허용 범위) |
| --- | --- | --- |
| CLAHE | 명암 개선 | `clip_limit` (0.1~10), `tile_grid_size` (4, 8, 16) |
| Median | 노이즈 제거 | `kernel_size` (3~15 홀수) |
| Canny | 경계 검출 | `low_threshold`, `high_threshold` (0~255, 하한 < 상한) |
| Segmentation | 폐 분할 (특화 기능) | `threshold` (0~1 사이), `output` (`masked` 또는 `mask`) |

**ROI 분석 기록** (`ROI`, `ROIStatistics`)

```json
{
  "roi": { "x": 100, "y": 150, "width": 200, "height": 200 },
  "statistics": {
    "mean": 128.5,
    "variance": 32.4,
    "histogram": [12, 40, 85],
    "bin_edges": [0.0, 16.0, 32.0, 48.0]
  }
}
```

- 처리 실행은 먼저 미리보기로 보여 주고, 사용자가 저장할 때 처리 결과 문서와 결과 파일을 함께 기록한다.
- 저장할 때마다 새 문서를 만들어 이전 실행 결과를 보존한다. 처리 이력은 원본 영상별로 최신순 조회한다.
- 알고리즘 목록은 `services/processing.py`의 코드에 정의한다(별도 컬렉션을 두지 않음).

#### 3.10 `files`

**문서 ID:** 파일 ID (UUID). 결과 파일은 처리 결과 ID와 같은 값 (`models.FileInfo`)

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| case_id | String | 케이스 ID |
| processing_result_id | String / Null | 원본이면 Null, 결과 파일이면 처리 결과 ID |
| kind | String | `ORIGINAL` 또는 `RESULT` (`FileKind`) |
| original_name | String | 업로드 당시 파일명 (결과 파일은 `{처리 결과 ID}.png`) |
| storage_path | String | 저장소 기준 상대 경로 `cases/{case_id}/files/{file_id}.{ext}` |
| content_type | String | `image/png`, `image/jpeg`, `application/dicom` |
| size_bytes | Number | 파일 크기 (최대 20MB) |
| sha256 | String | 원본 파일 내용의 SHA-256. 원본에만 저장, 같은 영상의 중복 등록 방지 |
| uploaded_by | String | 업로드(처리)한 사용자 UID |
| created_at | Timestamp | 등록 시간 |

- 허용 확장자는 `png`, `jpg`, `jpeg`, `dcm`이다. DICOM 원본은 변환하지 않고 그대로 저장한다.
- 결과 영상은 PNG로 저장하며 원본을 덮어쓰지 않는다.
- 가로·세로 크기는 저장하지 않고 필요할 때 영상을 디코딩해 구한다.

---

### 4. 데이터 관계 및 검증 규칙

```text
departments ◀── users ──(user_id)── case_assignees ──(문서 ID)──▶ cases ◀── patients
                                                                   ▲
              review_records · case_history · processing_results · files ──(case_id)
processing_results ──(input_file_id)──▶ files(ORIGINAL)
files(RESULT) ──(processing_result_id)──▶ processing_results
review_records ──(file_id, processing_result_id)──▶ files, processing_results
```

| 관계 | 검증 (Service) |
| --- | --- |
| 케이스 → 환자·진료과 | 등록 시 두 문서가 존재하는지 확인 |
| 배정 → 사용자 | 배정 대상이 `REVIEWER` 역할인지, 화면에서 본 기존 담당자가 실제 담당자와 같은지 확인 |
| 처리 결과 → 원본 파일 | 입력 파일이 해당 케이스의 `ORIGINAL`인지 확인 |
| 결과 파일 → 처리 결과 | 같은 케이스, `RESULT`, `processing_result_id` 일치 확인 후 함께 저장 |
| 검토 기록 → 영상·처리 결과 | 메모의 영상이 해당 케이스 원본인지, 처리 결과가 그 원본의 `COMPLETED` 결과인지 확인 |
| 원본 영상 삭제 | 처리 결과가 있는 영상과 케이스의 마지막 영상은 삭제 거부 |

Firestore에는 외래키 제약이 없으므로 위 검사는 모두 Service 계층에서 수행한다.

---

### 5. Repository와 데이터 연결

| 파일 | 담당 데이터 | 주요 작업 |
| --- | --- | --- |
| `repositories/user.py` | users | 사용자 조회, 검토 담당자 목록 |
| `repositories/department.py` | departments | 진료과 존재 확인, 조회 |
| `repositories/patient.py` | patients | 환자 존재 확인, 단건·일괄 조회 |
| `repositories/case.py` | cases, counters | 케이스 생성(순번 발급), 필드 수정, 목록·검색 |
| `repositories/review.py` | case_assignees, review_records, case_history, cases.status | 담당자 배정, 메모·리포트, 변경 이력, 상태 변경, 서버 시각 조회 |
| `repositories/processing.py` | processing_results, files(결과) | 처리 결과 저장·조회, 결과 파일 메타데이터와 일괄 저장 |
| `repositories/image.py` | files | 파일 메타데이터 저장·조회·삭제, SHA-256 중복 조회 |
| `repositories/file_storage.py` | 파일 저장소 | 실제 파일 저장·읽기·삭제 |

`cases`는 `case.py`(등록·검사 수정)와 `review.py`(상태)가 나누어 갱신한다. 문서 전체를 덮어쓰지 않고 담당 필드만 `update`한다.

---

### 6. 트랜잭션과 일괄 쓰기

| 작업 | 방식 | 보장 내용 |
| --- | --- | --- |
| 케이스 등록 | 트랜잭션 | 순번 읽기 → 케이스 생성 → 순번 증가. 동시 등록 시 번호 중복 방지 |
| 검사 수정 | 트랜잭션 | 최신 케이스가 여전히 본인 등록·`미배정`인지 확인 후 수정. 그사이 배정되면 거절 |
| 상태 변경 | 트랜잭션 | 현재 상태가 예상한 이전 상태일 때만 변경하고 `STATUS_CHANGED` 이력을 함께 생성 |
| 처리 결과 저장 | 일괄 쓰기 | `processing_results` 문서와 결과 `files` 문서를 함께 생성 |
| 신규 기록 | `create` | 같은 ID 문서가 있으면 `ConflictError` (덮어쓰기 방지) |

파일 저장소와 Firestore는 하나의 트랜잭션으로 묶을 수 없으므로 다음과 같이 정리한다.

- 원본 업로드: 파일 저장 후 메타데이터 저장이 실패하면 저장한 파일을 삭제한다.
- 결과 저장: 같은 경로에 같은 내용의 PNG가 이미 있으면 재시도로 보고 이어서 메타데이터를 저장한다.
- 원본 삭제: 메타데이터를 먼저 지우고 파일을 지운다. 파일 삭제가 실패하면 로그만 남긴다.

---

### 7. 공통 데이터 규칙

1. 사용자 식별자는 Firebase UID를 사용한다.
2. 컬렉션·필드 이름과 허용 값은 `src/models.py`의 정의를 모든 모듈에서 동일하게 사용한다.
3. 시간은 Firestore Timestamp로 저장하고, 화면 표시와 등록일 필터는 한국 시간(UTC+9) 기준이다.
4. 이미지 바이너리는 Firestore에 저장하지 않는다.
5. 원본과 결과 파일을 `kind`로 구분하고, 원본을 처리 결과로 덮어쓰지 않는다.
6. 목록 정렬과 기간 조건은 Python에서 처리해 복합 색인 없이 동작한다.
7. 모든 조회·저장 전에 Service에서 권한을 검사하며, 파일 다운로드도 케이스 접근 권한을 확인한다.
8. Firestore 장애는 `StorageError`, 중복은 `ConflictError`, 없는 데이터는 `NotFoundError`로 통일한다.

---

### 8. 설계의 제한 사항

- 목록 화면은 케이스마다 담당자 문서를 한 번씩 조회하므로 케이스 수가 많으면 느려진다.
- 등록일 기간 필터와 정렬을 Python에서 하므로 대량 데이터에는 적합하지 않다(소규모 시연 기준).
- 파일 저장과 Firestore 저장은 원자적이지 않아, 정리 단계까지 실패하면 고아 파일이 남을 수 있다.
- 로그인 세션은 서버 메모리에 보관하므로 앱을 재시작하면 다시 로그인해야 한다(Firestore에 저장하지 않음).
- 조회 전용(READ_ONLY) 접근 권한은 구현하지 않았다.

---

### 9. 미결정 사항

| 항목 | 내용 | 영향 모듈 |
| --- | --- | --- |
| 파일 저장소 | 배포 환경의 저장 위치 (현재 `FILE_STORAGE_ROOT` 기준 로컬 경로) | 영상 관리, 배포 |
| `dicom_meta` 저장 | 모델은 정의되어 있으나 등록 시 저장하지 않음 | 케이스 등록, 뷰어 |
| ROI 단독 분석 기록 | 영상처리 없이 원본 ROI만 분석한 결과는 저장하지 않음 | 영상처리 |
| `users` 시간 필드 | `last_login_at` 등은 앱에서 갱신하지 않음 | 인증 |

---

### 10. v1.3 대비 변경 사항

| 항목 | v1.3 | v2.0 (최종 구현) |
| --- | --- | --- |
| 컬렉션 | 8개 고정, 추가 금지 | 10개: `counters`, `review_records`, `case_history` 추가, `process_types` 미사용 |
| 케이스 ID | 자동 ID | `C-0001` 순번 (`counters`) |
| 케이스 상태 | `검토 대기` / `검토 중` / `검토 완료` | `미배정` / `배정 완료` / `검토 중` / `검토 완료` |
| 배정 판단 | `assigned_{case_id}` 문서 존재 | 상태값 `배정 완료` + `case_assignees/{case_id}` 문서 |
| 배정 필드 | `user_uid`, `access_type`(ASSIGNED/READ_ONLY) | `user_id`, `assigned_by` (조회 전용 없음) |
| 검토 기록 | `cases.review_records` Array | `review_records` 컬렉션 (영상·처리 결과 연결) |
| 변경 이력 | 없음 | `case_history` 컬렉션 |
| 케이스 필드 | `exam_at`, `memo`, `review_records` | 세 필드 삭제, `dicom_meta`(선택) 추가 |
| 처리 결과 필드 | `process_type_id` | `processing_type_id`, `algorithm_version`, `error_message` |
| 알고리즘 정의 | `process_types` 컬렉션 | `services/processing.py` 코드 (폐 분할 추가) |
| 파일 필드 | 기본 메타데이터 | `sha256` 추가 (중복 등록 방지) |
| 허용 확장자 | png, jpg, jpeg | `dcm` 추가 |
