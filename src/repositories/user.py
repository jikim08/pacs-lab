'''사용자 정보와 역할 조회'''

from src.firebase_client import get_db
from src.models import User

from typing import cast

from google.api_core.exceptions import GoogleAPICallError, RetryError
from google.cloud.firestore_v1 import FieldFilter

from src.exception import StorageError

def get_user(user_id: str) -> dict | None:
    db = get_db()

    document = db.collection("users").document(user_id).get()

    if not document.exists:
        return None
    
    return document.to_dict()

def list_reviewers(
    department_id: str | None = None,
) -> list[User]:
    """검토 담당자를 조회한다. 진료과가 지정되면 해당 과로 제한한다."""
    try:
        query = get_db().collection("users").where(
            filter=FieldFilter("role", "==", "REVIEWER")
        )

        department_id = department_id.strip() if department_id else None

        if department_id:
            query = query.where(
                filter=FieldFilter("department_id", "==", department_id)
            )

        return [
            cast(User, {
                **(document.to_dict() or {}),
                "uid": document.id,
            })
            for document in query.stream()
        ]

    except (GoogleAPICallError, RetryError) as error:
        raise StorageError(
            "검토 담당자 목록을 불러오지 못했습니다."
        ) from error