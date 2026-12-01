'''케이스 등록·조회 규칙 처리 및 repositories에 요청'''
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import get_args

from src.models import CaseStatus
from src.repositories.case import save_case, list_cases, get_case, search_cases
from src.repositories.case import update_case as update_case_fields
from src.repositories.patient import patient_exists, get_patient, get_patients
from src.repositories.department import department_exists, get_department
from src.services.access_policy import require_case_access, require_case_registration, require_case_read
from src.repositories.review import get_case_assignment
from src.exception import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from src.repositories.image import list_case_files


# 한국 시간(UTC+9). 등록일 기간은 한국 날짜 기준
_KST = timezone(timedelta(hours=9))

# 케이스 ID 규칙 (Firestore 자동 ID: 영문·숫자)
_CASE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")

# 케이스 등록 시 초기 상태 (models.CaseStatus 값만 허용)
# 초기값을 "미배정" 이라는 문자열로 작성하면, 오타를 내도 아무도 잡지 못함. 그렇기에 상수로 저장.
_INITIAL_STATUS: CaseStatus = "미배정"


# 검사 등록. 검사일(exam_at)은 받지도 저장하지도 않는다 (등록일 created_at만 사용, 2026-12-02 팀 결정)
def create_case(
    patient_id: str,
    department_id: str,
    exam_type: str,
    exam_info: str,
    created_by: str,
) -> str:

    # 등록 권한 검사
    created_by = created_by.strip()
    require_case_registration(created_by)

    # 필수 항목 조사
    required_fields = {
        "환자" : patient_id,
        "진료과" : department_id,
        "검사 종류" : exam_type,
        "등록자" : created_by
    }
    
    #필수 항목 미포함 시 ValidationError
    for name, value in required_fields.items():
        if not value or not value.strip():
            raise ValidationError(f"{name} 정보가 필요합니다.")

    # 앞뒤 공백을 제거한 ID로 조회
    # 환자 및 진료과 존재 여부 확인
    patient_id = patient_id.strip()
    department_id = department_id.strip()

    if not patient_exists(patient_id):
        raise ValidationError("등록되지 않은 환자입니다.")

    if not department_exists(department_id):
        raise ValidationError("등록되지 않은 진료과입니다.")
    
    case_data = {
        "patient_id": patient_id.strip(),
        "department_id": department_id.strip(),
        "exam_type": exam_type.strip(),
        "exam_info": exam_info.strip(),
        "created_by": created_by.strip(),
        # 초기값을 문자열이 아닌 상수로 저장
        "status": _INITIAL_STATUS,
    }

    #repositories에 저장 요청
    return save_case(case_data)


# ── 검사 수정 (2026-12-02: 본인이 등록한 미배정 검사만, 검사명과 원본 영상만 고칠 수 있다) ──

MAX_EXAM_INFO_CHARS = 100  # 검사명 최대 글자 수 (등록 화면 입력칸과 같음)

MSG_EDIT_NOT_OWNER = "본인이 등록한 검사만 수정할 수 있습니다."
# 미배정이 아니면 수정할 수 없다 (검사 목록 수정 버튼 안내와 같은 문구)
MSG_EDIT_BLOCKED_BY_STATUS = {
    "배정 완료": "검토 담당자가 배정되어 지금은 수정할 수 없습니다.",
    "검토 중": "검토가 진행 중이라 지금은 수정할 수 없습니다.",
    "검토 완료": "검토가 끝난 검사는 수정할 수 없습니다.",
}
MSG_EDIT_NOT_NOW = "지금은 수정할 수 없습니다."


def _check_editable(uid: str, case: dict) -> None:
    """본인이 등록한 미배정 검사인지 (아니면 PermissionDeniedError / ConflictError)."""
    if (case.get("created_by") or "").strip() != uid:
        raise PermissionDeniedError(MSG_EDIT_NOT_OWNER)
    status = case.get("status")
    if status != _INITIAL_STATUS:
        raise ConflictError(MSG_EDIT_BLOCKED_BY_STATUS.get(status, MSG_EDIT_NOT_NOW))


# 검사를 고칠 수 있는지 확인하고 케이스를 돌려준다
# 등록 담당자 + 본인이 등록 + 미배정. 없는 케이스는 NotFoundError
# 사용처: update_case, services/image.py 검사 수정의 영상 추가·빼기
def require_case_editable(uid: str, case_id: str) -> dict:
    uid = (uid or "").strip()
    require_case_registration(uid)

    if not case_id or not case_id.strip():
        raise ValidationError("케이스 ID가 필요합니다.")

    case = get_case(case_id.strip())
    if case is None:
        raise NotFoundError("존재하지 않는 케이스입니다.")

    _check_editable(uid, case)
    return case


# 검사명 수정 (환자·장비·상태·등록자는 바꾸지 않는다)
# 미배정 확인과 저장을 한 트랜잭션으로 해서, 그사이 배정되면 ConflictError로 거절한다
# 영상 추가·빼기보다 먼저 불러 수정 가능 여부를 확정한다 (검사명이 그대로여도 updated_at만 바뀜)
# 사용처: ui/case_register.py 검사 수정 저장
def update_case(uid: str, case_id: str, exam_info: str) -> None:
    if not isinstance(exam_info, str):
        raise ValidationError("검사명 형식이 올바르지 않습니다.")
    exam_info = exam_info.strip()
    if not exam_info:
        raise ValidationError("검사명을 입력하세요.")
    if len(exam_info) > MAX_EXAM_INFO_CHARS:
        raise ValidationError(f"검사명은 {MAX_EXAM_INFO_CHARS}자 이하로 입력하세요.")

    case = require_case_editable(uid, case_id)
    uid = uid.strip()
    update_case_fields(case["case_id"], {"exam_info": exam_info}, check=lambda latest: _check_editable(uid, latest))


