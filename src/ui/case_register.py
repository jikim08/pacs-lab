"""PACS 검사 등록 화면 (Figma 1440×960, key가 붙은 st.container + CSS 좌표).

흐름: 환자번호 입력 → 조회(Firestore patients의 이름·성별·나이를 채움) → 검사명 입력·검사 장비 선택
      → DICOM 불러오기(영상이 열리는지만 확인) → 검사 등록
DICOM은 영상만 쓴다. 파일 안의 환자·검사 정보(메타데이터)는 읽지 않는다.
저장: services.case.create_case(검사) + services.image.upload_original_image(영상)
      검사일은 저장하지 않고, 등록일은 등록한 시각(created_at, 서버 시각)이 된다.
      성공하면 화면을 비우고 검사 목록으로 이동(EVENT_NAVIGATE)하고, 결과는 검사 목록에서 알림으로 띄운다.
수정 모드: start_edit(edit_target_from_case(case, files)) 후 "수정 저장"을 누르면 이 화면이 바로 저장한다.
          본인이 등록한 미배정 검사만, 환자와 검사 장비는 그대로 두고 검사명과 원본 영상(최소 1개)만 고친다.
          저장 순서: services.case.update_case(검사명) → services.image.add_original_image(추가)
                    → services.image.remove_original_image(빼기). 성공하면 등록과 같이 검사 목록으로 이동한다.
권한: 등록 담당자만 연다 (사이드바 메뉴 + 화면 입구에서 layout.can_open 확인).

app.py는 render(current_user)를 호출하고, 돌려받은 RegisterEvent로 화면을 옮긴다.
- reset_state(): 다른 화면으로 갈 때 호출 (안 지우면 입력칸만 지워지고 불러온 파일이 남는다)
- 수정 중이면 layout.render(..., page="검사 수정")으로 상단 바 이름을 바꾼다 (is_editing()).
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime

import streamlit as st

from src.config import MAX_IMAGE_SIZE_MB
from src.exception import AppError
from src.ui.components import exam_list, layout
from src.ui.components.exam_list import MODALITY_OPTIONS
from src.ui.components.layout import SCREEN_CASE_LIST
from src.ui.components.user import CurrentUser
from src.ui.components.widgets import KST, STROKE
from src.ui.components.widgets import clean as _clean
from src.ui.components.widgets import css_icon as _css_icon
from src.ui.components.widgets import md as _md
from src.ui.components.widgets import svg as _svg
from src.ui.components.widgets import text as _text
from src.ui.components.widgets import today as _today

_logger = logging.getLogger(__name__)

# ── 업무 규칙 ────────────────────────────────────────────────────────────────

DICOM_EXTENSIONS = ("dcm",)  # 불러올 수 있는 파일 확장자
# 파일 하나의 최대 크기 (팀 공통 설정 config.MAX_IMAGE_SIZE_MB)
MAX_DICOM_FILE_MB = MAX_IMAGE_SIZE_MB
MAX_EXAM_NAME_CHARS = 100
MAX_PATIENT_ID_CHARS = 64

# 파일 상태 (저장 대상은 FILE_OK와 수정 화면의 FILE_SAVED)
FILE_OK = "확인 완료"
FILE_FAILED = "읽기 실패"  # DICOM 파일이 아니거나 손상됨
FILE_TOO_LARGE = "크기 초과"
FILE_UNSUPPORTED = "형식 미지원"  # 저장할 수 없는 영상 (여러 장·컬러·압축 등)
FILE_REGISTERED = "이미 등록됨"  # 같은 내용(SHA-256)의 영상이 이미 다른 검사에 등록됨
FILE_CHECK_FAILED = "확인 실패"  # 중복 확인 중 오류 (다시 불러오면 재확인)
FILE_SAVED = "등록됨"  # 수정 화면의 기존 영상

# 상태 배지
BADGE_NEW = "새 검사 · 등록 전"  # 아무것도 입력하지 않음
BADGE_DRAFT = "새 검사 · 작성 중"  # 입력이 남음
BADGE_CHECK = "영상 확인 필요"  # 문제 있는 영상이 있음
BADGE_READY = "등록 준비 완료"
BADGE_EDIT = "기존 검사 · 수정 중"
BADGE_EDIT_READY = "수정 준비 완료"

# ── 화면 이동 이벤트 (RegisterEvent.kind) ─────────────────────────────────────
EVENT_NAVIGATE = "navigate"  # 취소·등록 완료·수정 완료: target 화면으로 이동
TARGET_CASE_LIST = SCREEN_CASE_LIST  # 검사 목록

# ── 안내 문구 ────────────────────────────────────────────────────────────────

MSG_NEED_REGISTRAR = "등록 담당자만 검사 등록 화면을 이용할 수 있습니다."
MSG_NEED_PATIENT_ID = "환자번호를 입력하세요."
MSG_NEED_PATIENT = "환자번호를 입력하고 조회하세요."
MSG_PATIENT_FAILED = "환자 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."
MSG_NEED_EXAM_NAME = "검사명을 입력하세요."
MSG_NEED_MODALITY = "검사 장비를 선택하세요."
MSG_NEED_FILES = "DICOM 영상을 불러오세요."
MSG_NEED_ONE_FILE = "검사에는 영상이 최소 1개는 있어야 합니다."  # 수정 화면에서 영상을 모두 뺐을 때
MSG_UPDATED = "검사를 수정했습니다."
MSG_UPDATE_PARTIAL = "검사는 수정했지만 영상 {count}개를 처리하지 못했습니다: {names}"
MSG_UPDATE_FAILED = "검사를 수정하지 못했습니다."
MSG_FILES_TO_CHECK = "확인되지 않은 영상을 목록에서 빼 주세요."
MSG_DUPLICATE_FILE = "이미 추가한 파일은 제외했습니다: {names}"
MSG_ALREADY_REGISTERED = "이미 등록된 영상입니다. 목록에서 빼 주세요: {names}"
MSG_CHECK_FAILED = "등록된 영상인지 확인하지 못했습니다. 빼고 다시 불러와 주세요: {names}"
MSG_REGISTERED = "검사를 등록했습니다."
MSG_UPLOAD_PARTIAL = "검사는 등록했지만 영상 {count}개를 저장하지 못했습니다: {names}"
MSG_REGISTER_FAILED = "검사를 등록하지 못했습니다."
MSG_NO_CHANGES = "바뀐 내용이 없습니다. 검사명이나 영상을 수정해 주세요."

# ── 세션 상태 키 (_STATE_PREFIX로 시작하는 키는 reset_state가 지움) ──────────────

_STATE_PREFIX = "_pacs_reg_"
_FILES_KEY = "_pacs_reg_files"  # 불러온 파일 (DicomFile 튜플)
_PATIENT_KEY = "_pacs_reg_patient"  # 조회한 환자 (PatientInfo)
_FORM_VERSION_KEY = "_pacs_reg_form_version"  # 입력칸 초기화용 번호
_UPLOAD_VERSION_KEY = "_pacs_reg_upload_version"  # 파일 선택칸 초기화용 번호
_NEXT_FILE_ID_KEY = "_pacs_reg_next_file_id"  # 파일마다 붙이는 번호
_SUBMIT_USER_KEY = "_pacs_reg_submit_user"  # 화면을 그린 사용자
_EVENT_KEY = "_pacs_reg_event"
_NOTICE_KEY = "_pacs_reg_notice"
_EDIT_KEY = "_pacs_reg_edit"  # 수정할 검사 (EditTarget)


# ── 데이터 형식 ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PatientInfo:
    """환자번호로 조회한 환자 (Firestore patients)."""

    patient_id: str
    name: str
    sex: str  # "남" / "여" / ""
    age: int | None  # 생년월일로 계산한 만 나이


@dataclass(frozen=True)
class DicomFile:
    """불러온 DICOM 파일 하나 (영상이 열리는지만 확인, 파일 안의 정보는 쓰지 않음)."""

    file_id: int
    file_name: str
    data: bytes
    status: str  # FILE_* 중 하나
    width: int | None = None  # 영상 가로 픽셀
    height: int | None = None  # 영상 세로 픽셀
    size_bytes: int = 0  # 파일 크기
    sha256: str = ""  # 파일 내용 지문 (같은 영상 중복 확인용, 수정 화면의 기존 영상은 "")
    saved_file_id: str = ""  # 수정 화면의 기존 영상 files 문서 ID


@dataclass(frozen=True)
class EditTarget:
    """수정할 기존 검사 (start_edit에 넘김)."""

    case_id: str
    patient: PatientInfo
    exam_name: str
    modality: str
    department_id: str
    files: tuple[DicomFile, ...]  # 기존 영상 (FILE_SAVED)


@dataclass(frozen=True)
class CaseDraft:
    """검사 등록·수정 저장 버튼을 눌렀을 때 저장할 내용(수정이면 case_id가 들어 있음).

    services.case.create_case 인자는 case_create_args()로 만듭니다.
    """

    patient: PatientInfo  # 조회한 환자 (Firestore patients에 있는 환자)
    exam_name: str  # create_case의 exam_info
    modality: str  # create_case의 exam_type (MODALITY_OPTIONS 중 하나)
    files: tuple[DicomFile, ...]
    department_id: str = ""  # 등록 담당자의 소속 진료과
    created_by: str = ""  # 등록(수정)한 사용자 UID
    case_id: str = ""  # 수정할 검사 ID (새 등록이면 "")
    removed_file_ids: tuple[str, ...] = ()  # 수정 화면에서 뺀 기존 영상

    @property
    def patient_id(self) -> str:
        return self.patient.patient_id

    @property
    def new_files(self) -> tuple[DicomFile, ...]:
        """새로 저장할 영상 (FILE_OK)."""
        return tuple(item for item in self.files if item.status == FILE_OK)

    def case_create_args(self) -> dict[str, object]:
        """services.case.create_case(**args) 인자 (영상 저장은 따로, 검사일은 넘기지 않음)."""
        return {
            "patient_id": self.patient.patient_id,
            "department_id": self.department_id,
            "exam_type": self.modality,
            "exam_info": self.exam_name,
            "created_by": self.created_by,
        }


@dataclass(frozen=True)
class RegisterEvent:
    """render가 돌려주는 화면 이동 요청."""

    kind: str  # EVENT_NAVIGATE (취소 버튼·등록 완료·수정 완료)
    target: str | None = None  # 이동할 화면


@dataclass(frozen=True)
class FormSummary:
    """화면 상태: 버튼 상태, 배지."""

    ok_count: int
    problem_count: int
    can_submit: bool
    block_reason: str | None
    badge: str


# ── 환자 조회 ────────────────────────────────────────────────────────────────

_SEX_FROM_BACKEND = {"M": "남", "MALE": "남", "남": "남", "남성": "남", "F": "여", "FEMALE": "여", "여": "여", "여성": "여"}


def _to_date(value: object) -> date | None:
    """Firestore 시각·날짜(또는 ISO 글자) → 한국 날짜. 알 수 없으면 None."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if isinstance(value, datetime):
        return (value.astimezone(KST) if value.tzinfo else value).date()
    return value if isinstance(value, date) else None


