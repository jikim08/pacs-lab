'''케이스를 DB에 저장·수정 및 조회'''
from collections.abc import Callable
from datetime import datetime

from google.api_core.exceptions import GoogleAPICallError, RetryError
from google.cloud import firestore
from google.cloud.firestore_v1 import FieldFilter

from src.exception import NotFoundError, StorageError
from src.firebase_client import get_db


# 케이스 ID 순번: counters/cases 문서의 next 값 (첫 등록 때 자동 생성, 1부터)
_COUNTER_COLLECTION = "counters"
_CASE_COUNTER_ID = "cases"
_CASE_ID_PREFIX = "C-"


def format_case_id(number: int) -> str:
    """순번 → 케이스 ID (예: 1 → C-0001, 10000 → C-10000)."""
    return f"{_CASE_ID_PREFIX}{number:04d}"


# DB에 케이스 데이터 저장. 케이스 ID는 등록 순서대로 C-0001, C-0002 ...
# 번호 읽기·케이스 생성·번호 올리기를 한 트랜잭션으로 해서 동시에 등록해도 번호가 겹치지 않는다.
# 그 번호의 케이스가 이미 있으면(번호표를 지운 경우 등) 다음 번호로 넘어가 덮어쓰지 않는다.
def save_case(case_data:dict) -> str:
    db = get_db()
    counter_ref = db.collection(_COUNTER_COLLECTION).document(_CASE_COUNTER_ID)

    # 데이터에 생성 및 수정 시각 추가
    data = {
        **case_data,
        "created_at" : firestore.SERVER_TIMESTAMP,
        "updated_at" : firestore.SERVER_TIMESTAMP
    }

    @firestore.transactional
    def create_with_next_id(transaction) -> str:
        counter = counter_ref.get(transaction=transaction)
        number = (counter.to_dict() or {}).get("next", 1) if counter.exists else 1
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            number = 1  # 번호표 값이 잘못되었으면 1부터 빈 번호를 찾는다
        while True:
            case_ref = db.collection("cases").document(format_case_id(number))
            if not case_ref.get(transaction=transaction).exists:
                break
            number += 1
        transaction.create(case_ref, data)
        transaction.set(counter_ref, {"next": number + 1})
        return case_ref.id

    try:
        return create_with_next_id(db.transaction())
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("케이스를 저장하지 못했습니다.") from error


# DB에서 케이스 목록 조회 (등록 시각 최신순)
def list_cases(limit: int = 50) -> list[dict]:
    db = get_db()

    query = (
        db.collection("cases")
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .limit(limit)
    )

    return [{"case_id": doc.id, **doc.to_dict()} for doc in query.stream()]


# 케이스 일부 필드 수정 (updated_at은 서버 시각). 없는 케이스는 NotFoundError
# check(case)를 주면 같은 트랜잭션 안에서 최신 케이스로 먼저 확인한다 (예: 미배정인지).
# 확인과 저장 사이에 배정되는 경우를 막기 위함: 배정(review 저장소)도 트랜잭션이라 겹치면 Firestore가 다시 실행하고,
# 다시 실행할 때 check가 바뀐 상태를 보고 거절한다.
# 사용처: services/case.py update_case (검사 수정)
def update_case(case_id: str, fields: dict, check: Callable[[dict], None] | None = None) -> None:
    db = get_db()
    case_ref = db.collection("cases").document(case_id)
    data = {**fields, "updated_at": firestore.SERVER_TIMESTAMP}

    @firestore.transactional
    def update_in_transaction(transaction) -> None:
        document = case_ref.get(transaction=transaction)
        if not document.exists:
            raise NotFoundError("존재하지 않는 케이스입니다.")
        if check is not None:
            check({"case_id": document.id, **document.to_dict()})
        transaction.update(case_ref, data)

    try:
        update_in_transaction(db.transaction())
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("케이스를 수정하지 못했습니다.") from error


# DB에서 케이스 1건 조회, 없으면 None
def get_case(case_id: str) -> dict | None:
    db = get_db()

    document = db.collection("cases").document(case_id).get()

    if not document.exists:
        return None

    return {"case_id": document.id, **document.to_dict()}

# 조건에 맞는 케이스 검색 (등록 시각 최신순)
# 일치 조건은 Firestore where로 범위를 줄이고, 모든 조건 확인과 정렬은 Python에서 처리 → 복합 색인 불필요
# created_from 이상, created_to 미만 (끝 시각은 포함하지 않음)
# 모든 매개변수의 기본값이 None이다. 그렇기에 모든 조건은 선택사항이 될 수 있다.
def search_cases(
    case_id: str | None = None,
    status: str | None = None,
    exam_type: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> list[dict]:
    try:
        if case_id is not None:
            # 케이스 ID는 문서 ID이므로 1건 직접 조회
            case = get_case(case_id)
            cases = [] if case is None else [case]
        else:
            query = get_db().collection("cases")
            # 조건이 존재한다면 where 붙여서 검색
            # case_id 는 위에서 처리, created_from / to 는 _matches에서 조건 적용.
            # 필드 일치 조건과 범위 조건을 함께 사용하면 Firestore에서 복합 색인이 필요하다.
            # 그렇기에 필드 일치 조건은 Firestore에서, 범위 조건은 Python에서 확인하도록 작성했다.
            if status is not None:
                query = query.where(filter=FieldFilter("status", "==", status))
            if exam_type is not None:
                query = query.where(filter=FieldFilter("exam_type", "==", exam_type))
            cases = [{"case_id": doc.id, **doc.to_dict()} for doc in query.stream()]
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("케이스를 검색하지 못했습니다.") from error

    matched = [
        case for case in cases
        if _matches(case, status, exam_type, created_from, created_to)
    ]
    return sorted(matched, key=lambda case: case["created_at"], reverse=True)


def _matches(
    case: dict,
    status: str | None,
    exam_type: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
) -> bool:
    """케이스가 모든 검색 조건을 만족하는지 확인한다."""
    created_at = case.get("created_at")
    if created_at is None:
        return False
    if status is not None and case.get("status") != status:
        return False
    if exam_type is not None and case.get("exam_type") != exam_type:
        return False
    if created_from is not None and created_at < created_from:
        return False
    if created_to is not None and created_at >= created_to:
        return False
    return True