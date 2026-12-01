'''담당자 배정, 검토 시작·완료, 메모와 리포트

상태 흐름: 미배정 → (배정) → 배정 완료 → (검토 시작) → 검토 중 → (검토 완료) → 검토 완료
- 재배정은 배정 완료 상태에서만 가능하다.
- 상태가 바뀔 때마다 STATUS_CHANGED, 담당자가 바뀔 때마다 ASSIGNMENT_CHANGED 이력을 남긴다.
- 권한 판단은 services/access_policy.py, 저장과 조회는 repositories/review.py가 맡는다.
- 시각(배정·이력·메모·리포트)은 저장소가 저장할 때 Firebase 서버 시각(SERVER_TIMESTAMP)으로 넣는다.
- 화면 시계용 서버 시각 조회(get_server_time)도 여기서 연결한다.
'''

import time
from collections.abc import Iterable
from datetime import datetime
from typing import cast
from uuid import uuid4

from src.exception import (
    ConflictError, NotFoundError, PermissionDeniedError, StorageError, ValidationError,
)
from src.models import Case, CaseAssignment, CaseHistory, CaseStatus, ReviewKind, ReviewRecord, User
from src.repositories import case as cases, image as images, processing as processing_records
from src.repositories import review as reviews
from src.repositories.user import get_user, list_reviewers
from src.services import access_policy


_UNASSIGNED: CaseStatus = "미배정"
_ASSIGNED: CaseStatus = "배정 완료"
_REVIEWING: CaseStatus = "검토 중"
_DONE: CaseStatus = "검토 완료"

_ROLE_REVIEWER = "REVIEWER"

MAX_CONTENT_LENGTH = 5000

# 검토 완료 조건: 요약 리포트 1건 이상
REQUIRE_REPORT_TO_COMPLETE = True
MSG_REPORT_REQUIRED = "요약 리포트를 저장해야 검토를 완료할 수 있습니다."

# 배정 이력 저장 재시도 (같은 history_id로 다시 저장하므로 중복되지 않는다)
HISTORY_SAVE_ATTEMPTS = 3
HISTORY_RETRY_SECONDS = 0.3


class HistoryNotSavedError(StorageError):
    """담당자는 바꿨지만 배정 이력을 저장하지 못함.

    history를 보관했다가 save_pending_history로 다시 저장하면 된다.
    """

    def __init__(self, history: CaseHistory):
        super().__init__("담당자는 배정했지만 배정 이력을 저장하지 못했습니다.")
        self.history = history


# ── 입력 정리 ────────────────────────────────────────────────────────────────