def _age_from_birth(birth_date: object) -> int | None:
    born = _to_date(birth_date)
    if born is None:
        return None
    today = _today()
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return years if years >= 0 else None


def patient_from_record(patient_id: str, record: Mapping[str, object] | None) -> PatientInfo:
    """Firestore 환자 문서(name, sex, birth_date) → PatientInfo. 문서가 없으면 이름 등은 빈 값."""
    record = record or {}
    return PatientInfo(
        patient_id=_clean(record.get("patient_id")) or _clean(patient_id),
        name=_clean(record.get("name")),
        sex=_SEX_FROM_BACKEND.get(_clean(record.get("sex")).upper(), ""),
        age=_age_from_birth(record.get("birth_date")),
    )


def load_patient(user: CurrentUser, patient_id: str) -> PatientInfo:
    """환자번호로 등록된 환자를 조회한다 (services.case.get_patient_info).

    빈 번호 ValidationError, 없는 환자 NotFoundError, 등록 권한 없음 PermissionDeniedError.
    """
    from src.services.case import get_patient_info

    return patient_from_record(patient_id, get_patient_info(user.uid, patient_id))


# ── DICOM 읽기 ───────────────────────────────────────────────────────────────

def read_dicom(file_name: str, data: bytes, file_id: int = 0, sha256: str | None = None) -> DicomFile:
    """DICOM 파일인지, 저장할 수 있는 영상인지 확인하고 영상 크기를 잰다 (decode_image).

    파일 안의 환자·검사 정보(메타데이터)는 쓰지 않는다. 파일 내용 지문(SHA-256)을 함께 계산한다.
    이미 등록된 영상인지는 check_registered로 따로 확인한다.
    """
    import pydicom

    from src.processing.image_io import decode_image
    from src.services.image import file_sha256

    item = DicomFile(file_id, file_name, data, FILE_OK, size_bytes=len(data), sha256=sha256 or file_sha256(data))
    if len(data) > MAX_DICOM_FILE_MB * 1024 * 1024:
        return replace(item, status=FILE_TOO_LARGE)
    try:
        pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True)  # DICOM 파일인지만 확인
    except Exception:
        _logger.info("DICOM 파일을 읽지 못했습니다: %s", file_name, exc_info=True)
        return replace(item, status=FILE_FAILED)
    try:
        pixels = decode_image(data)
    except Exception:
        _logger.info("저장할 수 없는 DICOM 영상입니다: %s", file_name, exc_info=True)
        return replace(item, status=FILE_UNSUPPORTED)
    height, width = pixels.shape[:2]
    return replace(item, width=int(width), height=int(height))


def check_registered(user: CurrentUser | None, item: DicomFile) -> DicomFile:
    """확인된 영상이 이미 다른 검사에 등록되어 있으면 "이미 등록됨"으로 바꾼다 (services.image.is_registered_image).

    확인 중 오류는 "확인 실패"로 표시해 등록을 막는다. 저장할 때 upload_original_image가 한 번 더 확인한다.
    """
    if item.status != FILE_OK or not item.sha256 or user is None:
        return item
    from src.services.image import is_registered_image

    try:
        registered = is_registered_image(user.uid, item.sha256)
    except Exception:
        _logger.warning("등록된 영상인지 확인하지 못했습니다: %s", item.file_name, exc_info=True)
        return replace(item, status=FILE_CHECK_FAILED)
    return replace(item, status=FILE_REGISTERED) if registered else item


def file_size_text(size_bytes: int) -> str:
    """파일 크기 글자 (예: 87.1 KB, 2.4 MB). 모르면 "-"."""
    if size_bytes <= 0:
        return "-"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


# ── 화면 상태 계산 ───────────────────────────────────────────────────────────

def summarize(
    files: tuple[DicomFile, ...],
    exam_name: str,
    patient: PatientInfo | None = None,
    modality: str = "",
    edit: EditTarget | None = None,
) -> FormSummary:
    """검사 등록 버튼 상태와 배지를 정한다 (수정 화면은 _summarize_edit).

    등록 조건: 환자 조회 완료, 검사명, 검사 장비, 확인된 영상 1개 이상, 문제 있는 영상 없음.
    """
    if edit is not None:
        return _summarize_edit(files, exam_name, edit)
    ok_count = sum(1 for item in files if item.status == FILE_OK)
    problem_count = len(files) - ok_count

    if patient is None:
        reason = MSG_NEED_PATIENT
    elif not exam_name.strip():
        reason = MSG_NEED_EXAM_NAME
    elif modality not in MODALITY_OPTIONS:
        reason = MSG_NEED_MODALITY
    elif problem_count:
        reason = MSG_FILES_TO_CHECK
    elif not ok_count:
        reason = MSG_NEED_FILES
    else:
        reason = None

    if problem_count:
        badge = BADGE_CHECK
    elif reason is None:
        badge = BADGE_READY
    elif not (files or patient or exam_name.strip() or modality):
        badge = BADGE_NEW
    else:
        badge = BADGE_DRAFT
    return FormSummary(ok_count, problem_count, reason is None, reason, badge)


