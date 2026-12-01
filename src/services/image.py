'''원본 영상 업로드·조회·다운로드 흐름 조정.

권한 확인, 파일 크기·확장자 검증, 저장소 저장과 files 문서 저장, 실패 시 정리를 담당한다.
이미지 디코딩·손상 확인·크기 추출은 processing/image_io.py를 호출한다.
'''
import hashlib
import logging
from datetime import datetime, timezone
from pathlib import PurePath
from uuid import uuid4

from src.config import ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE_BYTES
from src.exception import ConflictError, NotFoundError, StorageError, ValidationError
from src.models import Case, FileInfo
from src.processing.image_io import decode_image
from src.repositories import case as cases, file_storage, image as images, review as reviews
from src.repositories import processing as processing_records
from src.services import access_policy
from src.services import case as case_service

_logger = logging.getLogger(__name__)


# 확장자별 MIME 형식 (files.content_type에 저장)
_CONTENT_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "dcm": "application/dicom",
}


def _get_case(case_id: str) -> Case:
    """케이스를 조회한다. 없으면 NotFoundError."""
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValidationError("케이스 ID가 필요합니다.")

    case = cases.get_case(case_id.strip())
    if case is None:
        raise NotFoundError("존재하지 않는 케이스입니다.")
    return case


def _get_extension(original_name: str) -> str:
    """파일 이름에서 점을 뺀 소문자 확장자를 꺼내고 허용 여부를 검사한다."""
    if not isinstance(original_name, str) or not original_name.strip():
        raise ValidationError("파일 이름이 필요합니다.")

    extension = PurePath(original_name.strip()).suffix.lower()[1:]
    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError("DICOM, PNG 또는 JPEG 영상만 업로드할 수 있습니다.")
    return extension


MSG_IMAGE_ALREADY_REGISTERED = "이미 등록된 영상입니다."


def file_sha256(file_bytes: bytes) -> str:
    """파일 내용의 SHA-256 지문 (소문자 16진수 64자리). 이름이 달라도 내용이 같으면 같은 값."""
    return hashlib.sha256(file_bytes).hexdigest()


def is_registered_image(uid: str, sha256: str) -> bool:
    """같은 내용의 원본 영상이 이미 등록되어 있는지 (검사 등록 화면의 미리 확인용).

    권한 없음: PermissionDeniedError, 지문 형식 오류: ValidationError, 조회 실패: StorageError
    사용처: ui/case_register.py DICOM 불러오기
    """
    access_policy.require_case_registration(uid)
    return images.find_original_by_sha256(sha256) is not None


def upload_original_image(
    uid: str,
    case_id: str,
    original_name: str,
    file_bytes: bytes,
) -> FileInfo:
    """원본 영상을 저장소에 저장하고 files 문서를 등록한다.

    권한 없음: PermissionDeniedError (access_policy)
    케이스 없음: NotFoundError
    형식·크기·손상 오류: ValidationError
    이미 등록된 영상(같은 내용): ConflictError — 어떤 검사에도 같은 영상을 두 번 등록하지 않는다
    저장 실패: StorageError (메타데이터 저장 실패 시 저장한 파일을 정리)
    """
    access_policy.require_case_registration(uid)
    case = _get_case(case_id)
    extension = _get_extension(original_name)

    if not isinstance(file_bytes, bytes) or not file_bytes:
        raise ValidationError("업로드할 파일이 비어 있습니다.")
    if len(file_bytes) > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError("영상 파일이 허용 크기를 초과했습니다.")

    # 실제로 열리는 영상인지 확인 (손상·위장 파일 거부)
    decode_image(file_bytes)

    # 같은 영상이 이미 등록되어 있으면 저장하지 않는다 (파일 내용의 SHA-256으로 비교)
    sha256 = file_sha256(file_bytes)
    if images.find_original_by_sha256(sha256) is not None:
        raise ConflictError(MSG_IMAGE_ALREADY_REGISTERED)

    file_id = uuid4().hex
    storage_path = file_storage.save_file(case["case_id"], file_id, file_bytes, extension)

    file_info: FileInfo = {
        "file_id": file_id,
        "case_id": case["case_id"],
        "processing_result_id": None,
        "kind": "ORIGINAL",
        "original_name": original_name.strip(),
        "storage_path": storage_path,
        "content_type": _CONTENT_TYPES[extension],
        "size_bytes": len(file_bytes),
        "sha256": sha256,
        "uploaded_by": uid,
        "created_at": datetime.now(timezone.utc),
    }

    try:
        images.save_file_info(file_info)
    except Exception:
        # 메타데이터 저장 실패 → 디스크에 남은 파일 정리 후 원래 오류 전달
        try:
            file_storage.delete_file(storage_path)
        except StorageError:
            pass
        raise

    return file_info

