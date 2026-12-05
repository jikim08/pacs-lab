"""Firestore 영상 파일 메타데이터 관리."""
import re
from typing import cast, get_args

# firestroe가 던지는 Google 쪽 예외들 처리
from google.api_core.exceptions import Conflict, GoogleAPICallError, RetryError
from google.cloud import firestore
from google.cloud.firestore_v1 import DocumentSnapshot, FieldFilter


from src.exception import ConflictError, StorageError, ValidationError
from src.firebase_client import get_db
from src.models import FileInfo, FileKind

# 컬렉션 이름을 한 곳에 둠.
_FILES_COLLECTION = "files"

# file_storage.py와 같은 ID 규칙 (file_id가 저장 경로에도 쓰이므로)
_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")

# SHA-256 지문: 소문자 16진수 64자리
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


def _validate_id(value: str, name: str) -> None:
    """ID가 허용된 문자로만 구성되었는지 확인한다."""
    if not isinstance(value, str) or _ID_PATTERN.fullmatch(value) is None:
        raise ValidationError(f"{name} 형식이 올바르지 않습니다.")

# Firesstore 문서를 FileInfo로 바꿔야. 실제로 file을 가져와서 다룰 수 있기 때문이다.
def _to_file_info(document: DocumentSnapshot) -> FileInfo:
    """Firestore 문서를 FileInfo로 바꾼다. 문서 ID를 file_id로 넣는다."""
    return cast(FileInfo, {**document.to_dict(), "file_id": document.id})

def get_file_info(file_id: str) -> FileInfo | None:
    """파일 정보를 조회한다.

    문서 ID를 file_id 필드에 포함한다.
    없으면 None을 반환한다.
    """
    _validate_id(file_id, "file_id")

    try:
        document = get_db().collection(_FILES_COLLECTION).document(file_id).get()
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("파일 정보를 조회하지 못했습니다.") from error

    if not document.exists:
        return None

    return _to_file_info(document)


def list_case_files(
    case_id: str,
    kind: str | None = None,
) -> list[FileInfo]:
    """케이스에 연결된 파일 정보를 조회한다.

    kind는 None, ORIGINAL, RESULT 중 하나이다.
    None이면 원본과 결과를 모두 조회한다.
    결과가 없으면 빈 리스트를 반환한다.
    등록 시각(created_at) 오래된 순으로 정렬한다.
    """
    _validate_id(case_id, "case_id")

    # kind 검증. 파일의 종류가 옳게 들어갔는지 확인.
    if kind is not None and kind not in get_args(FileKind):
        raise ValidationError("파일 종류는 ORIGINAL 또는 RESULT여야 합니다.")

    # Firestore 실제 검색. filter를 통해서 필터값에 해당하는 목록만 가져옴.
    try:
        query = get_db().collection(_FILES_COLLECTION).where(
            filter=FieldFilter("case_id", "==", case_id)
        )
        if kind is not None:
            query = query.where(filter=FieldFilter("kind", "==", kind))

        # 실제 DB에 요청.
        files = [_to_file_info(document) for document in query.stream()]
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("파일 목록을 조회하지 못했습니다.") from error

    return sorted(files, key=lambda file: (file["created_at"], file["file_id"]))

def find_original_by_sha256(sha256: str) -> FileInfo | None:
    """같은 내용(SHA-256)으로 이미 등록된 원본 영상을 찾는다. 없으면 None.

    원본(ORIGINAL)만 sha256을 저장하므로 결과 파일은 나오지 않는다.
    사용처: services/image.py 원본 업로드 전 중복 확인
    """
    if not isinstance(sha256, str) or _SHA256_PATTERN.fullmatch(sha256) is None:
        raise ValidationError("파일 지문(SHA-256) 형식이 올바르지 않습니다.")

    try:
        query = get_db().collection(_FILES_COLLECTION).where(
            filter=FieldFilter("sha256", "==", sha256)
        ).limit(1)
        documents = list(query.stream())
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("등록된 영상을 확인하지 못했습니다.") from error

    return _to_file_info(documents[0]) if documents else None


def delete_file_info(file_id: str) -> None:
    """파일 정보 문서를 지운다 (없으면 아무것도 하지 않음). 저장소의 실제 파일은 따로 지운다(file_storage.delete_file).

    사용처: services/image.py remove_original_image (검사 수정에서 영상 빼기)
    """
    _validate_id(file_id, "file_id")

    try:
        get_db().collection(_FILES_COLLECTION).document(file_id).delete()
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("파일 정보를 삭제하지 못했습니다.") from error


def save_file_info(file_info: FileInfo) -> None:
    """지정된 file_id로 파일 정보를 신규 저장한다.

    같은 ID가 이미 존재하면 ConflictError를 발생시킨다.
    created_at은 전달값과 관계없이 Firestore 서버 시각으로 저장한다.
    """
    # 딕셔너리 복사한 값을 이용. 그렇지 않으면 원본을 수정하게 됨.
    data = dict(file_info)
    file_id = data.pop("file_id", None)
    _validate_id(file_id, "file_id")

    data["created_at"] = firestore.SERVER_TIMESTAMP

    try:
        get_db().collection(_FILES_COLLECTION).document(file_id).create(data)
    except Conflict as error:
        raise ConflictError("같은 ID의 파일 정보가 이미 존재합니다.") from error
    except (GoogleAPICallError, RetryError) as error:
        raise StorageError("파일 정보를 저장하지 못했습니다.") from error