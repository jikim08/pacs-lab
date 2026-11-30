"""PACS 검사 등록 화면 (Figma 1440×960, key가 붙은 st.container + CSS 좌표).

흐름: DICOM 불러오기 → 파일마다 정보 읽기·확인 → 첫 확인 영상의 환자·장비를 위 칸에 채움 → 검사명 입력 → 검사 등록
저장: services.case.create_case(검사, 검사일 포함) + services.image.upload_original_image(영상)
      성공하면 화면을 비우고 검사 목록으로 이동(EVENT_NAVIGATE)하고, 결과는 검사 목록에서 알림으로 띄운다.
수정 모드: start_edit(edit_target_from_case(case, files)) 후 "수정 저장"을 누르면 EVENT_UPDATE (저장은 app.py)
권한: 등록 담당자만 연다 (사이드바 메뉴 + 화면 입구에서 layout.can_open 확인).

app.py는 render(current_user)를 호출하고, 돌려받은 RegisterEvent로 화면 이동·수정 저장을 처리한다.
- reset_state(): 다른 화면으로 갈 때 호출 (안 지우면 입력칸만 지워지고 불러온 파일이 남는다)
- 수정 중이면 layout.render(..., page="검사 수정")으로 상단 바 이름을 바꾼다 (is_editing()).
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime

import streamlit as st

from src.config import MAX_IMAGE_SIZE_MB
from src.exception import AppError
from src.ui.components import exam_list, layout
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

# 파일 상태 (저장 대상은 FILE_OK와 수정 화면의 FILE_SAVED)
FILE_OK = "확인 완료"
FILE_MISMATCH = "환자 불일치"  # 기준 환자와 환자번호가 다름
FILE_FAILED = "읽기 실패"  # DICOM 파일이 아니거나 손상됨
FILE_TOO_LARGE = "크기 초과"
FILE_UNSUPPORTED = "형식 미지원"  # 저장할 수 없는 영상 (여러 장·컬러·압축 등)
FILE_SAVED = "등록됨"  # 수정 화면의 기존 영상

# 상태 배지
BADGE_NEW = "새 검사 · 등록 전"  # 영상 없음
BADGE_DRAFT = "새 검사 · 작성 중"  # 입력이 남음
BADGE_CHECK = "영상 확인 필요"  # 문제 있는 영상이 있음
BADGE_READY = "등록 준비 완료"
BADGE_EDIT = "기존 검사 · 수정 중"
BADGE_EDIT_READY = "수정 준비 완료"

# ── 화면 이동 이벤트 (RegisterEvent.kind) ─────────────────────────────────────
EVENT_NAVIGATE = "navigate"  # 취소·등록 완료: target 화면으로 이동

EVENT_UPDATE = "update_case"  # 수정 저장 (draft 포함)
TARGET_CASE_LIST = SCREEN_CASE_LIST  # 검사 목록

# ── 안내 문구 ────────────────────────────────────────────────────────────────

MSG_NEED_REGISTRAR = "등록 담당자만 검사 등록 화면을 이용할 수 있습니다."
MSG_NEED_FILES = "DICOM 영상을 불러오세요."
MSG_FILES_TO_CHECK = "확인되지 않은 영상을 목록에서 빼 주세요."
MSG_NEED_PATIENT = "영상에서 환자 정보(이름·환자번호·성별·나이)와 검사 장비를 모두 읽지 못했습니다."
MSG_NEED_EXAM_NAME = "검사명을 입력하세요."
MSG_DUPLICATE_FILE = "이미 추가한 파일은 제외했습니다: {names}"
MSG_REGISTERED = "검사를 등록했습니다."
MSG_UPLOAD_PARTIAL = "검사는 등록했지만 영상 {count}개를 저장하지 못했습니다: {names}"
MSG_REGISTER_FAILED = "검사를 등록하지 못했습니다."
MSG_NO_CHANGES = "바뀐 내용이 없습니다. 검사명이나 영상을 수정해 주세요."

# ── 세션 상태 키 (_STATE_PREFIX로 시작하는 키는 reset_state가 지움) ──────────────

_STATE_PREFIX = "_pacs_reg_"
_FILES_KEY = "_pacs_reg_files"  # 불러온 파일 (DicomFile 튜플)
_FORM_VERSION_KEY = "_pacs_reg_form_version"  # 입력칸 초기화용 번호
_UPLOAD_VERSION_KEY = "_pacs_reg_upload_version"  # 파일 선택칸 초기화용 번호
_NEXT_FILE_ID_KEY = "_pacs_reg_next_file_id"  # 파일마다 붙이는 번호
_SUBMIT_USER_KEY = "_pacs_reg_submit_user"  # 화면을 그린 사용자
_EVENT_KEY = "_pacs_reg_event"
_NOTICE_KEY = "_pacs_reg_notice"
_EDIT_KEY = "_pacs_reg_edit"  # 수정할 검사 (EditTarget)


# ── 데이터 형식 ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class DicomFile:
    """불러온 DICOM 파일 하나와 읽은 정보."""

    file_id: int
    file_name: str
    data: bytes
    status: str  # FILE_* 중 하나
    series: str = ""  # 시리즈 설명(SeriesDescription) 또는 "Series 번호"
    modality: str = ""  # 검사 장비(Modality): CT, MR, CR, US ...
    study_date: date | None = None  # 검사일(StudyDate)
    image_count: int | None = None  # 영상 수(NumberOfFrames, 없으면 1)
    patient_name: str = ""
    patient_id: str = ""  # 환자번호(PatientID)
    patient_sex: str = ""  # "남" / "여" / ""
    patient_age: int | None = None
    saved_file_id: str = ""  # 수정 화면의 기존 영상 files 문서 ID


@dataclass(frozen=True)
class EditTarget:
    """수정할 기존 검사 (start_edit에 넘김)."""

    case_id: str
    patient_name: str
    patient_id: str
    patient_sex: str
    patient_age: int | None
    exam_name: str
    modality: str
    exam_date: date | None
    department_id: str
    files: tuple[DicomFile, ...]  # 기존 영상 (FILE_SAVED)


@dataclass(frozen=True)
class CaseDraft:
    """검사 등록·수정 저장 버튼을 눌렀을 때 저장할 내용(수정이면 case_id가 들어 있음).

    services.case.create_case 인자는 case_create_args()로 만듭니다.
    """

    patient_name: str
    patient_id: str  # DICOM 환자번호 (Firestore patients에 있어야 등록됨)
    patient_sex: str
    patient_age: int
    exam_name: str  # create_case의 exam_info
    modality: str  # create_case의 exam_type
    exam_date: date | None  # DICOM 검사일 (create_case의 exam_at)
    files: tuple[DicomFile, ...]
    department_id: str = ""  # 등록 담당자의 소속 진료과
    created_by: str = ""  # 등록(수정)한 사용자 UID
    case_id: str = ""  # 수정할 검사 ID (새 등록이면 "")
    removed_file_ids: tuple[str, ...] = ()  # 수정 화면에서 뺀 기존 영상

    @property
    def new_files(self) -> tuple[DicomFile, ...]:
        """새로 저장할 영상 (FILE_OK)."""
        return tuple(item for item in self.files if item.status == FILE_OK)

    def case_create_args(self) -> dict[str, object]:
        """services.case.create_case(**args) 인자 (영상 저장은 따로)."""
        return {
            "patient_id": self.patient_id,
            "department_id": self.department_id,
            "exam_type": self.modality,
            "exam_info": self.exam_name,
            "created_by": self.created_by,
            "exam_at": self.exam_date,
        }


@dataclass(frozen=True)
class RegisterEvent:
    """render가 돌려주는 화면 이동·수정 저장 요청."""

    kind: str  # EVENT_NAVIGATE(취소 버튼·등록 완료) | EVENT_UPDATE(수정 저장)
    target: str | None = None  # EVENT_NAVIGATE일 때
    draft: CaseDraft | None = None  # EVENT_UPDATE일 때


@dataclass(frozen=True)
class FormSummary:
    """화면 상태: 채울 환자 정보, 버튼 상태, 배지."""

    patient: DicomFile | None  # 위 칸에 채울 환자 (첫 확인 영상 또는 기존 검사)
    ok_count: int
    problem_count: int
    can_submit: bool
    block_reason: str | None
    badge: str


# ── DICOM 읽기 ───────────────────────────────────────────────────────────────

_SEX_LABELS = {"M": "남", "F": "여"}


def read_dicom(file_name: str, data: bytes, file_id: int = 0) -> DicomFile:
    """DICOM 정보(환자·장비·검사일·시리즈·영상 수)를 읽고 저장할 수 있는 영상인지 확인한다 (decode_image)."""
    import pydicom

    from src.processing.image_io import decode_image

    if len(data) > MAX_DICOM_FILE_MB * 1024 * 1024:
        return DicomFile(file_id, file_name, data, FILE_TOO_LARGE)
    try:
        ds = pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True)
    except Exception:
        _logger.info("DICOM 파일을 읽지 못했습니다: %s", file_name, exc_info=True)
        return DicomFile(file_id, file_name, data, FILE_FAILED)
    try:
        decode_image(data)
    except AppError:
        _logger.info("저장할 수 없는 DICOM 영상입니다: %s", file_name, exc_info=True)
        return DicomFile(file_id, file_name, data, FILE_UNSUPPORTED)

    study_date = _dicom_date(ds.get("StudyDate"))
    series = _clean(ds.get("SeriesDescription"))
    if not series and _clean(ds.get("SeriesNumber")):
        series = f"Series {_clean(ds.get('SeriesNumber'))}"
    return DicomFile(
        file_id=file_id,
        file_name=file_name,
        data=data,
        status=FILE_OK,
        series=series,
        modality=_clean(ds.get("Modality")).upper(),
        study_date=study_date,
        image_count=_positive_int(ds.get("NumberOfFrames")) or 1,
        patient_name=_clean(ds.get("PatientName")).replace("^", " ").strip(),
        patient_id=_clean(ds.get("PatientID")),
        patient_sex=_SEX_LABELS.get(_clean(ds.get("PatientSex")).upper(), ""),
        patient_age=_dicom_age(ds.get("PatientAge"), ds.get("PatientBirthDate"), study_date),
    )


def _positive_int(value: object) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _dicom_date(value: object) -> date | None:
    """DICOM 날짜("YYYYMMDD") → date."""
    try:
        return datetime.strptime(_clean(value)[:8], "%Y%m%d").date()
    except ValueError:
        return None


def _dicom_age(age: object, birth_date: object, study_date: date | None) -> int | None:
    """PatientAge(예: "058Y", 단위 없는 "51"은 년), 없으면 생년월일로 검사일 기준 만 나이."""
    match = re.fullmatch(r"(\d{1,3})([DWMY]?)", _clean(age).upper())
    if match:
        number, unit = int(match.group(1)), match.group(2) or "Y"
        return number if unit == "Y" else 0
    born = _dicom_date(birth_date)
    if born is None:
        return None
    base = study_date or _today()
    years = base.year - born.year - ((base.month, base.day) < (born.month, born.day))
    return years if years >= 0 else None


def check_same_patient(files: tuple[DicomFile, ...], reference_id: str | None = None) -> tuple[DicomFile, ...]:
    """기준 환자(reference_id 또는 첫 확인 영상)와 환자번호가 다르면 "환자 불일치"로 표시한다."""
    checked = []
    for item in files:
        if item.status in (FILE_OK, FILE_MISMATCH):
            if reference_id is None:
                reference_id = item.patient_id
            item = _with_status(item, FILE_OK if item.patient_id == reference_id else FILE_MISMATCH)
        checked.append(item)
    return tuple(checked)


def _with_status(item: DicomFile, status: str) -> DicomFile:
    return item if item.status == status else replace(item, status=status)


# ── 화면 상태 계산 ───────────────────────────────────────────────────────────

def summarize(files: tuple[DicomFile, ...], exam_name: str, edit: EditTarget | None = None) -> FormSummary:
    """채울 환자 정보, 검사 등록 버튼 상태, 배지를 정한다 (수정 화면은 _summarize_edit)."""
    if edit is not None:
        return _summarize_edit(files, exam_name, edit)
    ok_files = [item for item in files if item.status == FILE_OK]
    patient = ok_files[0] if ok_files else None
    problem_count = len(files) - len(ok_files)

    if not ok_files:
        reason = MSG_FILES_TO_CHECK if problem_count else MSG_NEED_FILES
    elif problem_count:
        reason = MSG_FILES_TO_CHECK
    elif not (patient.patient_name and patient.patient_id and patient.patient_sex
              and patient.patient_age is not None and patient.modality):
        reason = MSG_NEED_PATIENT
    elif not exam_name.strip():
        reason = MSG_NEED_EXAM_NAME
    else:
        reason = None

    if not files:
        badge = BADGE_NEW
    elif problem_count:
        badge = BADGE_CHECK
    elif reason is None:
        badge = BADGE_READY
    else:
        badge = BADGE_DRAFT
    return FormSummary(patient, len(ok_files), problem_count, reason is None, reason, badge)


def _edit_patient(edit: EditTarget) -> DicomFile:
    """수정 화면 위 칸에 채울 기존 검사 값."""
    return DicomFile(
        file_id=0, file_name="", data=b"", status=FILE_SAVED, modality=edit.modality, study_date=edit.exam_date,
        patient_name=edit.patient_name, patient_id=edit.patient_id, patient_sex=edit.patient_sex,
        patient_age=edit.patient_age,
    )


def _saved_ids(files: tuple[DicomFile, ...]) -> set[str]:
    return {item.saved_file_id for item in files if item.status == FILE_SAVED}


def _summarize_edit(files: tuple[DicomFile, ...], exam_name: str, edit: EditTarget) -> FormSummary:
    """수정 화면: 기존 검사 값을 쓰고, 검사명이나 영상이 바뀌었을 때만 수정 저장 가능."""
    usable = [item for item in files if item.status in (FILE_OK, FILE_SAVED)]
    problem_count = len(files) - len(usable)
    changed = (
        exam_name.strip() != edit.exam_name.strip()
        or _saved_ids(files) != _saved_ids(edit.files)
        or any(item.status == FILE_OK for item in files)
    )
    if problem_count:
        reason = MSG_FILES_TO_CHECK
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
    return FormSummary(_edit_patient(edit), len(usable), problem_count, reason is None, reason, badge)


def build_draft(
    user: CurrentUser, files: tuple[DicomFile, ...], exam_name: str, edit: EditTarget | None = None,
) -> CaseDraft:
    """등록(수정)할 내용을 만든다 (can_submit일 때 호출). 수정이면 기존 검사 값 + 남긴 영상 + 뺀 영상."""
    if edit is not None:
        kept = tuple(item for item in files if item.status in (FILE_OK, FILE_SAVED))
        return CaseDraft(
            patient_name=edit.patient_name,
            patient_id=edit.patient_id,
            patient_sex=edit.patient_sex,
            patient_age=edit.patient_age,
            exam_name=exam_name.strip(),
            modality=edit.modality,
            exam_date=edit.exam_date,
            files=kept,
            department_id=edit.department_id,
            created_by=user.uid,
            case_id=edit.case_id,
            removed_file_ids=tuple(sorted(_saved_ids(edit.files) - _saved_ids(kept))),
        )
    ok_files = tuple(item for item in files if item.status == FILE_OK)
    patient = ok_files[0]
    return CaseDraft(
        patient_name=patient.patient_name,
        patient_id=patient.patient_id,
        patient_sex=patient.patient_sex,
        patient_age=patient.patient_age,
        exam_name=exam_name.strip(),
        modality=patient.modality,
        exam_date=patient.study_date,
        files=ok_files,
        department_id=user.department_id,
        created_by=user.uid,
    )


def reset_state() -> None:
    """이 화면의 세션 값(검사명, 불러온 파일 등)을 지운다."""
    for key in [k for k in st.session_state.keys() if str(k).startswith(_STATE_PREFIX)]:
        del st.session_state[key]


def _files() -> tuple[DicomFile, ...]:
    return st.session_state.get(_FILES_KEY, ())


def _editing() -> EditTarget | None:
    return st.session_state.get(_EDIT_KEY)


def _patient_reference() -> str | None:
    """환자 일치 확인 기준 (수정 화면이면 기존 검사의 환자번호)."""
    edit = _editing()
    return edit.patient_id if edit else None


# ── 검사 수정 시작 (app.py에서 호출) ─────────────────────────────────────────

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


def edit_target_from_case(case: Mapping[str, object], files: Iterable[Mapping[str, object]] = ()) -> EditTarget:
    """get_case_detail 결과(case)와 원본 영상 목록(files)으로 EditTarget을 만든다. case_id가 없으면 ValueError."""
    case_id = _clean(case.get("case_id"))
    if not case_id:
        raise ValueError("수정할 검사의 case_id가 없습니다.")
    patient = case.get("patient") or {}
    modality = _clean(case.get("exam_type")).upper()
    exam_date = _to_date(case.get("exam_at"))
    name, patient_id = _clean(patient.get("name")), _clean(case.get("patient_id"))
    sex = _SEX_FROM_BACKEND.get(_clean(patient.get("sex")).upper(), "")
    age = _age_from_birth(patient.get("birth_date"))
    saved = tuple(
        DicomFile(
            file_id=index,
            file_name=_clean(info.get("original_name")) or _clean(info.get("file_id")),
            data=b"",
            status=FILE_SAVED,
            modality=modality,
            study_date=exam_date,
            patient_name=name,
            patient_id=patient_id,
            patient_sex=sex,
            patient_age=age,
            saved_file_id=_clean(info.get("file_id")),
        )
        for index, info in enumerate(files, start=1)
    )
    return EditTarget(
        case_id=case_id, patient_name=name, patient_id=patient_id, patient_sex=sex, patient_age=age,
        exam_name=_clean(case.get("exam_info")), modality=modality, exam_date=exam_date,
        department_id=_clean(case.get("department_id")), files=saved,
    )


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
[class*="st-key-pacs_reg_field_"] {
  position:absolute !important;
}
/* 절대 좌표 글자 칸: 내용 너비, 한 줄 */
[class*="st-key-pacs_reg_badge_"], .st-key-pacs_reg_info_title, .st-key-pacs_reg_required, .st-key-pacs_reg_help,
.st-key-pacs_reg_dicom_title, .st-key-pacs_reg_count, .st-key-pacs_reg_dicom_sub,
[class*="st-key-pacs_reg_th_"], [class*="st-key-pacs_reg_cfile_"], [class*="st-key-pacs_reg_cseries_"],
[class*="st-key-pacs_reg_cmod_"], [class*="st-key-pacs_reg_cdate_"], [class*="st-key-pacs_reg_ccount_"],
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
.st-key-pacs_reg_field_name { left:calc(159 * var(--u)); top:calc(77 * var(--u)); width:calc(203 * var(--u)) !important; }
.st-key-pacs_reg_field_pid { left:calc(389 * var(--u)); top:calc(77 * var(--u)); width:calc(272 * var(--u)) !important; }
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
/* 검사명 입력칸(직접 입력): 흰 배경 */
.st-key-pacs_reg_field_exam [data-testid="stTextInput"] { width:100% !important; }
.st-key-pacs_reg_field_exam [data-testid="stTextInputRootElement"] {
  height:calc(40 * var(--u)) !important; min-height:0 !important;
  background:#fff !important; border:1px solid #dee3e9 !important; border-radius:calc(7 * var(--u)) !important; box-shadow:none !important;
}
.st-key-pacs_reg_field_exam [data-testid="stTextInputRootElement"]:focus-within { border-color:#3266c3 !important; }
.st-key-pacs_reg_field_exam [data-testid="stTextInputRootElement"] > div,
.st-key-pacs_reg_field_exam [data-baseweb="base-input"] { background:transparent !important; }
.st-key-pacs_reg_field_exam input {
  height:100% !important; padding:0 calc(11 * var(--u)) !important; background:transparent !important;
  color:#1d1d1d !important; -webkit-text-fill-color:#1d1d1d; caret-color:#1d1d1d;
  font-family:inherit !important; font-size:calc(13 * var(--u)) !important;
}
.st-key-pacs_reg_field_exam input::placeholder { color:#74808f !important; -webkit-text-fill-color:#74808f; opacity:1; }
.st-key-pacs_reg_field_exam input:disabled { cursor:not-allowed; }
.st-key-pacs_reg_field_exam [data-testid="stTextInputRootElement"]:has(input:disabled) { background:#f4f6f9 !important; }
.st-key-pacs_reg_field_exam [data-testid="InputInstructions"] { display:none !important; }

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
.st-key-pacs_reg_th_file, [class*="st-key-pacs_reg_cfile_"], [class*="st-key-pacs_reg_cseries_"] { left:calc(24 * var(--u)); }
.st-key-pacs_reg_th_mod, [class*="st-key-pacs_reg_cmod_"] { left:43.59%; }
.st-key-pacs_reg_th_date, [class*="st-key-pacs_reg_cdate_"] { left:56.41%; }
.st-key-pacs_reg_th_count, [class*="st-key-pacs_reg_ccount_"] { left:72.65%; }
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
  top:calc(8 * var(--u)); right:58%; overflow:hidden;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:500; color:#1d1d1d;
}
[class*="st-key-pacs_reg_cseries_"] {
  top:calc(27 * var(--u)); right:58%; overflow:hidden; font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#626c79;
}
:is([class*="st-key-pacs_reg_cfile_"], [class*="st-key-pacs_reg_cseries_"])
  :is([data-testid="stElementContainer"], [data-testid="stMarkdown"], [data-testid="stMarkdownContainer"], p) {
  width:100% !important; overflow:hidden; text-overflow:ellipsis;
}
[class*="st-key-pacs_reg_cmod_"], [class*="st-key-pacs_reg_cdate_"], [class*="st-key-pacs_reg_ccount_"] {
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
)


# ── 이벤트 처리 (버튼 콜백) ──────────────────────────────────────────────────

def _emit(kind: str, target: str | None = None, draft: CaseDraft | None = None) -> None:
    st.session_state[_EVENT_KEY] = RegisterEvent(kind=kind, target=target, draft=draft)


def _form_key(name: str) -> str:
    # 입력칸을 비우려고 key에 번호를 붙인다
    return f"_pacs_reg_{name}_{st.session_state.get(_FORM_VERSION_KEY, 0)}"


def _upload_key() -> str:
    return f"_pacs_reg_upload_{st.session_state.get(_UPLOAD_VERSION_KEY, 0)}"


def _on_upload() -> None:
    """고른 파일을 목록에 더하고 파일 선택칸은 비운다."""
    state = st.session_state
    picked = state.get(_upload_key()) or []
    current = list(_files())
    known = {(item.file_name, len(item.data)) for item in current}
    duplicates = []
    for uploaded in picked:
        data = uploaded.getvalue()
        if (uploaded.name, len(data)) in known:
            duplicates.append(uploaded.name)
            continue
        known.add((uploaded.name, len(data)))
        file_id = state.get(_NEXT_FILE_ID_KEY, 1)
        state[_NEXT_FILE_ID_KEY] = file_id + 1
        current.append(read_dicom(uploaded.name, data, file_id))
    state[_FILES_KEY] = check_same_patient(tuple(current), _patient_reference())
    state[_UPLOAD_VERSION_KEY] = state.get(_UPLOAD_VERSION_KEY, 0) + 1
    if duplicates:
        state[_NOTICE_KEY] = MSG_DUPLICATE_FILE.format(names=", ".join(duplicates))


def _remove_file(file_id: int) -> None:
    st.session_state[_FILES_KEY] = check_same_patient(tuple(f for f in _files() if f.file_id != file_id), _patient_reference())


def _on_cancel() -> None:
    """취소: 입력을 지우고 검사 목록으로."""
    reset_state()
    _emit(EVENT_NAVIGATE, TARGET_CASE_LIST)


def _on_submit(exam_key: str) -> None:
    """검사 등록: 저장하고 검사 목록으로 이동. 수정 저장: EVENT_UPDATE를 app.py로 보냄."""
    files = _files()
    exam_name = str(st.session_state.get(exam_key) or "")
    # 누른 시점의 값으로 한 번 더 확인
    user = st.session_state.get(_SUBMIT_USER_KEY)
    edit = _editing()
    if user is None or not summarize(files, exam_name, edit).can_submit:
        return
    draft = build_draft(user, files, exam_name, edit)
    if edit:
        _emit(EVENT_UPDATE, draft=draft)
        return
    try:
        failed = register_case(user, draft)
    except (AppError, PermissionError) as error:
        st.session_state[_NOTICE_KEY] = str(error) or MSG_REGISTER_FAILED  # 화면은 그대로 두고 다시 시도
        return
    except Exception:
        _logger.exception("검사 등록 실패")
        st.session_state[_NOTICE_KEY] = MSG_REGISTER_FAILED
        return
    exam_list.refresh_exams()
    reset_state()
    message = MSG_UPLOAD_PARTIAL.format(count=len(failed), names=", ".join(failed)) if failed else MSG_REGISTERED
    layout.notify(message, TARGET_CASE_LIST)  # 검사 목록이 열릴 때 띄움
    _emit(EVENT_NAVIGATE, TARGET_CASE_LIST)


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
            "등록된 검사 정보를 확인하고 수정하세요." if editing else "환자 정보를 확인하고 DICOM 영상을 등록하세요.",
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


def _render_info(patient: DicomFile | None, editing: bool = False) -> str:
    """환자 및 검사 정보 카드. 검사명 입력칸의 key를 돌려준다."""
    exam_key = _form_key("exam_name")
    with st.container(key="pacs_reg_info"):
        _text("pacs_reg_info_title", "환자 및 검사 정보")
        _text("pacs_reg_required", "* 필수 항목")
        auto = "영상에서 자동 입력"
        age = f"{patient.patient_age} 세" if patient and patient.patient_age is not None else ""
        _render_value_field("name", "환자 이름 *", patient.patient_name if patient else "", auto)
        _render_value_field("pid", "환자번호 *", patient.patient_id if patient else "", auto)
        _render_value_field("sex", "성별 *", patient.patient_sex if patient else "", "—")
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
        _render_value_field("modality", "검사 장비 *", patient.modality if patient else "", auto)
        _text(
            "pacs_reg_help",
            "등록된 검사의 환자 정보입니다. 검사명을 고치거나 같은 환자의 영상을 추가·삭제할 수 있습니다."
            if editing else
            "DICOM을 불러오면 환자 정보와 검사 장비가 자동으로 채워집니다. 등록 전 환자번호를 확인해 주세요.",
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
        _text(f"pacs_reg_cseries_{n}", item.series or "-")
        _text(f"pacs_reg_cmod_{n}", item.modality or "-")
        _text(f"pacs_reg_cdate_{n}", f"{item.study_date:%Y.%m.%d}" if item.study_date else "-")
        _text(f"pacs_reg_ccount_{n}", item.image_count if item.image_count is not None else "-")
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
        _text("pacs_reg_dicom_sub", "동일 환자의 영상을 불러온 후 검사 정보를 확인하세요.")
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
            for name, label in (
                ("file", "파일명 / 시리즈"), ("mod", "검사 장비"), ("date", "검사일"), ("count", "영상 수"), ("status", "상태"),
            ):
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
                    "지원 형식: DICOM (.dcm)  ·  등록 전 영상의 환자 정보가 일치하는지 확인해 주세요.",
                    align="center",
                )
            return
        with st.container(key="pacs_reg_rows"):
            for item in files:
                _render_file_row(item)


def _render_footer(user: CurrentUser, summary: FormSummary, exam_key: str, editing: bool = False) -> None:
    st.session_state[_SUBMIT_USER_KEY] = user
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

    st.html(_STYLE)

    notice = st.session_state.pop(_NOTICE_KEY, None)
    if notice:
        st.toast(notice)

    files = _files()
    exam_name = str(st.session_state.get(_form_key("exam_name")) or "")
    edit = _editing()
    editing = edit is not None
    summary = summarize(files, exam_name, edit)

    with st.container(key="pacs_reg_stage"):
        with st.container(key="pacs_reg_main"):
            _render_title(summary, editing)
            exam_key = _render_info(summary.patient, editing)
            _render_dicom(files)
            _render_footer(user, summary, exam_key, editing)

    return st.session_state.pop(_EVENT_KEY, None)
