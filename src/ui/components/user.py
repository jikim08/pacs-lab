"""로그인 사용자 정보와 역할 (모든 화면과 공통 레이아웃이 함께 쓴다).

app.py는 current_user_from_profile(session.get_current_user())로 CurrentUser를 만들어 화면에 넘긴다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# 역할 (Firestore users 문서의 role 값, models.py의 UserRole과 같은 글자)
ROLE_REGISTRAR = "REGISTRAR"  # 등록 담당자
ROLE_REVIEWER = "REVIEWER"  # 검토 담당자
ROLE_ADMIN = "ADMIN"  # 업무 담당자
ROLE_LABELS = {ROLE_REGISTRAR: "등록 담당자", ROLE_REVIEWER: "검토 담당자", ROLE_ADMIN: "업무 담당자"}

USER_NAME_FALLBACK = "사용자"  # 이름이 없을 때 표시


@dataclass(frozen=True)
class CurrentUser:
    """화면에 필요한 로그인 사용자 정보."""

    uid: str
    role: str  # ROLE_* (대문자)
    name: str  # 비어 있으면 상단 바가 USER_NAME_FALLBACK을 표시
    department_id: str = ""  # 소속 진료과 ID (검사 등록 저장에 씀)


def _clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def current_user_from_profile(profile: Mapping[str, object]) -> CurrentUser:
    """session.get_current_user()가 돌려준 사용자 정보(dict)를 CurrentUser로 바꾼다.

    uid·role이 비어 있으면 ValueError (app.py는 로그인 화면으로 보내면 된다). role은 대문자로 맞춘다.
    """
    uid = _clean(profile.get("uid"))
    role = _clean(profile.get("role")).upper()
    if not uid or not role:
        raise ValueError("로그인 사용자 정보에 uid와 role이 모두 있어야 합니다.")
    return CurrentUser(
        uid=uid,
        role=role,
        name=_clean(profile.get("name")),
        department_id=_clean(profile.get("department_id")),
    )


def role_label(user: CurrentUser) -> str:
    """역할 표시 이름 (예: 등록 담당자)."""
    return ROLE_LABELS.get(user.role, user.role)
