"""Firestore 검토 담당자 배정, 검토 기록(메모·리포트), 업무 변경 이력 관리.

컬렉션
- case_assignees/{case_id}  : 케이스의 현재 담당자 1명
- review_records/{review_id}: 메모·리포트 (수정도 새 문서로 추가)
- case_history/{history_id} : 담당자·상태 변경 이력
권한과 상태 규칙은 services/review.py에서 검사하고, 여기서는 저장과 조회만 한다.
저장 시각(assigned_at, created_at, updated_at)은 저장할 때 Firebase 서버 시각(SERVER_TIMESTAMP)으로 넣는다.
화면 시계용 서버 시각 조회(get_server_time)도 여기에 둔다.
"""

from datetime import datetime
from typing import cast

from google.api_core.exceptions import Conflict, GoogleAPICallError, RetryError
from google.cloud import firestore
from google.cloud.firestore_v1 import DocumentSnapshot, FieldFilter

from src.exception import ConflictError, NotFoundError, StorageError, ValidationError
from src.firebase_client import get_db
from src.models import CaseAssignment, CaseHistory, ReviewRecord


_ASSIGNMENTS_COLLECTION = "case_assignees"
_RECORDS_COLLECTION = "review_records"
_HISTORY_COLLECTION = "case_history"
_CASES_COLLECTION = "cases"

# Firestore 연결·저장 실패 (ValueError: 인증 설정 없음, 트랜잭션 재시도 초과)
_STORAGE_ERRORS = (GoogleAPICallError, RetryError, ValueError)