# ── 검사 수정: 원본 영상 추가·빼기 (본인이 등록한 미배정 검사만) ─────────────────

MSG_NOT_CASE_ORIGINAL = "이 검사의 원본 영상이 아닙니다."
MSG_HAS_PROCESSING_RESULT = "처리 결과가 있는 영상은 뺄 수 없습니다."
MSG_LAST_IMAGE = "검사에는 영상이 최소 1개는 있어야 합니다."


def add_original_image(uid: str, case_id: str, original_name: str, file_bytes: bytes) -> FileInfo:
    """검사 수정에서 원본 영상을 추가한다. 수정할 수 있는 검사인지 먼저 확인한 뒤 upload_original_image와 같다.

    수정 불가: PermissionDeniedError(본인 검사 아님) / ConflictError(미배정 아님)
    이미 등록된 영상: ConflictError, 그 밖의 오류는 upload_original_image와 같다.
    사용처: ui/case_register.py 검사 수정 저장
    """
    case_service.require_case_editable(uid, case_id)
    return upload_original_image(uid, case_id, original_name, file_bytes)


def remove_original_image(uid: str, case_id: str, file_id: str) -> None:
    """검사 수정에서 원본 영상을 뺀다 (files 문서를 지운 뒤 저장소 파일을 지운다).

    수정 불가: PermissionDeniedError / ConflictError (require_case_editable)
    없는 영상: NotFoundError, 이 검사의 원본이 아님: ValidationError
    처리 결과가 있는 영상, 마지막 남은 영상: ConflictError
    문서를 먼저 지우므로 저장소 파일 삭제가 실패해도 화면에는 남지 않는다(파일만 남고 로그를 남김).
    사용처: ui/case_register.py 검사 수정 저장 (영상 추가를 마친 뒤 부른다)
    """
    case = case_service.require_case_editable(uid, case_id)
    file_info = images.get_file_info(file_id)
    if file_info is None:
        raise NotFoundError("존재하지 않는 영상입니다.")
    if file_info.get("case_id") != case["case_id"] or file_info.get("kind") != "ORIGINAL":
        raise ValidationError(MSG_NOT_CASE_ORIGINAL)

    if processing_records.list_processing_results(case["case_id"], input_file_id=file_info["file_id"]):
        raise ConflictError(MSG_HAS_PROCESSING_RESULT)
    if len(images.list_case_files(case["case_id"], "ORIGINAL")) <= 1:
        raise ConflictError(MSG_LAST_IMAGE)

    images.delete_file_info(file_info["file_id"])
    try:
        file_storage.delete_file(file_info["storage_path"])
    except StorageError:
        _logger.warning("영상 파일을 지우지 못했습니다 (문서는 삭제됨): %s", file_info["storage_path"], exc_info=True)


def _require_case_read(uid: str, case_id: str) -> Case:
    """사용자의 케이스 조회 권한을 검사하고 케이스를 반환한다.

    로그인 확인 → 케이스 조회(없으면 NotFoundError) → 케이스별 권한(require_case_access).
    """
    access_policy.require_case_read(uid)
    case = _get_case(case_id)
    access_policy.require_case_access(uid, case, reviews.get_case_assignment(case["case_id"]))
    return case


def list_images(
    uid: str,
    case_id: str,
    kind: str | None = None,
) -> list[FileInfo]:
    """케이스의 영상 목록을 조회한다.

    kind: None(전체), ORIGINAL(원본), RESULT(처리 결과)
    권한 없음: PermissionDeniedError (access_policy)
    케이스 없음: NotFoundError
    """
    case = _require_case_read(uid, case_id)
    return images.list_case_files(case["case_id"], kind)


def get_image(uid: str, file_id: str) -> FileInfo:
    """영상 1건의 정보를 조회한다.

    영상이 속한 케이스의 접근 권한을 검사한다.
    영상 없음: NotFoundError
    권한 없음: PermissionDeniedError (access_policy)
    """
    file_info = images.get_file_info(file_id)
    if file_info is None:
        raise NotFoundError("존재하지 않는 영상입니다.")

    _require_case_read(uid, file_info["case_id"])
    return file_info


# image 다운로드. FileInfo와 byte를 반환. 권한 검사는 get_image에서 한다.
def download_image(uid: str, file_id: str) -> tuple[FileInfo, bytes]:
    """영상 파일의 정보와 바이트를 함께 반환한다.

    영상이 속한 케이스의 접근 권한을 검사한 뒤에만 저장소를 읽는다.
    영상 없음 / 저장소에 파일 없음: NotFoundError
    권한 없음: PermissionDeniedError (access_policy)
    읽기 실패: StorageError
    """
    file_info = get_image(uid, file_id)
    file_bytes = file_storage.read_file(file_info["storage_path"])
    return file_info, file_bytes