# 검사 등록 화면의 환자 조회 (환자번호를 입력하면 이름·성별·생년월일을 채움)
# 등록 권한 필요, 빈 번호는 ValidationError, 없는 환자는 NotFoundError
# 사용처: ui/case_register.py 환자번호 조회 버튼
def get_patient_info(uid: str, patient_id: str) -> dict:
    require_case_registration(uid)

    patient_id = (patient_id or "").strip()
    if not patient_id:
        raise ValidationError("환자번호를 입력하세요.")

    patient = get_patient(patient_id)
    if patient is None:
        raise NotFoundError("등록되지 않은 환자입니다.")

    return patient


# 목록의 케이스마다 환자 정보를 "patient"로 붙인다 (상세 조회와 같은 모양, 없는 환자는 None)
# 같은 환자는 한 번만, 전체를 한 번의 요청으로 읽는다
# 사용처: get_case_list, search_case_list → ui/components/exam_list.py (검사 목록·검토 배정 화면의 환자명·성별·나이)
def _with_patients(cases: list[dict]) -> list[dict]:
    patients = get_patients(case.get("patient_id") for case in cases)
    return [
        {**case, "patient": patients.get((case.get("patient_id") or "").strip())}
        for case in cases
    ]


# 케이스 목록 조회
# 결과가 없으면 빈 리스트 반환 - 화면에서 빈 목록 안내
# 케이스마다 환자 정보(patient)를 함께 반환
def get_case_list(uid: str, limit: int = 50) -> list[dict]:
    require_case_read(uid)

    if limit <= 0:
        raise ValidationError("조회 개수는 1 이상이어야 합니다.")

    return _with_patients(list_cases(limit))


# 케이스 상세 조회
# 없는 케이스는 NotFoundError
# 환자·진료과 정보를 함께 반환, 참조 대상이 없으면 None (화면에서 찾을 수 없음 안내)
# 영상 목록(원본·결과)을 "files"로 함께 반환 (등록 오래된 순)
# 케이스의 원본 영상, 처리 결과 및 검토 상태를 확인한다고 했으니, 원본과 결과 모두 가져옴.
# 실제 화면에서는 kind로 구분하면 됩니당~
def get_case_detail(uid: str, case_id: str) -> dict:
    require_case_read(uid)

    if not case_id or not case_id.strip():
        raise ValidationError("케이스 ID가 필요합니다.")

    case = get_case(case_id.strip())

    if case is None:
        raise NotFoundError("존재하지 않는 케이스입니다.")

    # 케이스별 권한: ADMIN·REGISTRAR 전체, REVIEWER는 배정된 케이스만
    require_case_access(uid, case, get_case_assignment(case["case_id"]))

    patient_id = case.get("patient_id")
    department_id = case.get("department_id")

    return {
        **case,
        "patient": get_patient(patient_id) if patient_id else None,
        "department": get_department(department_id) if department_id else None,
        # 상세 조회 결과에 files 라는 key 하나 생김.
        "files": list_case_files(case["case_id"]),
    }


# 검색어 입력값 정리: 없거나 빈 문자열이면 None(조건 없음)
def _optional_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{name} 형식이 올바르지 않습니다.")
    return value.strip() or None


# 한국 시간 기준 그날 0시
def _start_of_day_kst(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=_KST)


# 케이스 검색·필터 (CASE-04, CASE-05)
# 모든 조건은 선택. 여러 조건을 주면 모두 만족하는 케이스만 등록 최신순으로 반환 (케이스마다 환자 정보 patient 포함)
# 기간은 등록일(created_at) 기준, 한국 날짜로 start_date ~ end_date (양 끝 포함)
def search_case_list(
    uid: str,
    case_id: str | None = None,
    status: str | None = None,
    exam_type: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = 50,
) -> list[dict]:
    require_case_read(uid)

    if limit <= 0:
        raise ValidationError("조회 개수는 1 이상이어야 합니다.")

    case_id = _optional_text(case_id, "케이스 ID")
    if case_id is not None and _CASE_ID_PATTERN.fullmatch(case_id) is None:
        raise ValidationError("케이스 ID 형식이 올바르지 않습니다.")

    status = _optional_text(status, "검토 상태")
    if status is not None and status not in get_args(CaseStatus):
        allowed = ", ".join(get_args(CaseStatus))
        raise ValidationError(f"검토 상태는 {allowed} 중 하나여야 합니다.")

    exam_type = _optional_text(exam_type, "검사 종류")

    for value, name in ((start_date, "시작일"), (end_date, "종료일")):
        if value is not None and (not isinstance(value, date) or isinstance(value, datetime)):
            raise ValidationError(f"{name}은 날짜여야 합니다.")

    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValidationError("시작일은 종료일보다 늦을 수 없습니다.")

    created_from = _start_of_day_kst(start_date) if start_date is not None else None
    created_to = _start_of_day_kst(end_date + timedelta(days=1)) if end_date is not None else None

    cases = search_cases(
        case_id=case_id,
        status=status,
        exam_type=exam_type,
        created_from=created_from,
        created_to=created_to,
    )
    # 건수를 자른 뒤 남은 케이스의 환자 정보만 읽는다
    return _with_patients(cases[:limit])