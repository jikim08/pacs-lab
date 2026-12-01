"""검사 목록 데이터 (검사 목록·검토 배정 화면이 함께 쓴다).

- get_exams: 검사 전체 (상태 카드·업무 현황용) ← services.case.get_case_list
- search_exams: 검색 조건에 맞는 검사 (표용) ← services.case.search_case_list
- assigned_to: 그중 이 사용자에게 배정된 검사 (검사 목록의 내 담당 탭)
불러오는 건수 제한은 두지 않는다.
서비스 결과를 화면용 ExamRecord로 바꾸고 세션에 잠시 저장(캐시)한다.
검사 등록·수정·배정 뒤에는 refresh_exams()로 다음 화면 표시 때 새로 불러오게 한다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import streamlit as st

from src.ui.components.user import CurrentUser
from src.ui.components.widgets import KST, clean, today

_logger = logging.getLogger(__name__)

# 검사 상태 4가지. DB(cases.status)에 저장된 값 그대로이며 models.py의 CaseStatus와 같은 글자다.
STATUS_UNASSIGNED = "미배정"  # 아직 검토 담당자가 배정되지 않음
STATUS_ASSIGNED = "배정 완료"  # 배정됐지만 검토를 시작하지 않음
STATUS_REVIEWING = "검토 중"  # 검토 시작 ~ 검토 완료 전
STATUS_DONE = "검토 완료"
STATUS_OPTIONS = (STATUS_UNASSIGNED, STATUS_ASSIGNED, STATUS_REVIEWING, STATUS_DONE)

# 검사 장비 선택지 (DB cases.exam_type 값). 검사 등록 화면의 선택칸과 검사 목록의 장비 필터가 함께 쓴다.
MODALITY_OPTIONS = ("CT", "MR", "CR", "US")

ALL = "전체"  # 검색 조건: 전체
DEFAULT_RANGE_DAYS = 7  # 등록일 검색 기본값: 오늘을 포함한 최근 7일
EXAM_CACHE_SECONDS = 30  # 이 시간(초) 안에는 목록을 다시 불러오지 않는다
# 건수 제한 없음: 팀원 함수가 limit을 꼭 받으므로 Firestore가 받는 가장 큰 값(int32 최댓값)을 넘긴다
NO_LIMIT = 2**31 - 1

MSG_LOAD_FAILED = "검사 목록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."

_CACHE_KEY = "_pacs_exams_cache"  # (uid, 불러온 시각, 목록)
_SEARCH_CACHE_KEY = "_pacs_exams_search_cache"  # {(uid, 상태, 장비, 시작일, 종료일): (불러온 시각, 목록)}


@dataclass(frozen=True)
class ExamRecord:
    """검사 목록 한 줄과 상세 패널에 표시할 정보."""

    case_id: str
    accession_no: str  # 접수번호 (팀 데이터에 없어 case_id와 같은 값)
    patient_id: str
    patient_name: str
    patient_sex: str  # "남" / "여" / ""
    patient_age: int | None
    modality: str  # 검사 장비 (exam_type): CT, MR, CR, US ...
    exam_name: str  # 검사명 (exam_info)
    exam_at: datetime | None  # 검사 시각 (상세 패널에만 표시)
    registered_at: datetime  # 등록 시각 (목록 시간 표시·정렬·기간 검색 기준)
    status: str  # STATUS_OPTIONS 중 하나
    department: str  # 진료과 이름 (없으면 "")
    created_by: str  # 등록자 UID
    assignee_uid: str | None = None  # 검토 담당자 UID (미배정이면 None)


@dataclass(frozen=True)
class SearchFilter:
    query: str  # 환자명·환자 ID·케이스 ID 검색어
    start: date | None  # 등록일 시작 (포함). None이면 기간 제한 없음
    end: date | None  # 등록일 끝 (포함). None이면 기간 제한 없음
    modality: str  # 검사 장비 또는 ALL
    status: str  # 상태 또는 ALL


# ── 불러오기 ─────────────────────────────────────────────────────────────────

def load_exams(user: CurrentUser) -> list[ExamRecord]:
    """검사 전체를 불러와 ExamRecord로 바꾼다 (services.case.get_case_list, 케이스마다 patient·department 포함).

    조회 실패는 그대로 올리고(get_exams가 처리), 값이 잘못된 케이스는 그 건만 빼고 로그를 남긴다.
    """
    # 함수 안에서 불러와, Firebase 설정이 없어도 이 파일을 불러올 수 있게 한다.
    from src.services.case import get_case_list

    return _to_exams(user, get_case_list(user.uid, limit=NO_LIMIT))


def _to_exams(user: CurrentUser, cases: list[dict]) -> list[ExamRecord]:
    """서비스가 돌려준 케이스에 담당자(services.review.get_assignees)를 붙여 ExamRecord로 바꾼다 (순서 유지)."""
    from src.services.review import get_assignees

    assignees = get_assignees(user.uid, [clean(case.get("case_id")) for case in cases])

    exams = []
    for case in cases:
        try:
            exams.append(_exam_from_case(case, assignees.get(clean(case.get("case_id")))))
        except ValueError:
            _logger.warning("검사 목록에서 제외한 케이스: %s", case.get("case_id"), exc_info=True)
    return exams


_SEX_LABELS = {"M": "남", "MALE": "남", "남": "남", "남성": "남", "F": "여", "FEMALE": "여", "여": "여", "여성": "여"}


def _exam_from_case(case: Mapping[str, object], assignee_uid: str | None) -> ExamRecord:
    """케이스 1건(patient·department 포함)과 담당자 UID를 ExamRecord로 바꾼다.

    케이스 ID, 등록 시각, 상태를 알 수 없으면 ValueError (load_exams가 그 건만 제외).
    """
    case_id = clean(case.get("case_id"))
    registered_at = _to_datetime(case.get("created_at"))
    if not case_id or registered_at is None:
        raise ValueError("케이스 ID 또는 등록 시각(created_at)이 없습니다.")
    status = clean(case.get("status"))
    if status not in STATUS_OPTIONS:
        raise ValueError(f"알 수 없는 상태 값입니다: {status!r}")
    patient = case.get("patient") or {}
    department = case.get("department") or {}
    return ExamRecord(
        case_id=case_id,
        accession_no=clean(case.get("accession_no")) or case_id,
        patient_id=clean(case.get("patient_id")),
        patient_name=clean(patient.get("name")) or "-",
        patient_sex=_SEX_LABELS.get(clean(patient.get("sex")).upper(), ""),
        patient_age=_age(patient.get("birth_date")),
        modality=clean(case.get("exam_type")),
        exam_name=clean(case.get("exam_info")),
        exam_at=_to_datetime(case.get("exam_at")),
        registered_at=registered_at,
        status=status,
        department=clean(department.get("name")),
        created_by=clean(case.get("created_by")),
        assignee_uid=assignee_uid,
    )


def _to_datetime(value: object) -> datetime | None:
    """Firestore 시각 값(또는 ISO 글자)을 시간대 있는 datetime으로. 시간대가 없으면 한국 시간으로 본다."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=KST)