# Firestore 문서 ID로 쓸 수 없는 값을 막는다
def _validate_id(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or "/" in value or value in (".", ".."):
        raise ValidationError("올바른 식별자가 필요합니다.")


# 문서 ID로 쓸 필드를 데이터에서 빼서 (ID, 나머지 데이터)로 나눈다. 원본은 바꾸지 않는다
def _split_id(data: dict, id_field: str) -> tuple[str, dict]:
    copied = dict(data)
    document_id = copied.pop(id_field, None)
    _validate_id(document_id)
    return document_id, copied


# 읽은 문서에 문서 ID를 id_field로 다시 채운다
def _read_document(document: DocumentSnapshot, id_field: str) -> dict:
    return {**(document.to_dict() or {}), id_field: document.id}


# created_at 오름차순, 시각이 같으면 ID순. created_at이 없는 문서는 제외
def _sorted_by_time(items: list[dict], id_field: str) -> list[dict]:
    valid = [item for item in items if isinstance(item.get("created_at"), datetime)]
    return sorted(valid, key=lambda item: (item["created_at"], item[id_field]))


# case_id가 같은 문서를 모두 읽는다 (정렬은 Python에서 하므로 복합 색인 불필요)
def _query_by_case(collection: str, case_id: str, id_field: str, message: str) -> list[dict]:
    _validate_id(case_id)
    try:
        query = get_db().collection(collection).where(filter=FieldFilter("case_id", "==", case_id))
        return [_read_document(document, id_field) for document in query.stream()]
    except _STORAGE_ERRORS as error:
        raise StorageError(message) from error


# ── 담당자 배정 ──────────────────────────────────────────────────────────────

def get_case_assignment(case_id: str) -> CaseAssignment | None:
    """현재 담당자 정보를 조회한다. 미배정이면 None.

    사용처: services/review.py(배정·검토 권한, 재배정 확인, get_assignees → 검사 목록의 내 담당·업무 현황),
            services/processing.py(처리·조회 권한)
    """
    _validate_id(case_id)
    try:
        document = get_db().collection(_ASSIGNMENTS_COLLECTION).document(case_id).get()
    except _STORAGE_ERRORS as error:
        raise StorageError("담당자 정보를 조회하지 못했습니다.") from error
    if not document.exists:
        return None
    return cast(CaseAssignment, _read_document(document, "case_id"))


def save_case_assignment(assignment: CaseAssignment) -> None:
    """현재 담당자 정보를 저장한다. 같은 케이스의 기존 배정은 교체한다. assigned_at은 서버 시각.

    배정 권한과 재배정 가능 여부는 서비스에서 검사한다.
    사용처: services/review.assign_reviewer (← ui/review_assign.py 배정하기 버튼)
    """
    case_id, data = _split_id(assignment, "case_id")
    data["assigned_at"] = firestore.SERVER_TIMESTAMP
    try:
        get_db().collection(_ASSIGNMENTS_COLLECTION).document(case_id).set(data)
    except _STORAGE_ERRORS as error:
        raise StorageError("담당자 정보를 저장하지 못했습니다.") from error


# ── 검토 기록(메모·리포트) ───────────────────────────────────────────────────

def save_review_record(record: ReviewRecord) -> None:
    """메모 또는 리포트를 새 문서로 저장한다 (created_at·updated_at은 서버 시각). 같은 review_id가 있으면 ConflictError.

    사용처: services/review.save_memo, save_report (← ui/case_detail.py 메모·리포트 저장)
    """
    review_id, data = _split_id(record, "review_id")
    data["created_at"] = data["updated_at"] = firestore.SERVER_TIMESTAMP
    try:
        get_db().collection(_RECORDS_COLLECTION).document(review_id).create(data)
    except Conflict as error:
        raise ConflictError("이미 저장된 검토 기록입니다.") from error
    except _STORAGE_ERRORS as error:
        raise StorageError("검토 기록을 저장하지 못했습니다.") from error


def list_review_records(case_id: str) -> list[ReviewRecord]:
    """케이스의 메모·리포트를 작성 시간 오름차순으로 반환한다. 없으면 빈 리스트.

    사용처: services/review.list_review_records(→ ui/case_detail.py 최신·이전 메모와 리포트),
            services/review의 검토 완료 조건(리포트 1건 이상) 확인
    """
    records = _query_by_case(_RECORDS_COLLECTION, case_id, "review_id", "검토 기록을 조회하지 못했습니다.")
    return cast(list[ReviewRecord], _sorted_by_time(records, "review_id"))


# ── 변경 이력 ────────────────────────────────────────────────────────────────

def save_case_history(history: CaseHistory) -> None:
    """담당자 또는 상태 변경 이력을 새 문서로 저장한다 (created_at은 서버 시각). 같은 history_id가 있으면 ConflictError.

    사용처: services/review.assign_reviewer(배정 이력),
            services/review.save_pending_history(저장하지 못한 배정 이력 다시 저장 ← ui/review_assign.py)
    """
    history_id, data = _split_id(history, "history_id")
    data["created_at"] = firestore.SERVER_TIMESTAMP
    try:
        get_db().collection(_HISTORY_COLLECTION).document(history_id).create(data)
    except Conflict as error:
        raise ConflictError("이미 저장된 변경 이력입니다.") from error
    except _STORAGE_ERRORS as error:
        raise StorageError("변경 이력을 저장하지 못했습니다.") from error


def list_case_history(case_id: str) -> list[CaseHistory]:
    """케이스의 담당자·상태 변경 이력을 시간 오름차순으로 반환한다. 없으면 빈 리스트.

    사용처: services/review.list_case_history (지금은 화면에서 쓰지 않음)
    """
    items = _query_by_case(_HISTORY_COLLECTION, case_id, "history_id", "변경 이력을 조회하지 못했습니다.")
    return cast(list[CaseHistory], _sorted_by_time(items, "history_id"))


# ── 상태 변경 ────────────────────────────────────────────────────────────────

def change_status_with_history(history: CaseHistory) -> None:
    """케이스 상태 변경과 STATUS_CHANGED 이력 추가를 한 트랜잭션으로 저장한다 (검사 updated_at·이력 created_at은 서버 시각).

    before_value는 현재 상태, after_value는 바꿀 상태.
    케이스 없음: NotFoundError / 그사이 상태가 바뀜 또는 같은 history_id 있음: ConflictError
    사용처: services/review.start_review, complete_review (← ui/case_detail.py 검토 시작·완료 버튼)
    """
    history_id, history_data = _split_id(history, "history_id")
    history_data["created_at"] = firestore.SERVER_TIMESTAMP
    case_id = history["case_id"]
    _validate_id(case_id)
    if history["kind"] != "STATUS_CHANGED" or not history["before_value"] or not history["after_value"]:
        raise ValidationError("상태 변경 이력에는 바꾸기 전과 후의 상태가 필요합니다.")

    # 트랜잭션 안에서는 읽기를 먼저 하고 쓰기를 한다. 충돌하면 Firestore가 자동으로 다시 실행한다
    def _run(transaction) -> None:
        case_ref = db.collection(_CASES_COLLECTION).document(case_id)
        snapshot = case_ref.get(transaction=transaction)
        if not snapshot.exists:
            raise NotFoundError("해당 검사를 찾을 수 없습니다.")
        if (snapshot.to_dict() or {}).get("status") != history["before_value"]:
            raise ConflictError("그사이 검사 상태가 바뀌었습니다. 화면을 새로고침해 주세요.")
        transaction.update(case_ref, {"status": history["after_value"], "updated_at": firestore.SERVER_TIMESTAMP})
        transaction.create(db.collection(_HISTORY_COLLECTION).document(history_id), history_data)

    try:
        db = get_db()
        firestore.transactional(_run)(db.transaction())
    except Conflict as error:
        raise ConflictError("이미 저장된 변경 이력입니다.") from error
    except _STORAGE_ERRORS as error:
        raise StorageError("검사 상태와 변경 이력을 저장하지 못했습니다.") from error


# ── 서버 시각 ────────────────────────────────────────────────────────────────

# 서버 시각을 받으려고 읽기만 하는 문서 ID. 문서가 없어도 되고, 만들지 않는다
_SERVER_TIME_DOCUMENT = "_server_time"


def get_server_time() -> datetime:
    """Firebase 서버의 현재 시각(UTC)을 반환한다. 아무것도 저장하지 않는다.

    문서를 읽으면 서버가 읽은 시각(read_time)을 함께 보내 주므로, 없는 문서를 한 번 읽어 그 시각을 쓴다.
    사용처: services/review.get_server_time (← ui/components/widgets.now: 상단 시계, 오늘 날짜)
    """
    try:
        snapshot = get_db().collection(_ASSIGNMENTS_COLLECTION).document(_SERVER_TIME_DOCUMENT).get()
    except _STORAGE_ERRORS as error:
        raise StorageError("서버 시각을 조회하지 못했습니다.") from error
    if not isinstance(snapshot.read_time, datetime):
        raise StorageError("서버 시각을 조회하지 못했습니다.")
    return snapshot.read_time