def _saved_ids(files: tuple[DicomFile, ...]) -> set[str]:
    return {item.saved_file_id for item in files if item.status == FILE_SAVED}


def _summarize_edit(files: tuple[DicomFile, ...], exam_name: str, edit: EditTarget) -> FormSummary:
    """수정 화면: 기존 검사 값을 쓰고, 검사명이나 영상이 바뀌었을 때만 수정 저장 가능 (영상은 최소 1개)."""
    usable = [item for item in files if item.status in (FILE_OK, FILE_SAVED)]
    problem_count = len(files) - len(usable)
    changed = (
        exam_name.strip() != edit.exam_name.strip()
        or _saved_ids(files) != _saved_ids(edit.files)
        or any(item.status == FILE_OK for item in files)
    )
    if problem_count:
        reason = MSG_FILES_TO_CHECK
    elif not usable:
        reason = MSG_NEED_ONE_FILE
    elif not exam_name.strip():
        reason = MSG_NEED_EXAM_NAME
    elif not changed:
        reason = MSG_NO_CHANGES
    else:
        reason = None

    if problem_count:
        badge = BADGE_CHECK
    elif reason is None:
        badge = BADGE_EDIT_READY
    else:
        badge = BADGE_EDIT
    return FormSummary(len(usable), problem_count, reason is None, reason, badge)


def build_draft(
    user: CurrentUser,
    files: tuple[DicomFile, ...],
    exam_name: str,
    patient: PatientInfo | None = None,
    modality: str = "",
    edit: EditTarget | None = None,
) -> CaseDraft:
    """등록(수정)할 내용을 만든다 (can_submit일 때 호출). 수정이면 기존 검사 값 + 남긴 영상 + 뺀 영상."""
    if edit is not None:
        kept = tuple(item for item in files if item.status in (FILE_OK, FILE_SAVED))
        return CaseDraft(
            patient=edit.patient,
            exam_name=exam_name.strip(),
            modality=edit.modality,
            files=kept,
            department_id=edit.department_id,
            created_by=user.uid,
            case_id=edit.case_id,
            removed_file_ids=tuple(sorted(_saved_ids(edit.files) - _saved_ids(kept))),
        )
    if patient is None:
        raise ValueError("조회한 환자가 없습니다.")
    return CaseDraft(
        patient=patient,
        exam_name=exam_name.strip(),
        modality=modality,
        files=tuple(item for item in files if item.status == FILE_OK),
        department_id=user.department_id,
        created_by=user.uid,
    )


def reset_state() -> None:
    """이 화면의 세션 값(환자번호, 검사명, 불러온 파일 등)을 지운다."""
    for key in [k for k in st.session_state.keys() if str(k).startswith(_STATE_PREFIX)]:
        del st.session_state[key]


def _files() -> tuple[DicomFile, ...]:
    return st.session_state.get(_FILES_KEY, ())


def _editing() -> EditTarget | None:
    return st.session_state.get(_EDIT_KEY)


def _current_patient() -> PatientInfo | None:
    """조회한 환자. 조회한 뒤 환자번호 칸을 고쳤으면 None (다시 조회해야 함)."""
    edit = _editing()
    if edit is not None:
        return edit.patient
    patient = st.session_state.get(_PATIENT_KEY)
    typed = _clean(st.session_state.get(_form_key("patient_id")))
    return patient if patient is not None and patient.patient_id == typed else None


def _current_modality() -> str:
    edit = _editing()
    if edit is not None:
        return edit.modality
    value = _clean(st.session_state.get(_form_key("modality")))
    return value if value in MODALITY_OPTIONS else ""


# ── 검사 수정 시작 (app.py에서 호출) ─────────────────────────────────────────

def edit_target_from_case(case: Mapping[str, object], files: Iterable[Mapping[str, object]] = ()) -> EditTarget:
    """get_case_detail 결과(case)와 원본 영상 목록(files)으로 EditTarget을 만든다. case_id가 없으면 ValueError."""
    case_id = _clean(case.get("case_id"))
    if not case_id:
        raise ValueError("수정할 검사의 case_id가 없습니다.")
    patient = patient_from_record(_clean(case.get("patient_id")), case.get("patient"))
    saved = tuple(
        DicomFile(
            file_id=index,
            file_name=_clean(info.get("original_name")) or _clean(info.get("file_id")),
            data=b"",
            status=FILE_SAVED,
            size_bytes=_size(info.get("size_bytes")),
            saved_file_id=_clean(info.get("file_id")),
        )
        for index, info in enumerate(files, start=1)
    )
    return EditTarget(
        case_id=case_id, patient=patient, exam_name=_clean(case.get("exam_info")),
        modality=_clean(case.get("exam_type")).upper(), department_id=_clean(case.get("department_id")), files=saved,
    )


def _size(value: object) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def start_edit(target: EditTarget) -> None:
    """수정 화면으로 준비한다 (작성 중이던 내용은 지우고 기존 값을 채움)."""
    reset_state()
    state = st.session_state
    state[_EDIT_KEY] = target
    state[_FILES_KEY] = target.files
    state[_NEXT_FILE_ID_KEY] = len(target.files) + 1
    state[_form_key("exam_name")] = target.exam_name  # 기존 검사명


def is_editing() -> bool:
    """수정 화면인지."""
    return _editing() is not None


# ── 아이콘 (Figma SVG) ───────────────────────────────────────────────────────

# 환자 카드의 기본 얼굴
_ICON_AVATAR = _svg(104, 104, (
    '<circle cx="52" cy="52" r="52" fill="#F4F6F9"/>'
    '<circle cx="52" cy="39" r="16" fill="#A9B4C2"/>'
    '<rect x="22" y="61" width="60" height="30" rx="15" fill="#A9B4C2"/>'
))
# 파일 줄의 삭제(×) 버튼
_ICON_REMOVE = _svg(16, 16, f'<path d="M4.5 4.5L11.5 11.5M11.5 4.5L4.5 11.5" stroke-width="1.6" {STROKE} stroke="#8A96A5"/>')
# 검사 장비 선택칸의 ▾, 선택 메뉴의 고른 항목 ✓
_ICON_CHEVRON_DOWN = _svg(18, 18, f'<path d="M5.25 7.5L9 11.25L12.75 7.5" stroke-width="1.6" {STROKE} stroke="#626C79"/>')
_ICON_CHECK = _svg(20, 20, f'<path d="M4.16667 10L8.33333 14.1667L15.8333 5.83333" stroke-width="1.41667" {STROKE} stroke="#3266C3"/>')


# ── 화면 배치 CSS (--u = 화면 높이 / 960, 좌표는 Figma 값) ────────────────────

_STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700&display=swap');