def _clean_id(value: str | None, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{name} 정보가 필요합니다.")
    return value.strip()


# 빈 값이면 None (미배정 상태의 기존 담당자 등)
def _optional_id(value: str | None) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _clean_id(value, "기존 담당자")


def _clean_content(content: str | None, name: str) -> str:
    if not isinstance(content, str) or not content.strip():
        raise ValidationError(f"{name} 내용을 입력해 주세요.")
    content = content.strip()
    if len(content) > MAX_CONTENT_LENGTH:
        raise ValidationError(f"{name} 내용은 {MAX_CONTENT_LENGTH}자 이하로 입력해 주세요.")
    return content


def _get_case(case_id: str) -> Case:
    case = cases.get_case(case_id)
    if case is None:
        raise NotFoundError("해당 검사를 찾을 수 없습니다.")
    return cast(Case, case)


def _assignee_uid(assignment: CaseAssignment | None) -> str | None:
    return assignment["user_id"] if assignment else None


# ── 권한 검사: services/access_policy.py 함수에 연결 ─────────────────────────
# 화면은 AppError만 처리하므로 access_policy의 PermissionError를 PermissionDeniedError로 바꾼다

def _require_assigner(uid: str) -> str:
    try:
        access_policy.require_case_assignment(uid)
    except PermissionError as error:
        raise PermissionDeniedError(str(error)) from error
    return uid.strip()


def _require_reviewer(uid: str, case: Case, assignment: CaseAssignment | None) -> str:
    try:
        access_policy.require_case_review(uid, case, assignment)
    except PermissionError as error:
        raise PermissionDeniedError(str(error)) from error
    return uid.strip()


def _require_viewer(uid: str, case: Case, assignment: CaseAssignment | None) -> None:
    try:
        access_policy.require_case_access(uid, case, assignment)
    except PermissionError as error:
        raise PermissionDeniedError(str(error)) from error


# 케이스와 현재 담당자를 읽고 조회 권한을 검사한다
def _readable_case(uid: str, case_id: str) -> Case:
    case = _get_case(case_id)
    _require_viewer(uid, case, reviews.get_case_assignment(case_id))
    return case


# 케이스와 현재 담당자를 읽고 검토 작업 권한을 검사한 뒤 상태를 확인한다
def _reviewable_case(uid: str, case_id: str, status: CaseStatus, message: str) -> Case:
    case = _get_case(case_id)
    _require_reviewer(uid, case, reviews.get_case_assignment(case_id))
    if case.get("status") != status:
        raise ConflictError(message)
    return case


# ── 이력 ─────────────────────────────────────────────────────────────────────

# 시각(created_at)은 저장할 때 서버 시각으로 들어간다
def _new_history(case_id: str, kind: str, before: str | None, after: str, changed_by: str) -> CaseHistory:
    return cast(CaseHistory, {
        "history_id": uuid4().hex,
        "case_id": case_id,
        "kind": kind,
        "before_value": before,
        "after_value": after,
        "changed_by": changed_by,
    })


# 상태 변경과 STATUS_CHANGED 이력을 한 트랜잭션으로 저장 (그사이 상태가 바뀌었으면 ConflictError)
def _change_status(case_id: str, before: CaseStatus, after: CaseStatus, changed_by: str) -> None:
    history = _new_history(case_id, "STATUS_CHANGED", before, after, changed_by)
    reviews.change_status_with_history(history)


# 이력을 저장한다. 같은 history_id가 이미 있으면 앞선 시도가 저장된 것이므로 성공으로 본다
def _save_history(history: CaseHistory, attempts: int) -> bool:
    for attempt in range(1, attempts + 1):
        try:
            reviews.save_case_history(history)
            return True
        except ConflictError:
            return True
        except StorageError:
            if attempt < attempts:
                time.sleep(HISTORY_RETRY_SECONDS * attempt)
    return False


# ── 담당자 배정 ──────────────────────────────────────────────────────────────

def can_assign(uid: str) -> bool:
    """검토 담당자를 배정할 권한(업무 담당자)이 있으면 True.

    사용처: ui/components/layout.py(검토 배정 메뉴 표시), ui/review_assign.py(화면 입구)
    """
    try:
        access_policy.require_case_assignment(uid)
    except (PermissionError, PermissionDeniedError):  # 권한 함수는 둘 중 하나로 거절한다
        return False
    return True

def list_assignable_reviewers(uid: str) -> list[User]:
    """배정 창에서 고를 수 있는 검토 담당자 목록 (uid·name 포함). 배정 권한(관리자)이 있어야 한다.

    사용처: ui/review_assign.py load_reviewers (배정 창 검토자 선택, 업무 현황)
    """
    _require_assigner(uid)
    return list_reviewers()

def get_assignees(uid: str, case_ids: Iterable[str]) -> dict[str, str | None]:
    """케이스별 현재 담당자 UID {case_id: uid, 미배정이면 None}. 빈 ID는 건너뛴다.

    사용처: ui/components/exam_list.py 목록 불러오기 (검사 목록의 내 담당 탭, 검토 배정 화면의 업무 현황·기존 담당자)
    """
    try:
        access_policy.require_case_read(uid)
    except PermissionError as error:
        raise PermissionDeniedError(str(error)) from error
    assignees: dict[str, str | None] = {}
    for raw in case_ids:
        case_id = raw.strip() if isinstance(raw, str) else ""
        if case_id and case_id not in assignees:
            assignees[case_id] = _assignee_uid(reviews.get_case_assignment(case_id))
    return assignees


def assign_reviewer(
    uid: str, case_id: str, reviewer_uid: str, previous_uid: str | None = None,
) -> CaseAssignment:
    """검토 담당자를 배정하거나 바꾼다.

    - 첫 배정: 미배정 → 배정 완료 (상태 이력 + 배정 이력)
    - 재배정: 배정 완료 상태에서만 가능 (배정 이력)
    previous_uid는 화면에서 본 기존 담당자(미배정이면 None). 실제 담당자와 다르면 ConflictError.
    담당자 저장 뒤 배정 이력만 끝내 저장하지 못하면 HistoryNotSavedError.
    사용처: ui/review_assign.py 배정 창의 배정하기 버튼
    """
    case_id = _clean_id(case_id, "검사")
    reviewer_uid = _clean_id(reviewer_uid, "검토 담당자")
    previous_uid = _optional_id(previous_uid)
    actor = _require_assigner(uid)

    status = _get_case(case_id).get("status")
    if status not in (_UNASSIGNED, _ASSIGNED):
        raise ConflictError("검토가 시작되었거나 완료된 검사는 담당자를 바꿀 수 없습니다.")

    reviewer = get_user(reviewer_uid)
    if reviewer is None or reviewer.get("role") != _ROLE_REVIEWER:
        raise ValidationError("검토 담당자로 등록된 사용자에게만 배정할 수 있습니다.")

    current_uid = _assignee_uid(reviews.get_case_assignment(case_id))
    if current_uid != previous_uid:
        raise ConflictError("그사이 담당자가 바뀌었습니다. 화면을 새로고침한 뒤 다시 배정해 주세요.")
    if current_uid == reviewer_uid:
        raise ConflictError("이미 이 검토 담당자에게 배정된 검사입니다.")

    # 상태를 먼저 바꾼다: 동시에 첫 배정을 하면 늦은 쪽은 여기서 ConflictError가 나고 아무것도 저장되지 않는다
    if status == _UNASSIGNED:
        _change_status(case_id, _UNASSIGNED, _ASSIGNED, actor)

    # 배정 시각(assigned_at)은 저장할 때 서버 시각으로 들어간다
    assignment = cast(CaseAssignment, {"case_id": case_id, "user_id": reviewer_uid, "assigned_by": actor})
    reviews.save_case_assignment(assignment)

    history = _new_history(case_id, "ASSIGNMENT_CHANGED", current_uid, reviewer_uid, actor)
    if not _save_history(history, HISTORY_SAVE_ATTEMPTS):
        raise HistoryNotSavedError(history)
    return assignment


def save_pending_history(uid: str, history: CaseHistory) -> None:
    """assign_reviewer가 저장하지 못한 배정 이력을 다시 저장한다. 이미 저장돼 있으면 성공으로 본다.

    그래도 저장하지 못하면 HistoryNotSavedError (history를 계속 보관했다가 다음에 다시 시도).
    사용처: ui/review_assign.py retry_pending_history (다음 배정을 하기 전)
    """
    _require_assigner(uid)
    if not isinstance(history, dict) or history.get("kind") != "ASSIGNMENT_CHANGED":
        raise ValidationError("다시 저장할 배정 이력이 올바르지 않습니다.")
    if not _save_history(history, 1):
        raise HistoryNotSavedError(history)


# ── 검토 시작·완료 ───────────────────────────────────────────────────────────

def start_review(uid: str, case_id: str) -> None:
    """배정된 검토 담당자가 검토를 시작한다. 배정 완료 → 검토 중

    사용처: ui/case_detail.py 뷰어의 검토 시작 버튼(start_review 콜백)
    """
    case_id = _clean_id(case_id, "검사")
    _reviewable_case(uid, case_id, _ASSIGNED, "배정 완료된 검사만 검토를 시작할 수 있습니다.")
    _change_status(case_id, _ASSIGNED, _REVIEWING, uid.strip())


def _completion_block_reason(case_id: str) -> str | None:
    if REQUIRE_REPORT_TO_COMPLETE:
        has_report = any(record.get("kind") == "REPORT" for record in reviews.list_review_records(case_id))
        if not has_report:
            return MSG_REPORT_REQUIRED
    return None


def get_completion_block_reason(uid: str, case_id: str) -> str | None:
    """검토를 완료할 수 없는 이유를 반환한다. 완료할 수 있으면 None.

    사용처: ui/case_detail.py 뷰어의 completion_block_reason (완료 버튼 비활성 안내)
    """
    case_id = _clean_id(case_id, "검사")
    _readable_case(uid, case_id)
    return _completion_block_reason(case_id)


def complete_review(uid: str, case_id: str) -> None:
    """배정된 검토 담당자가 검토를 완료한다. 검토 중 → 검토 완료 (리포트 필요)

    사용처: ui/case_detail.py 뷰어의 검토 완료 버튼(complete_review 콜백)
    """
    case_id = _clean_id(case_id, "검사")
    _reviewable_case(uid, case_id, _REVIEWING, "검토 중인 검사만 검토를 완료할 수 있습니다.")
    reason = _completion_block_reason(case_id)
    if reason:
        raise ConflictError(reason)
    _change_status(case_id, _REVIEWING, _DONE, uid.strip())


# ── 메모·리포트 ──────────────────────────────────────────────────────────────

_MSG_NOT_WRITABLE = "검토 중인 검사에서만 메모와 리포트를 저장할 수 있습니다."


# 수정도 덮어쓰지 않고 새 기록으로 추가한다(이전 기록 보존). 시각은 저장할 때 서버 시각으로 들어간다
def _new_record(
    uid: str, case_id: str, kind: ReviewKind, content: str,
    file_id: str | None, processing_result_id: str | None,
) -> ReviewRecord:
    record = cast(ReviewRecord, {
        "review_id": uuid4().hex,
        "case_id": case_id,
        "kind": kind,
        "content": content,
        "author_id": uid.strip(),
        "file_id": file_id,
        "processing_result_id": processing_result_id,
    })
    reviews.save_review_record(record)
    return record


def save_memo(
    uid: str, case_id: str, file_id: str, processing_result_id: str | None, content: str,
) -> ReviewRecord:
    """원본 영상 또는 그 영상의 처리 결과에 메모를 저장한다.

    처리 결과에 남기는 메모도 file_id는 원본 영상 ID를 넘긴다.
    사용처: ui/case_detail.py 뷰어의 save_memo(file_id, result_id, content) 콜백
    """
    case_id = _clean_id(case_id, "검사")
    file_id = _clean_id(file_id, "영상")
    content = _clean_content(content, "메모")
    _reviewable_case(uid, case_id, _REVIEWING, _MSG_NOT_WRITABLE)

    original = images.get_file_info(file_id)
    if original is None or original["case_id"] != case_id or original["kind"] != "ORIGINAL":
        raise ValidationError("이 검사의 원본 영상에만 메모를 남길 수 있습니다.")

    if processing_result_id is not None:
        processing_result_id = _clean_id(processing_result_id, "처리 결과")
        result = processing_records.get_processing_result(case_id, processing_result_id)
        if result is None or result["input_file_id"] != file_id or result["status"] != "COMPLETED":
            raise ValidationError("선택한 영상의 저장된 처리 결과에만 메모를 남길 수 있습니다.")

    return _new_record(uid, case_id, "MEMO", content, file_id, processing_result_id)


def save_report(uid: str, case_id: str, content: str) -> ReviewRecord:
    """케이스 전체에 대한 요약 리포트를 저장한다.

    사용처: ui/case_detail.py 뷰어의 save_report(content) 콜백
    """
    case_id = _clean_id(case_id, "검사")
    content = _clean_content(content, "리포트")
    _reviewable_case(uid, case_id, _REVIEWING, _MSG_NOT_WRITABLE)
    return _new_record(uid, case_id, "REPORT", content, None, None)


# ── 조회 ─────────────────────────────────────────────────────────────────────

def list_review_records(uid: str, case_id: str) -> list[ReviewRecord]:
    """케이스의 메모와 리포트를 작성 시간 오름차순으로 반환한다.

    사용처: ui/case_detail.py 뷰어의 review_records 인자(최신·이전 메모와 리포트 표시)
    """
    case_id = _clean_id(case_id, "검사")
    _readable_case(uid, case_id)
    return reviews.list_review_records(case_id)


def list_case_history(uid: str, case_id: str) -> list[CaseHistory]:
    """케이스의 담당자·상태 변경 이력을 시간 오름차순으로 반환한다.

    사용처: 지금은 화면에서 쓰지 않음 (배정 이력 창은 삭제함. 이력 조회가 다시 필요할 때 쓴다)
    """
    case_id = _clean_id(case_id, "검사")
    _readable_case(uid, case_id)
    return reviews.list_case_history(case_id)


# ── 서버 시각 ────────────────────────────────────────────────────────────────

def get_server_time() -> datetime:
    """Firebase 서버의 현재 시각(UTC). 로그인한 화면이면 누구나 쓰므로 권한 검사는 없다. 실패: StorageError.

    사용처: ui/components/widgets.now (상단 시계, 오늘 날짜)
    """
    return reviews.get_server_time()
