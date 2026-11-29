from src.repositories.user import get_user
from src.auth.firebase_auth import verify_token

from src.models import Case, CaseAssignment
from src.exception import PermissionDeniedError, ValidationError

# 사용자 권한 확인
def require_case_registration(user_id: str) -> None:
    user = get_user(user_id)

    if user is None:
        raise PermissionError("등록된 사용자 정보가 없습니다.")

    if user.get("role") != "REGISTRAR":
        raise PermissionError("등록 담당자만 케이스를 등록할 수 있습니다.")


# 케이스 조회 권한 검사
# 등록된 사용자는 모든 케이스 조회 가능
# 역할별 조회 허용(D-01)이나 과/담당 범위로 바뀌면 이 함수에서 확장
def require_case_read(uid: str) -> dict:
    if not uid or not uid.strip():
        raise PermissionError("로그인이 필요합니다.")

    user = get_user(uid.strip())

    if user is None:
        raise PermissionError("등록된 사용자 정보가 없습니다.")

    return user

def get_current_user(id_token: str) -> dict:
    # 1. 토큰 검증으로 실제 사용자 UID 확인
    identity = verify_token(id_token)

    # 2. Firestore에서 사용자 프로필 조회
    profile = get_user(identity["uid"])

    if profile is None:
        raise PermissionError("등록된 사용자 정보가 없습니다.")

    # 3. 앱에서 허용하는 역할인지 확인
    if profile.get("role") not in {"REGISTRAR", "REVIEWER", "ADMIN"}:
        raise PermissionError("사용자 역할 설정을 확인하세요.")

    return {
        "uid": identity["uid"],
        "email": identity["email"],
        "name": profile.get("name", ""),
        "role": profile["role"],
    }

def _require_valid_user(uid: str) -> dict:
    """등록된 사용자이며 앱에서 허용하는 역할인지 검사한다."""
    try:
        user = require_case_read(uid)
    except PermissionError as error:
        raise PermissionDeniedError(str(error)) from error

    if user.get("role") not in {"REGISTRAR", "REVIEWER", "ADMIN"}:
        raise PermissionDeniedError("사용자 역할 설정을 확인하세요.")

    return user


def _require_assigned_reviewer(
    uid: str,
    user: dict,
    case: Case,
    assignment: CaseAssignment | None,
) -> None:
    """해당 케이스에 배정된 검토 담당자인지 검사한다."""
    if user["role"] != "REVIEWER":
        raise PermissionDeniedError("검토 담당자만 수행할 수 있습니다.")

    case_id = case.get("case_id")
    if not case_id:
        raise ValidationError("케이스 ID가 필요합니다.")

    if assignment is None:
        raise PermissionDeniedError("검토 담당자가 배정되지 않았습니다.")

    if assignment.get("case_id") != case_id:
        raise PermissionDeniedError("케이스와 담당자 배정 정보가 일치하지 않습니다.")

    if assignment.get("user_id") != uid.strip():
        raise PermissionDeniedError("본인에게 배정된 케이스만 작업할 수 있습니다.")
    
def require_case_access(
    uid: str,
    case: Case,
    assignment: CaseAssignment | None,
) -> None:
    """사용자 역할과 배정에 따라 케이스 조회 권한을 검사한다."""
    user = _require_valid_user(uid)

    if not case.get("case_id"):
        raise ValidationError("케이스 ID가 필요합니다.")

    if user["role"] in {"ADMIN", "REGISTRAR"}:
        return

    _require_assigned_reviewer(uid, user, case, assignment)


def require_case_processing(
    uid: str,
    case: Case,
    assignment: CaseAssignment | None,
) -> None:
    """배정된 검토 담당자에게 검토 중인 케이스의 영상처리를 허용한다."""
    user = _require_valid_user(uid)
    _require_assigned_reviewer(uid, user, case, assignment)

    if case.get("status") != "검토 중":
        raise ValidationError("검토 중인 케이스만 영상처리할 수 있습니다.")


def require_case_review(
    uid: str,
    case: Case,
    assignment: CaseAssignment | None,
) -> None:
    """해당 케이스에 배정된 검토 담당자인지 검사한다."""
    user = _require_valid_user(uid)
    _require_assigned_reviewer(uid, user, case, assignment)


def require_case_assignment(uid: str) -> None:
    """관리자에게 담당자 배정과 변경을 허용한다."""
    user = _require_valid_user(uid)

    if user["role"] != "ADMIN":
        raise PermissionDeniedError("관리자만 검토 담당자를 배정할 수 있습니다.")