html, body, .stApp, .stMain { background:#f7f8fa !important; }

/* 처리 중: 0.4초 넘게 걸리면 회색으로 덮고 회전 표시 */
[data-testid="stApp"][data-test-script-state="running"]::before,
[data-testid="stApp"][data-test-script-state="running"]::after {
  content:''; position:fixed; z-index:1000000; visibility:hidden; opacity:0;
  animation:pacs-loading-show 0.2s ease 0.4s forwards;
}
[data-testid="stApp"][data-test-script-state="running"]::before { inset:0; background:rgba(40, 40, 40, 0.18); }
[data-testid="stApp"][data-test-script-state="running"]::after {
  left:50%; top:50%; width:calc(44 * 100vh / 960); height:calc(44 * 100vh / 960);
  margin:calc(-22 * 100vh / 960) 0 0 calc(-22 * 100vh / 960); border-radius:50%;
  border:calc(4 * 100vh / 960) solid rgba(255, 255, 255, 0.8); border-top-color:#292929;
  animation:pacs-loading-show 0.2s ease 0.4s forwards, pacs-loading-spin 0.8s linear infinite;
}
@keyframes pacs-loading-show { to { visibility:visible; opacity:1; } }
@keyframes pacs-loading-spin { to { transform:rotate(360deg); } }
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stSidebar"], #MainMenu, footer { display:none !important; }
.stMainBlockContainer { max-width:none !important; padding:0 !important; margin:0 !important; }

.st-key-pacs_reg_stage {
  --u:calc(100vh / 960);
  position:fixed !important; inset:0; z-index:1; overflow:hidden;
  background:#f7f8fa; color:#1d1d1d; font-family:'Noto Sans KR', sans-serif; font-weight:400;
}
.st-key-pacs_reg_stage * { box-sizing:border-box; }

/* Streamlit 기본 간격·여백·글꼴 제거 */
.st-key-pacs_reg_stage [data-testid="stVerticalBlock"],
.st-key-pacs_reg_stage [data-testid="stHorizontalBlock"] { gap:0 !important; }
.st-key-pacs_reg_stage [data-testid="stElementContainer"] { margin:0 !important; }
.st-key-pacs_reg_stage [data-testid="stMarkdown"],
.st-key-pacs_reg_stage [data-testid="stMarkdownContainer"],
.st-key-pacs_reg_stage [data-testid="stHeading"],
.st-key-pacs_reg_stage [data-testid="stHeadingWithActionElements"],
.st-key-pacs_reg_stage [data-testid="stMarkdownContainer"] p,
.st-key-pacs_reg_stage h1, .st-key-pacs_reg_stage h2, .st-key-pacs_reg_stage h3 {
  margin:0 !important; padding:0 !important; font-family:inherit; font-size:inherit;
  font-weight:inherit; line-height:inherit; letter-spacing:normal; color:inherit; white-space:inherit;
}
.st-key-pacs_reg_stage [data-testid="stHeaderActionElements"] { display:none !important; }
.st-key-pacs_reg_stage button { font-family:inherit !important; }
.st-key-pacs_reg_stage [data-testid="stButtonShortcut"], .st-key-pacs_reg_stage kbd { display:none !important; }
.st-key-pacs_reg_stage button:focus-visible { outline:2px solid #3266c3 !important; outline-offset:2px; }

/* 절대 좌표로 배치하는 블록 */
.st-key-pacs_reg_main, .st-key-pacs_reg_title,
.st-key-pacs_reg_info, .st-key-pacs_reg_dicom, .st-key-pacs_reg_upload, .st-key-pacs_reg_thead,
.st-key-pacs_reg_rows, .st-key-pacs_reg_empty, .st-key-pacs_reg_cancel, .st-key-pacs_reg_submit,
.st-key-pacs_reg_lookup, [class*="st-key-pacs_reg_field_"] {
  position:absolute !important;
}
/* 절대 좌표 글자 칸: 내용 너비, 한 줄 */
[class*="st-key-pacs_reg_badge_"], .st-key-pacs_reg_info_title, .st-key-pacs_reg_required, .st-key-pacs_reg_help,
.st-key-pacs_reg_dicom_title, .st-key-pacs_reg_count, .st-key-pacs_reg_dicom_sub,
[class*="st-key-pacs_reg_th_"], [class*="st-key-pacs_reg_cfile_"],
[class*="st-key-pacs_reg_cdim_"], [class*="st-key-pacs_reg_cbytes_"],
[class*="st-key-pacs_reg_cstatus_"] {
  position:absolute !important; width:auto !important; white-space:nowrap;
}

/* ── 본문 (상단 바 아래, 사이드바 오른쪽. 배경 #f7f8fa) ── */
.st-key-pacs_reg_main {
  left:calc(204 * var(--u)); right:0; top:calc(64 * var(--u)); bottom:0; width:auto !important; background:#f7f8fa;
}
.st-key-pacs_reg_title { left:calc(32 * var(--u)); top:calc(24 * var(--u)); width:auto !important; white-space:nowrap; }
.st-key-pacs_reg_title_text { font-size:calc(26 * var(--u)); line-height:calc(39 * var(--u)); font-weight:700; color:#1d1d1d; }
.st-key-pacs_reg_subtitle { margin-top:calc(5 * var(--u)); font-size:calc(13 * var(--u)); line-height:calc(20 * var(--u)); color:#626c79; }
/* 상태 배지 (key: new / draft / check / ready, 수정 화면도 같은 모양) */
[class*="st-key-pacs_reg_badge_"] {
  right:calc(32 * var(--u)); top:calc(36 * var(--u)); min-width:calc(158 * var(--u)); height:calc(30 * var(--u));
  display:flex !important; align-items:center; justify-content:center; padding:0 calc(20 * var(--u));
  border-radius:calc(15 * var(--u)); background:#edf3fc; color:#3266c3;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:700;
}
.st-key-pacs_reg_badge_check { background:#fdeeee; color:#c43c3c; }
.st-key-pacs_reg_badge_ready { background:#3266c3; color:#fff; }

/* 카드 공통: 흰 배경, 테두리 #dee3e9, 모서리 10 */
.st-key-pacs_reg_info, .st-key-pacs_reg_dicom {
  left:calc(32 * var(--u)); right:calc(32 * var(--u)); width:auto !important;
  background:#fff; border:1px solid #dee3e9; border-radius:calc(10 * var(--u)); overflow:hidden;
}

/* ── 환자 및 검사 정보 카드: 위 112, 높이 292 ── */
.st-key-pacs_reg_info { top:calc(112 * var(--u)); height:calc(292 * var(--u)); }
.st-key-pacs_reg_info::before {   /* 제목 아래 구분선 (y 57) */
  content:''; position:absolute; left:calc(23 * var(--u)); right:calc(23 * var(--u)); top:calc(57 * var(--u));
  height:1px; background:#dee3e9;
}
.st-key-pacs_reg_info::after {    /* 기본 얼굴 (23, 87) 104×104 */
  content:''; position:absolute; left:calc(23 * var(--u)); top:calc(87 * var(--u));
  width:calc(104 * var(--u)); height:calc(104 * var(--u)); background:@ICON_AVATAR@ center / contain no-repeat;
}
.st-key-pacs_reg_info_title {
  left:calc(23 * var(--u)); top:calc(17 * var(--u)); font-size:calc(16 * var(--u)); line-height:calc(24 * var(--u)); font-weight:700;
}
.st-key-pacs_reg_required {
  right:calc(57 * var(--u)); top:calc(22 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#626c79;
}
.st-key-pacs_reg_help {
  left:calc(159 * var(--u)); top:calc(248 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#626c79;
}
/* 입력 항목: 라벨(12, 굵게) 아래 6 간격으로 칸(높이 40, 모서리 7) */
[class*="st-key-pacs_reg_field_"] { gap:0 !important; }
/* 첫 줄: 환자번호(입력) + 조회 버튼 → 이름 · 성별 · 나이 (조회 결과) */
.st-key-pacs_reg_field_pid { left:calc(159 * var(--u)); top:calc(77 * var(--u)); width:calc(230 * var(--u)) !important; }
.st-key-pacs_reg_lookup { left:calc(397 * var(--u)); top:calc(101 * var(--u)); width:calc(64 * var(--u)) !important; height:calc(40 * var(--u)); }
.st-key-pacs_reg_field_name { left:calc(489 * var(--u)); top:calc(77 * var(--u)); width:calc(203 * var(--u)) !important; }
.st-key-pacs_reg_field_sex { left:calc(732 * var(--u)); top:calc(77 * var(--u)); width:calc(74 * var(--u)) !important; }
.st-key-pacs_reg_field_age { left:calc(855 * var(--u)); top:calc(77 * var(--u)); width:calc(76 * var(--u)) !important; }
.st-key-pacs_reg_field_exam { left:calc(159 * var(--u)); top:calc(163 * var(--u)); width:calc(573 * var(--u)) !important; }
.st-key-pacs_reg_field_modality { left:calc(855 * var(--u)); top:calc(163 * var(--u)); width:calc(234 * var(--u)) !important; }
[class*="st-key-pacs_reg_label_"] {
  margin-bottom:calc(6 * var(--u)); white-space:nowrap;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:700; color:#626c79;
}
/* 자동 입력 칸(읽기 전용): 회색 배경. 값이 없으면 안내 글자(#626c79), 있으면 진한 글자 */
[class*="st-key-pacs_reg_value_"] {
  width:100% !important; height:calc(40 * var(--u)) !important; flex:0 0 auto !important;
  display:flex !important; flex-direction:column; justify-content:center;
  padding:0 calc(11 * var(--u)); overflow:hidden; white-space:nowrap;
  background:#f4f6f9; border:1px solid #dee3e9; border-radius:calc(7 * var(--u));
  font-size:calc(13 * var(--u)); line-height:calc(20 * var(--u)); color:#626c79;
}
[class*="st-key-pacs_reg_value_set_"] { color:#1d1d1d; font-weight:500; }
[class*="st-key-pacs_reg_value_"] :is([data-testid="stElementContainer"], [data-testid="stMarkdown"],
  [data-testid="stMarkdownContainer"], p) { width:100% !important; overflow:hidden; text-overflow:ellipsis; }
/* 직접 입력칸(환자번호·검사명·검사 장비): 흰 배경, 테두리 #dee3e9, 누르면 파란 테두리 */
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="stTextInput"],
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] { width:100% !important; }
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="stTextInputRootElement"],
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] > div > div {
  height:calc(40 * var(--u)) !important; min-height:0 !important;
  background:#fff !important; border:1px solid #dee3e9 !important; border-radius:calc(7 * var(--u)) !important; box-shadow:none !important;
}
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="stTextInputRootElement"]:focus-within,
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] > div > div:focus-within { border-color:#3266c3 !important; }
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="stTextInputRootElement"] > div,
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam, .st-key-pacs_reg_field_modality) [data-baseweb="base-input"] {
  background:transparent !important;
}
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam, .st-key-pacs_reg_field_modality) input {
  height:100% !important; padding:0 calc(11 * var(--u)) !important; background:transparent !important;
  color:#1d1d1d !important; -webkit-text-fill-color:#1d1d1d; caret-color:#1d1d1d;
  font-family:inherit !important; font-size:calc(13 * var(--u)) !important;
}
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam, .st-key-pacs_reg_field_modality) input::placeholder {
  color:#74808f !important; -webkit-text-fill-color:#74808f; opacity:1;
}
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) input:disabled { cursor:not-allowed; }
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="stTextInputRootElement"]:has(input:disabled) {
  background:#f4f6f9 !important;
}
:is(.st-key-pacs_reg_field_pid, .st-key-pacs_reg_field_exam) [data-testid="InputInstructions"] { display:none !important; }
/* 검사 장비 선택칸: 글자 x 11, 오른쪽 ▾ 아이콘 하나 */
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] > div > div { display:flex; align-items:center; overflow:hidden; cursor:pointer; }
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] input { flex:1 1 auto; min-width:0; cursor:pointer; }
/* 처음 값이 없는 선택칸은 고른 뒤 "값 지우기" 버튼이 생긴다. 다른 장비는 다시 고르면 되므로 숨긴다 */
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] button[aria-label="Clear value"] { display:none !important; }
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] button:not([aria-label="Clear value"]) {
  flex:0 0 auto; width:calc(40 * var(--u)) !important; height:100% !important; padding:0 !important; border:0 !important;
  background:transparent @ICON_CHEVRON_DOWN@ right calc(11 * var(--u)) center / calc(18 * var(--u)) no-repeat !important;
}
.st-key-pacs_reg_field_modality [data-testid="stSelectbox"] button svg { display:none !important; }
/* 조회 버튼: 64×40, 파란 테두리 */
.st-key-pacs_reg_lookup :is([data-testid="stElementContainer"], [data-testid="stButton"], [data-testid="stButton"] > div, button) {
  width:100% !important; height:100% !important; min-height:0 !important;
}
.st-key-pacs_reg_lookup button {
  padding:0 !important; background:#fff !important; border:1px solid #3266c3 !important;
  border-radius:calc(7 * var(--u)) !important; box-shadow:none !important;
}
.st-key-pacs_reg_lookup button p {
  color:#3266c3 !important; font-size:calc(13 * var(--u)) !important; line-height:calc(20 * var(--u)) !important; font-weight:700 !important;
}
.st-key-pacs_reg_lookup button:hover { background:#edf3fc !important; }

/* ── 선택 메뉴 (화면 밖 층이라 --u 대신 100vh 사용) ── */
[data-testid="stSelectboxVirtualDropdown"] {
  height:auto !important; max-height:none !important; padding:calc(6 * 100vh / 960) !important;
  background:#fff !important; border:1px solid #dee3e9 !important; border-radius:calc(8 * 100vh / 960) !important;
  box-shadow:0 calc(8 * 100vh / 960) calc(24 * 100vh / 960) rgba(0, 0, 0, 0.12) !important;
  font-family:'Noto Sans KR', sans-serif !important;
}
[data-testid="stSelectboxVirtualDropdown"] [role="listbox"] {
  height:auto !important; max-height:none !important; display:flex !important; flex-direction:column; gap:calc(2 * 100vh / 960);
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"] { height:calc(36 * 100vh / 960) !important; padding:0 !important; }
[data-testid="stSelectboxVirtualDropdown"] [role="option"] > div {
  display:flex !important; align-items:center; width:100%; height:100% !important;
  padding:0 calc(10 * 100vh / 960) !important; border-radius:calc(4 * 100vh / 960) !important;
  background:transparent !important; color:#1d1d1d !important;
  font-size:calc(13 * 100vh / 960) !important; font-weight:400; line-height:1.5;
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover > div { background:#f4f6f9 !important; }
[data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] > div {
  background:#edf3fc @ICON_CHECK@ right calc(10 * 100vh / 960) center / calc(20 * 100vh / 960) no-repeat !important;
  color:#3266c3 !important; font-weight:700;
}

/* ── DICOM 영상 카드: 위 424, 높이 360 ── */
.st-key-pacs_reg_dicom { top:calc(424 * var(--u)); height:calc(360 * var(--u)); }
.st-key-pacs_reg_dicom_title {
  left:calc(23 * var(--u)); top:calc(19 * var(--u)); font-size:calc(16 * var(--u)); line-height:calc(24 * var(--u)); font-weight:700;
}
.st-key-pacs_reg_count {   /* 불러온 파일 수: 34×22 둥근 배지 */
  left:calc(129 * var(--u)); top:calc(21 * var(--u)); min-width:calc(34 * var(--u)); height:calc(22 * var(--u));
  display:flex !important; align-items:center; justify-content:center; padding:0 calc(9 * var(--u));
  border-radius:calc(11 * var(--u)); background:#edf3fc; color:#3266c3;
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); font-weight:700; font-variant-numeric:tabular-nums;
}
.st-key-pacs_reg_dicom_sub {
  left:calc(23 * var(--u)); top:calc(48 * var(--u)); font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); color:#626c79;
}
/* DICOM 불러오기: 파일 선택칸을 파란 버튼 모양으로 */
.st-key-pacs_reg_upload {
  right:calc(23 * var(--u)); top:calc(21 * var(--u)); width:calc(166 * var(--u)) !important; height:calc(40 * var(--u));
}
.st-key-pacs_reg_upload [data-testid="stFileUploader"], .st-key-pacs_reg_upload [data-testid="stFileUploader"] > section,
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"] { width:100% !important; height:calc(40 * var(--u)) !important; }
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"] {
  position:relative; display:block !important; min-height:0 !important; padding:0 !important; margin:0 !important;
  border:0 !important; border-radius:calc(7 * var(--u)) !important; background:#3266c3 !important; overflow:hidden; cursor:pointer;
}
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"]:hover { background:#2a57a8 !important; }
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"]::after {
  content:'+  DICOM 불러오기'; position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
  white-space:pre; pointer-events:none; color:#fff;
  font-size:calc(13 * var(--u)); line-height:calc(20 * var(--u)); font-weight:700;
}
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzoneInstructions"] { display:none !important; }
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"],
.st-key-pacs_reg_upload [data-testid="stFileUploaderDropzone"] button {
  position:absolute !important; inset:0; width:100% !important; height:100% !important; min-height:0 !important;
  margin:0 !important; padding:0 !important; border:0 !important; opacity:0; cursor:pointer;
}
.st-key-pacs_reg_upload [data-testid="stFileUploaderFile"], .st-key-pacs_reg_upload [data-testid="stFileUploaderPagination"],
.st-key-pacs_reg_upload [data-testid="stFileUploaderDeleteBtn"] { display:none !important; }