def _age(birth_date: object) -> int | None:
    """생년월일로 오늘(한국 시간) 기준 만 나이. 알 수 없으면 None."""
    if isinstance(birth_date, datetime):
        born = birth_date.date()
    elif isinstance(birth_date, date):
        born = birth_date
    else:
        try:
            born = date.fromisoformat(clean(birth_date))
        except ValueError:
            return None
    now = today()
    age = now.year - born.year - ((now.month, now.day) < (born.month, born.day))
    return age if age >= 0 else None


def get_exams(user: CurrentUser) -> tuple[list[ExamRecord], bool]:
    """세션 캐시를 거쳐 검사 목록을 가져온다. (목록, 불러오기 실패 여부)

    캐시는 uid가 같을 때만 쓰고, 실패하면 캐시에 남기지 않아 다음 표시 때 다시 시도한다.
    """
    cached = st.session_state.get(_CACHE_KEY)
    now = time.monotonic()
    if cached is not None and cached[0] == user.uid and now - cached[1] < EXAM_CACHE_SECONDS:
        return cached[2], False
    try:
        exams = load_exams(user)
    except Exception:
        _logger.exception("검사 목록 불러오기 실패")
        return [], True
    st.session_state[_CACHE_KEY] = (user.uid, now, exams)
    return exams, False