/* 파일 표 머리줄 (칸 위치는 표 너비 비율) */
.st-key-pacs_reg_thead {
  left:0; right:0; top:calc(87 * var(--u)); height:calc(40 * var(--u)); width:auto !important;
  background:#f4f6f9; border-top:1px solid #dee3e9; border-bottom:1px solid #dee3e9;
}
[class*="st-key-pacs_reg_th_"] {
  top:calc(10 * var(--u)); font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:700; color:#626c79;
}
.st-key-pacs_reg_th_file, [class*="st-key-pacs_reg_cfile_"] { left:calc(24 * var(--u)); }
.st-key-pacs_reg_th_dim, [class*="st-key-pacs_reg_cdim_"] { left:50%; }
.st-key-pacs_reg_th_bytes, [class*="st-key-pacs_reg_cbytes_"] { left:68%; }
.st-key-pacs_reg_th_status, [class*="st-key-pacs_reg_cstatus_"] { left:87.18%; }

/* 파일 줄: 머리줄 아래부터 카드 끝까지, 넘치면 스크롤 */
.st-key-pacs_reg_rows {
  left:0; right:0; top:calc(127 * var(--u)); bottom:0; width:auto !important;
  display:block !important; overflow-y:auto !important; overflow-x:hidden;
  scrollbar-width:thin; scrollbar-color:#cfd6df transparent;
}
[class*="st-key-pacs_reg_row_"] {
  position:relative; flex:0 0 auto; height:calc(52 * var(--u)); border-bottom:1px solid #eef1f5; background:#fff;
}
[class*="st-key-pacs_reg_row_"]:hover { background:#fafbfc; }
[class*="st-key-pacs_reg_cfile_"] {
  top:calc(17 * var(--u)); right:54%; overflow:hidden;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:500; color:#1d1d1d;
}
[class*="st-key-pacs_reg_cfile_"]
  :is([data-testid="stElementContainer"], [data-testid="stMarkdown"], [data-testid="stMarkdownContainer"], p) {
  width:100% !important; overflow:hidden; text-overflow:ellipsis;
}
[class*="st-key-pacs_reg_cdim_"], [class*="st-key-pacs_reg_cbytes_"] {
  top:calc(17 * var(--u)); font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); color:#333; font-variant-numeric:tabular-nums;
}
/* 파일 상태 배지 (key: ok / bad / saved) */
[class*="st-key-pacs_reg_cstatus_"] {
  top:calc(14 * var(--u)); height:calc(24 * var(--u)); display:flex !important; flex-direction:column; justify-content:center;
  padding:0 calc(10 * var(--u)); border-radius:calc(12 * var(--u));
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); font-weight:700;
}
[class*="st-key-pacs_reg_cstatus_ok_"] { background:#edf3fc; color:#3266c3; }
[class*="st-key-pacs_reg_cstatus_bad_"] { background:#fdeeee; color:#c43c3c; }
[class*="st-key-pacs_reg_cstatus_saved_"] { background:#f2f2f2; color:#444; }
/* 줄 오른쪽 끝 삭제(×) 버튼: 28×28 */
[class*="st-key-pacs_reg_remove_"] {
  position:absolute !important; right:calc(16 * var(--u)); top:calc(12 * var(--u));
  width:calc(28 * var(--u)) !important; height:calc(28 * var(--u));
}
[class*="st-key-pacs_reg_remove_"] :is([data-testid="stElementContainer"], [data-testid="stButton"],
  [data-testid="stButton"] > div, [data-testid="stTooltipIcon"], [data-testid="stTooltipHoverTarget"], button) {
  width:100% !important; height:100% !important; min-height:0 !important;
}
[class*="st-key-pacs_reg_remove_"] button {
  padding:0 !important; border:0 !important; border-radius:calc(6 * var(--u)) !important; box-shadow:none !important;
  background:transparent @ICON_REMOVE@ center / calc(16 * var(--u)) no-repeat !important;
}
[class*="st-key-pacs_reg_remove_"] button:hover:enabled { background-color:#f1f3f6 !important; }
[class*="st-key-pacs_reg_remove_"] button p { font-size:0 !important; }

/* 빈 상태: (23, 145) 높이 194, 글자는 가운데 정렬 */
.st-key-pacs_reg_empty {
  left:calc(23 * var(--u)); right:calc(23 * var(--u)); top:calc(145 * var(--u)); height:calc(194 * var(--u));
  width:auto !important; background:#fff; border-radius:calc(7 * var(--u)); text-align:center;
}
.st-key-pacs_reg_empty_title {
  position:absolute !important; left:0; right:0; top:calc(53 * var(--u));
  font-size:calc(15 * var(--u)); line-height:calc(23 * var(--u)); font-weight:700; color:#1d1d1d;
}
.st-key-pacs_reg_empty_line1 {
  position:absolute !important; left:0; right:0; top:calc(106 * var(--u));
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); color:#626c79;
}
.st-key-pacs_reg_empty_line2 {
  position:absolute !important; left:0; right:0; top:calc(124 * var(--u)); white-space:pre;
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#626c79;
}

/* ── 하단: 취소 · 검사 등록(수정 저장) 버튼 ── */
.st-key-pacs_reg_main::after {
  content:''; position:absolute; left:calc(32 * var(--u)); right:calc(32 * var(--u)); top:calc(802 * var(--u));
  height:1px; background:#dee3e9;
}
.st-key-pacs_reg_cancel { right:calc(160 * var(--u)); top:calc(817 * var(--u)); width:calc(88 * var(--u)) !important; height:calc(42 * var(--u)); }
.st-key-pacs_reg_submit { right:calc(33 * var(--u)); top:calc(817 * var(--u)); width:calc(120 * var(--u)) !important; height:calc(42 * var(--u)); }
:is(.st-key-pacs_reg_cancel, .st-key-pacs_reg_submit) :is([data-testid="stElementContainer"], [data-testid="stButton"],
  [data-testid="stButton"] > div, [data-testid="stTooltipIcon"], [data-testid="stTooltipHoverTarget"], button) {
  width:100% !important; height:100% !important; min-height:0 !important;
}
:is(.st-key-pacs_reg_cancel, .st-key-pacs_reg_submit) button {
  padding:0 !important; border-radius:calc(7 * var(--u)) !important; box-shadow:none !important;
}
:is(.st-key-pacs_reg_cancel, .st-key-pacs_reg_submit) button p {
  font-size:calc(13 * var(--u)) !important; line-height:calc(20 * var(--u)) !important; font-weight:700 !important;
}
.st-key-pacs_reg_cancel button { background:#fff !important; border:1px solid #dee3e9 !important; }
.st-key-pacs_reg_cancel button p { color:#626c79 !important; }
.st-key-pacs_reg_cancel button:hover { background:#f4f6f9 !important; }
.st-key-pacs_reg_submit button { background:#3266c3 !important; border:0 !important; }
.st-key-pacs_reg_submit button p { color:#fff !important; }
.st-key-pacs_reg_submit button:hover:enabled { background:#2a57a8 !important; }
.st-key-pacs_reg_submit button:disabled { background:#dfe7f2 !important; cursor:not-allowed; opacity:1 !important; }
.st-key-pacs_reg_submit button:disabled p { color:#687c98 !important; }
</style>
"""

_STYLE = (
    _STYLE.replace("@ICON_AVATAR@", _css_icon(_ICON_AVATAR))
    .replace("@ICON_REMOVE@", _css_icon(_ICON_REMOVE))
    .replace("@ICON_CHEVRON_DOWN@", _css_icon(_ICON_CHEVRON_DOWN))
    .replace("@ICON_CHECK@", _css_icon(_ICON_CHECK))
)


# ── 이벤트 처리 (버튼 콜백) ──────────────────────────────────────────────────

def _emit(kind: str, target: str | None = None) -> None:
    st.session_state[_EVENT_KEY] = RegisterEvent(kind=kind, target=target)


def _form_key(name: str) -> str:
    # 입력칸을 비우려고 key에 번호를 붙인다
    return f"_pacs_reg_{name}_{st.session_state.get(_FORM_VERSION_KEY, 0)}"


def _upload_key() -> str:
    return f"_pacs_reg_upload_{st.session_state.get(_UPLOAD_VERSION_KEY, 0)}"


def _lookup_patient(show_empty: bool) -> None:
    """환자번호 칸의 값으로 환자를 조회해 위 칸에 채운다. 실패하면 알림만 띄운다."""
    state = st.session_state
    patient_id = _clean(state.get(_form_key("patient_id")))
    if not patient_id:
        state.pop(_PATIENT_KEY, None)
        if show_empty:
            state[_NOTICE_KEY] = MSG_NEED_PATIENT_ID
        return
    if _current_patient() is not None:  # 같은 번호로 이미 조회함 (Enter 뒤 조회 버튼 등)
        return
    state.pop(_PATIENT_KEY, None)
    user = state.get(_SUBMIT_USER_KEY)
    if user is None:
        return
    try:
        state[_PATIENT_KEY] = load_patient(user, patient_id)
    except (AppError, PermissionError) as error:
        state[_NOTICE_KEY] = str(error) or MSG_PATIENT_FAILED
    except Exception:
        _logger.exception("환자 조회 실패: %s", patient_id)
        state[_NOTICE_KEY] = MSG_PATIENT_FAILED


def _on_patient_id_change() -> None:
    """환자번호 칸에서 Enter: 바로 조회 (칸을 비웠으면 조회한 환자만 지움)."""
    _lookup_patient(show_empty=False)


def _on_lookup() -> None:
    """조회 버튼."""
    _lookup_patient(show_empty=True)


def _on_upload() -> None:
    """고른 파일을 목록에 더하고 파일 선택칸은 비운다.

    같은 내용(SHA-256)의 파일은 이름이 달라도 한 번만 넣고, 이미 등록된 영상은 "이미 등록됨"으로 표시한다.
    """
    from src.services.image import file_sha256

    state = st.session_state
    user = state.get(_SUBMIT_USER_KEY)
    picked = state.get(_upload_key()) or []
    current = list(_files())
    known = {item.sha256 for item in current if item.sha256}
    duplicates, registered, failed = [], [], []
    for uploaded in picked:
        data = uploaded.getvalue()
        sha256 = file_sha256(data)
        if sha256 in known:
            duplicates.append(uploaded.name)
            continue
        known.add(sha256)
        file_id = state.get(_NEXT_FILE_ID_KEY, 1)
        state[_NEXT_FILE_ID_KEY] = file_id + 1
        item = check_registered(user, read_dicom(uploaded.name, data, file_id, sha256))
        if item.status == FILE_REGISTERED:
            registered.append(item.file_name)
        elif item.status == FILE_CHECK_FAILED:
            failed.append(item.file_name)
        current.append(item)
    state[_FILES_KEY] = tuple(current)
    state[_UPLOAD_VERSION_KEY] = state.get(_UPLOAD_VERSION_KEY, 0) + 1
    notices = []
    if registered:
        notices.append(MSG_ALREADY_REGISTERED.format(names=", ".join(registered)))
    if failed:
        notices.append(MSG_CHECK_FAILED.format(names=", ".join(failed)))
    if duplicates:
        notices.append(MSG_DUPLICATE_FILE.format(names=", ".join(duplicates)))
    if notices:
        state[_NOTICE_KEY] = "\n".join(notices)


def _remove_file(file_id: int) -> None:
    st.session_state[_FILES_KEY] = tuple(item for item in _files() if item.file_id != file_id)


def _on_cancel() -> None:
    """취소: 입력을 지우고 검사 목록으로."""
    reset_state()
    _emit(EVENT_NAVIGATE, TARGET_CASE_LIST)


def _on_submit(exam_key: str) -> None:
    """검사 등록·수정 저장: 저장하고 검사 목록으로 이동 (실패하면 화면에 남아 안내)."""
    files = _files()
    exam_name = str(st.session_state.get(exam_key) or "")
    patient, modality = _current_patient(), _current_modality()
    # 누른 시점의 값으로 한 번 더 확인
    user = st.session_state.get(_SUBMIT_USER_KEY)
    edit = _editing()
    if user is None or not summarize(files, exam_name, patient, modality, edit).can_submit:
        return
    draft = build_draft(user, files, exam_name, patient, modality, edit)
    failed_message, done_message, partial_message = (
        (MSG_UPDATE_FAILED, MSG_UPDATED, MSG_UPDATE_PARTIAL) if edit else (MSG_REGISTER_FAILED, MSG_REGISTERED, MSG_UPLOAD_PARTIAL)
    )
    try:
        failed = update_registered_case(user, draft, edit) if edit else register_case(user, draft)
    except (AppError, PermissionError) as error:
        st.session_state[_NOTICE_KEY] = str(error) or failed_message  # 화면은 그대로 두고 다시 시도
        return
    except Exception:
        _logger.exception("검사 수정 실패" if edit else "검사 등록 실패")
        st.session_state[_NOTICE_KEY] = failed_message
        return
    exam_list.refresh_exams()
    reset_state()
    message = partial_message.format(count=len(failed), names=", ".join(failed)) if failed else done_message
    layout.notify(message, TARGET_CASE_LIST)  # 검사 목록이 열릴 때 띄움
    _emit(EVENT_NAVIGATE, TARGET_CASE_LIST)


def update_registered_case(user: CurrentUser, draft: CaseDraft, edit: EditTarget) -> list[str]:
    """검사 수정 저장. 처리하지 못한 영상을 "이름 (추가/빼기: 이유)"로 돌려준다.

    순서: 검사명 수정(services.case.update_case) → 새 영상 추가 → 뺀 영상 삭제.
    - 검사명 수정이 수정 가능 여부(본인 등록·미배정)를 확정하므로 먼저 하고, 실패하면 그대로 올린다(아무것도 바뀌지 않음).
    - 빼기를 마지막에 해서, 추가가 실패해도 기존 영상을 잃지 않는다.
    """
    from src.services.case import update_case
    from src.services.image import add_original_image, remove_original_image

    update_case(user.uid, draft.case_id, draft.exam_name)
    failed = []
    for item in draft.new_files:
        try:
            add_original_image(user.uid, draft.case_id, item.file_name, item.data)
        except Exception as error:
            _logger.warning("수정 중 영상 추가 실패: %s", item.file_name, exc_info=True)
            failed.append(_failure_text(item.file_name, "추가", error))
    names = {item.saved_file_id: item.file_name for item in edit.files}
    for file_id in draft.removed_file_ids:
        try:
            remove_original_image(user.uid, draft.case_id, file_id)
        except Exception as error:
            _logger.warning("수정 중 영상 빼기 실패: %s", file_id, exc_info=True)
            failed.append(_failure_text(names.get(file_id, file_id), "빼기", error))
    return failed


def _failure_text(name: str, action: str, error: Exception) -> str:
    """처리하지 못한 영상 안내 (알려진 오류면 이유까지)."""
    reason = str(error) if isinstance(error, (AppError, PermissionError)) and str(error) else ""
    return f"{name} ({action}: {reason})" if reason else f"{name} ({action})"


def register_case(user: CurrentUser, draft: CaseDraft) -> list[str]:
    """검사를 만들고(create_case) 영상을 저장한다(upload_original_image). 저장 못 한 파일 이름을 돌려준다.

    검사 저장 실패는 그대로 올린다. 검사를 되돌리는 함수가 없어 영상 실패는 검사를 남기고 알려 준다.
    """
    from src.services.case import create_case
    from src.services.image import upload_original_image

    case_id = create_case(**draft.case_create_args())
    failed = []
    for item in draft.files:
        try:
            upload_original_image(user.uid, case_id, item.file_name, item.data)
        except Exception:
            _logger.exception("영상 저장 실패: %s", item.file_name)
            failed.append(item.file_name)
    return failed


# ── 화면 그리기 ──────────────────────────────────────────────────────────────

def _render_title(summary: FormSummary, editing: bool = False) -> None:
    with st.container(key="pacs_reg_title"):
        with st.container(key="pacs_reg_title_text"):
            st.title("검사 수정" if editing else "검사 등록", anchor=False)
        _text(
            "pacs_reg_subtitle",
            "등록된 검사 정보를 확인하고 수정하세요." if editing else "환자번호로 환자를 조회하고 DICOM 영상을 등록하세요.",
        )
    badge_kind = {
        BADGE_NEW: "new", BADGE_DRAFT: "draft", BADGE_CHECK: "check", BADGE_READY: "ready",
        BADGE_EDIT: "draft", BADGE_EDIT_READY: "ready",
    }[summary.badge]
    with st.container(key=f"pacs_reg_badge_{badge_kind}"):
        st.markdown(_md(summary.badge), text_alignment="center")


def _render_value_field(name: str, label: str, value: str, placeholder: str) -> None:
    """자동 입력 칸 (읽기 전용, 값 유무로 글자색이 바뀜)."""
    with st.container(key=f"pacs_reg_field_{name}"):
        _text(f"pacs_reg_label_{name}", label)
        _text(f"pacs_reg_value_{'set' if value else 'empty'}_{name}", value or placeholder)


def _render_patient_id(edit: EditTarget | None) -> None:
    """환자번호: 새 등록은 입력칸 + 조회 버튼, 수정은 읽기 전용."""
    if edit is not None:
        _render_value_field("pid", "환자번호 *", edit.patient.patient_id, "—")
        return
    with st.container(key="pacs_reg_field_pid"):
        _text("pacs_reg_label_pid", "환자번호 *")
        st.text_input(
            "환자번호",
            key=_form_key("patient_id"),
            placeholder="환자번호 입력",
            max_chars=MAX_PATIENT_ID_CHARS,
            on_change=_on_patient_id_change,
            label_visibility="collapsed",
        )
    with st.container(key="pacs_reg_lookup"):
        st.button("조회", key="pacs_reg_lookup_button", width="stretch", on_click=_on_lookup)


def _render_modality(edit: EditTarget | None) -> None:
    """검사 장비: 새 등록은 선택칸(CT·MR·CR·US), 수정은 읽기 전용."""
    if edit is not None:
        _render_value_field("modality", "검사 장비 *", edit.modality, "—")
        return
    with st.container(key="pacs_reg_field_modality"):
        _text("pacs_reg_label_modality", "검사 장비 *")
        st.selectbox(
            "검사 장비",
            MODALITY_OPTIONS,
            index=None,
            key=_form_key("modality"),
            placeholder="검사 장비 선택",
            label_visibility="collapsed",
        )


def _render_info(patient: PatientInfo | None, edit: EditTarget | None = None) -> str:
    """환자 및 검사 정보 카드. 검사명 입력칸의 key를 돌려준다."""
    exam_key = _form_key("exam_name")
    with st.container(key="pacs_reg_info"):
        _text("pacs_reg_info_title", "환자 및 검사 정보")
        _text("pacs_reg_required", "* 필수 항목")
        _render_patient_id(edit)
        age = f"{patient.age} 세" if patient and patient.age is not None else ""
        _render_value_field("name", "환자 이름 *", patient.name if patient else "", "조회하면 자동 입력")
        _render_value_field("sex", "성별 *", patient.sex if patient else "", "—")
        _render_value_field("age", "나이 *", age, "— 세")
        with st.container(key="pacs_reg_field_exam"):
            _text("pacs_reg_label_exam", "검사명 *")
            st.text_input(
                "검사명",
                key=exam_key,
                placeholder="검사명을 입력하세요",
                max_chars=MAX_EXAM_NAME_CHARS,
                label_visibility="collapsed",
            )
        _render_modality(edit)
        _text(
            "pacs_reg_help",
            "등록된 검사의 환자 정보입니다. 검사명을 고치거나 영상을 추가·삭제할 수 있습니다."
            if edit is not None else
            "환자번호를 입력하고 조회하면 등록된 환자 정보가 채워집니다. 검사명과 검사 장비를 입력하세요.",
        )
    return exam_key


def _status_kind(status: str) -> str:
    if status == FILE_OK:
        return "ok"
    if status == FILE_SAVED:
        return "saved"
    return "bad"


def _render_file_row(item: DicomFile) -> None:
    n = item.file_id
    with st.container(key=f"pacs_reg_row_{n}"):
        _text(f"pacs_reg_cfile_{n}", item.file_name)
        _text(f"pacs_reg_cdim_{n}", f"{item.width} × {item.height}" if item.width and item.height else "-")
        _text(f"pacs_reg_cbytes_{n}", file_size_text(item.size_bytes))
        with st.container(key=f"pacs_reg_cstatus_{_status_kind(item.status)}_{n}"):
            st.markdown(_md(item.status), text_alignment="center")
        with st.container(key=f"pacs_reg_remove_{n}"):
            st.button(
                f"{item.file_name} 빼기", key=f"pacs_reg_drop_{n}",
                on_click=_remove_file, args=(n,),
            )


def _render_dicom(files: tuple[DicomFile, ...]) -> None:
    with st.container(key="pacs_reg_dicom"):
        _text("pacs_reg_dicom_title", "DICOM 영상")
        _text("pacs_reg_count", len(files), align="center")
        _text("pacs_reg_dicom_sub", "검사 영상을 불러오세요. 영상만 저장하며 파일 안의 환자 정보는 쓰지 않습니다.")
        with st.container(key="pacs_reg_upload"):
            st.file_uploader(
                "DICOM 불러오기",
                type=list(DICOM_EXTENSIONS),
                accept_multiple_files=True,
                key=_upload_key(),
                on_change=_on_upload,
                label_visibility="collapsed",
            )
        with st.container(key="pacs_reg_thead"):
            for name, label in (("file", "파일명"), ("dim", "영상 크기"), ("bytes", "파일 크기"), ("status", "상태")):
                _text(f"pacs_reg_th_{name}", label)
        if not files:
            with st.container(key="pacs_reg_empty"):
                _text("pacs_reg_empty_title", "DICOM 영상을 불러오세요", align="center")
                _text(
                    "pacs_reg_empty_line1",
                    "상단의 불러오기 버튼으로 파일을 선택하세요. 여러 파일을 한 번에 추가할 수 있습니다.",
                    align="center",
                )
                _text(
                    "pacs_reg_empty_line2",
                    f"지원 형식: DICOM (.dcm)  ·  파일 하나당 최대 {MAX_DICOM_FILE_MB}MB",
                    align="center",
                )
            return
        with st.container(key="pacs_reg_rows"):
            for item in files:
                _render_file_row(item)


def _render_footer(summary: FormSummary, exam_key: str, editing: bool = False) -> None:
    with st.container(key="pacs_reg_cancel"):
        st.button("취소", key="pacs_reg_cancel_button", width="stretch", on_click=_on_cancel)
    with st.container(key="pacs_reg_submit"):
        st.button(
            "수정 저장" if editing else "검사 등록",
            key="pacs_reg_submit_button",
            width="stretch",
            disabled=not summary.can_submit,
            help=summary.block_reason,
            on_click=_on_submit,
            args=(exam_key,),
        )


def render(user: CurrentUser) -> RegisterEvent | None:
    """검사 등록(또는 수정) 화면을 그립니다. 화면 이동·수정 저장이면 RegisterEvent를 돌려줍니다."""
    # 메뉴를 숨겨도 직접 들어온 경우를 막는다 (저장할 때는 create_case가 다시 확인)
    if not layout.can_open(user.uid, layout.SCREEN_CASE_REGISTER):
        reset_state()
        st.error(MSG_NEED_REGISTRAR)
        return None

    st.session_state[_SUBMIT_USER_KEY] = user  # 버튼 콜백(조회·등록)이 쓰는 사용자
    st.html(_STYLE)

    notice = st.session_state.pop(_NOTICE_KEY, None)
    if notice:
        st.toast(notice)

    files = _files()
    exam_name = str(st.session_state.get(_form_key("exam_name")) or "")
    edit = _editing()
    patient = _current_patient()
    summary = summarize(files, exam_name, patient, _current_modality(), edit)

    with st.container(key="pacs_reg_stage"):
        with st.container(key="pacs_reg_main"):
            _render_title(summary, edit is not None)
            exam_key = _render_info(patient, edit)
            _render_dicom(files)
            _render_footer(summary, exam_key, edit is not None)

    return st.session_state.pop(_EVENT_KEY, None)