def refresh_exams() -> None:
    """목록·검색 캐시를 지워 다음 화면 표시 때 새로 불러오게 한다 (등록·수정·배정·검색 후 호출)."""
    st.session_state.pop(_CACHE_KEY, None)
    st.session_state.pop(_SEARCH_CACHE_KEY, None)


# ── 검색 ─────────────────────────────────────────────────────────────────────

def default_filter(all_dates: bool = False) -> SearchFilter:
    """기본 검색 조건: 최근 7일, 전체. all_dates면 기간 제한도 없음(모든 검사)."""
    if all_dates:
        return SearchFilter("", None, None, ALL, ALL)
    end = today()
    return SearchFilter("", end - timedelta(days=DEFAULT_RANGE_DAYS - 1), end, ALL, ALL)


def assigned_to(user: CurrentUser, exams: list[ExamRecord]) -> list[ExamRecord]:
    """이 사용자에게 배정된 검사만 (배정 완료·검토 중·검토 완료, 순서 유지)."""
    return [exam for exam in exams if exam.assignee_uid == user.uid]


def search_exams(user: CurrentUser, condition: SearchFilter) -> tuple[list[ExamRecord], bool]:
    """검색 조건에 맞는 검사 (등록 최신순). (목록, 실패 여부)

    - 상태·검사 장비·등록일 기간·정렬·최대 건수: services.case.search_case_list
    - 검색어(환자명·환자 ID·케이스 ID 부분 일치): 서비스에 없는 기능이라 서비스 결과 안에서 화면이 거른다.
      서비스에 검색어 기능이 생기면 _match_query 대신 그 인자를 넘기면 된다.
    같은 조건은 잠시 저장해 두고 다시 조회하지 않는다 (줄을 누를 때마다 다시 그려지므로).
    """
    key = (user.uid, condition.status, condition.modality, condition.start, condition.end)
    cache = st.session_state.setdefault(_SEARCH_CACHE_KEY, {})
    now = time.monotonic()
    hit = cache.get(key)
    if hit is not None and now - hit[0] < EXAM_CACHE_SECONDS:
        exams = hit[1]
    else:
        try:
            exams = _search(user, condition)
        except Exception:
            _logger.exception("검사 검색 실패")
            return [], True
        cache[key] = (now, exams)
    return [exam for exam in exams if _match_query(exam, condition.query)], False


def _search(user: CurrentUser, condition: SearchFilter) -> list[ExamRecord]:
    from src.services.case import search_case_list

    cases = search_case_list(
        user.uid,
        status=None if condition.status == ALL else condition.status,
        exam_type=None if condition.modality == ALL else condition.modality,
        start_date=condition.start,
        end_date=condition.end,
        limit=NO_LIMIT,
    )
    return _to_exams(user, cases)


def _match_query(exam: ExamRecord, query: str) -> bool:
    """검색어가 환자명·환자 ID·케이스 ID 중 하나에 들어 있으면 True (대소문자 무시, 빈 검색어는 모두 True)."""
    query = query.strip().lower()
    return not query or any(query in value.lower() for value in (exam.patient_name, exam.patient_id, exam.case_id))


def patient_meta(exam: ExamRecord) -> str:
    """성별 · 나이 (예: 남 · 40세)."""
    age = f"{exam.patient_age}세" if exam.patient_age is not None else "-"
    return f"{exam.patient_sex or '-'} · {age}"
