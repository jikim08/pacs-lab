"""PACS 검사 목록 화면 (Figma 1440×960, key가 붙은 st.container + CSS 좌표).

구성: 상태 카드, 검색 조건(환자·등록일·검사 장비·상태), 검사 표, 검사 상세 패널, 수정 확인창
데이터: components.exam_list (검사 전체 = 상태 카드, 검색 결과 = 표)
권한: 수정 버튼은 등록 담당자에게만 보이고, 본인이 등록한 미배정 검사에서만 누를 수 있다.
검색 조건: 처음에는 모든 역할이 등록일 전체 기간(모든 검사)으로 열린다. 달력에서 전체 기간을 다시 고를 수 있다.
내 담당 탭: 검토 담당자에게만 표 위에 [전체 | 내 담당] 탭이 보이고(처음에는 내 담당), 자신에게 배정된 검사만 나온다.
  검색 조건은 두 탭에 함께 적용된다.

app.py는 render(current_user)를 호출하고, 돌려받은 ExamListEvent로 화면을 옮긴다.
- EVENT_OPEN_VIEWER(case_id): 영상 뷰어 / EVENT_EDIT(case_id): 검사 등록 화면의 수정 모드
- reset_state(): 이 화면의 세션 값과 검사 목록 캐시를 지운다.
사이드바·상단 바·로그아웃은 components.layout이 맡는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import streamlit as st

from src.ui.components import exam_list
from src.ui.components.exam_list import (
    ALL,
    MODALITY_OPTIONS,
    MSG_LOAD_FAILED,
    STATUS_ASSIGNED,
    STATUS_DONE,
    STATUS_OPTIONS,
    STATUS_REVIEWING,
    STATUS_UNASSIGNED,
    ExamRecord,
    SearchFilter,
    default_filter,
)
from src.ui.components.exam_list import patient_meta as _patient_meta
from src.ui.components.user import ROLE_REGISTRAR, ROLE_REVIEWER, CurrentUser
from src.ui.components.widgets import (
    ALL_DATES_LABEL,
    CALENDAR_PRESETS,
    ICON_CALENDAR,
    ICON_CLOSE,
    ICON_MONTH_NEXT,
    ICON_MONTH_PREV,
    ICON_SEARCH_BUTTON,
    ICON_SEARCH_FIELD,
    KST,
    STROKE,
    WEEKDAY_LABELS,
)
from src.ui.components.widgets import calendar_weeks as _calendar_weeks
from src.ui.components.widgets import css_icon as _css_icon
from src.ui.components.widgets import md as _md
from src.ui.components.widgets import month_start as _month_start
from src.ui.components.widgets import period_text as _period_text
from src.ui.components.widgets import preset_range as _preset_range
from src.ui.components.widgets import shift_month as _shift_month
from src.ui.components.widgets import svg as _svg
from src.ui.components.widgets import text as _text
from src.ui.components.widgets import today as _today

# ── 업무 규칙 ────────────────────────────────────────────────────────────────

# 수정할 수 있는 상태 (미배정만)
EDITABLE_STATUSES = frozenset({STATUS_UNASSIGNED})

# ── 화면 이동 이벤트 (ExamListEvent.kind) ─────────────────────────────────────

EVENT_OPEN_VIEWER = "open_viewer"  # 영상 뷰어 버튼 (case_id 포함)
EVENT_EDIT = "edit"  # 수정 확인창의 수정 버튼 (case_id 포함)

# ── 안내 문구 ────────────────────────────────────────────────────────────────

MSG_NO_RESULT = "조건에 맞는 검사가 없습니다. 검색 조건을 변경해 보세요."
MSG_NO_SELECTION = "목록에서 검사를 선택하면 상세 정보가 표시됩니다."
MSG_EDIT_NOT_ALLOWED = "본인이 등록한 미배정 검사만 수정할 수 있습니다."  # 다른 사람이 등록한 검사 (버튼은 숨김)
# 본인이 등록한 검사지만 미배정이 아닐 때 (수정 버튼은 꺼진 채로 보이고, 이 안내가 뜸)
MSG_EDIT_BLOCKED_BY_STATUS = {
    STATUS_ASSIGNED: "검토 담당자가 배정되어 지금은 수정할 수 없습니다.",
    STATUS_REVIEWING: "검토가 진행 중이라 지금은 수정할 수 없습니다.",
    STATUS_DONE: "검토가 끝난 검사는 수정할 수 없습니다.",
}
MSG_EDIT_NOT_NOW = "지금은 수정할 수 없습니다."  # 위에 없는 상태
MSG_INVALID_DATES = "등록일 시작일이 종료일보다 늦을 수 없습니다."  # 안전장치 (달력이 기간을 정렬함)
MSG_NO_MINE = "배정된 검사가 없습니다."
_ALL_DATES = "all"  # 등록일 칸에 전체 기간을 적용했을 때의 값

# ── 탭 (검토 담당자만) ───────────────────────────────────────────────────────

TAB_ALL = "all"
TAB_MINE = "mine"
TAB_LABELS = {TAB_ALL: "전체", TAB_MINE: "내 담당"}

# ── 세션 상태 키 (_STATE_PREFIX로 시작하는 키는 reset_state가 지움) ──────────────

_STATE_PREFIX = "_pacs_list_"
_APPLIED_FILTER_KEY = "_pacs_list_applied_filter"  # 검색 버튼으로 적용한 조건
_FILTER_VERSION_KEY = "_pacs_list_filter_version"  # 검색 후 입력칸 초기화용
_SELECTED_KEY = "_pacs_list_selected_case"  # 선택한 case_id
_EVENT_KEY = "_pacs_list_event"
_NOTICE_KEY = "_pacs_list_notice"
# 등록일 달력: 열림, 고르는 중인 기간, 보이는 달
_CAL_OPEN_KEY = "_pacs_list_cal_open"
_CAL_DRAFT_KEY = "_pacs_list_cal_draft"
_CAL_MONTH_KEY = "_pacs_list_cal_month"

_CONFIRM_KEY = "_pacs_list_confirm"  # 수정 확인창: ("edit", case_id)
_TAB_KEY = "_pacs_list_tab"  # 고른 탭 (검토 담당자만)

# 확인창 문구: 제목, 안내 두 줄, 확인 버튼 글자
CONFIRM_TEXTS = {
    "edit": (
        "수정하시겠습니까?",
        ("선택한 환자의 검사 정보를 수정합니다.", "환자와 검사 정보를 확인한 후 진행해 주세요."),
        "수정",
    ),
}


# ── 데이터 형식 ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ExamListEvent:
    """render가 돌려주는 화면 이동 요청."""

    kind: str  # EVENT_OPEN_VIEWER | EVENT_EDIT
    case_id: str | None = None


def reset_state() -> None:
    """이 화면의 세션 값과 검사 목록 캐시를 지운다."""
    for key in [k for k in st.session_state.keys() if str(k).startswith(_STATE_PREFIX)]:
        del st.session_state[key]
    exam_list.refresh_exams()


# ── 권한 (수정 버튼) ─────────────────────────────────────────────────────────

def is_registrar(user: CurrentUser) -> bool:
    return user.role == ROLE_REGISTRAR


def is_reviewer(user: CurrentUser) -> bool:
    """검토 담당자면 [전체 | 내 담당] 탭을 보여 준다."""
    return user.role == ROLE_REVIEWER


def is_own_exam(user: CurrentUser, exam: ExamRecord) -> bool:
    """등록 담당자 본인이 등록한 검사인지 (수정 버튼은 이때만 보인다)."""
    return is_registrar(user) and exam.created_by == user.uid


def edit_block_reason(user: CurrentUser, exam: ExamRecord) -> str | None:
    """수정할 수 없는 이유 (수정할 수 있으면 None). 본인 검사면 상태별 안내, 아니면 MSG_EDIT_NOT_ALLOWED."""
    if not is_own_exam(user, exam):
        return MSG_EDIT_NOT_ALLOWED
    if exam.status in EDITABLE_STATUSES:
        return None
    return MSG_EDIT_BLOCKED_BY_STATUS.get(exam.status, MSG_EDIT_NOT_NOW)


def can_edit(user: CurrentUser, exam: ExamRecord) -> bool:
    """등록 담당자 + 본인이 등록 + 미배정일 때만 수정 가능."""
    return edit_block_reason(user, exam) is None


# ── 아이콘 (이 화면 전용, 공통 아이콘은 components.widgets) ───────────────────

_ICON_CHEVRON_DOWN = _svg(18, 18, f'<path d="M5.25 7.5L9 11.25L12.75 7.5" stroke-width="1.6" {STROKE} stroke="#555555"/>')
_ICON_CHECK = _svg(20, 20, f'<path d="M4.16667 10L8.33333 14.1667L15.8333 5.83333" stroke-width="1.41667" {STROKE} stroke="#626262"/>')


# ── 화면 배치 CSS (--u = 화면 높이 / 960, 좌표는 Figma 값) ────────────────────

_STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700&display=swap');

html, body, .stApp, .stMain { background:#f6f6f6 !important; }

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

.st-key-pacs_list_stage {
  --u:calc(100vh / 960);
  position:fixed !important; inset:0; z-index:1; overflow:hidden;
  background:#f6f6f6; color:#222; font-family:'Noto Sans KR', sans-serif; font-weight:400;
}
.st-key-pacs_list_stage * { box-sizing:border-box; }

/* Streamlit 기본 간격·여백·글꼴 제거 */
.st-key-pacs_list_stage [data-testid="stVerticalBlock"],
.st-key-pacs_list_stage [data-testid="stHorizontalBlock"] { gap:0 !important; }
.st-key-pacs_list_stage [data-testid="stElementContainer"] { margin:0 !important; }
.st-key-pacs_list_stage [data-testid="stMarkdown"],
.st-key-pacs_list_stage [data-testid="stMarkdownContainer"],
.st-key-pacs_list_stage [data-testid="stHeading"],
.st-key-pacs_list_stage [data-testid="stHeadingWithActionElements"],
.st-key-pacs_list_stage [data-testid="stMarkdownContainer"] p,
.st-key-pacs_list_stage h1, .st-key-pacs_list_stage h2, .st-key-pacs_list_stage h3 {
  margin:0 !important; padding:0 !important; font-family:inherit; font-size:inherit;
  font-weight:inherit; line-height:inherit; letter-spacing:normal; color:inherit; white-space:inherit;
}
.st-key-pacs_list_stage [data-testid="stHeaderActionElements"] { display:none !important; }
.st-key-pacs_list_stage button { font-family:inherit !important; }
.st-key-pacs_list_stage [data-testid="stButtonShortcut"], .st-key-pacs_list_stage kbd { display:none !important; }

/* 절대 좌표로 배치하는 블록 */
.st-key-pacs_list_main, .st-key-pacs_list_title,
.st-key-pacs_list_stats, .st-key-pacs_list_filters, .st-key-pacs_list_count,
.st-key-pacs_list_table, .st-key-pacs_list_detail, .st-key-pacs_list_edit, .st-key-pacs_list_viewer {
  position:absolute !important;
}
/* 절대 좌표 글자 칸: 내용 너비, 한 줄 */
[class*="st-key-pacs_list_stat_label_"], [class*="st-key-pacs_list_stat_value_"], [class*="st-key-pacs_list_stat_note_"],
[class*="st-key-pacs_list_th_"], [class*="st-key-pacs_list_cname_"], [class*="st-key-pacs_list_cmeta_"],
[class*="st-key-pacs_list_cpid_"], [class*="st-key-pacs_list_ccid_"], [class*="st-key-pacs_list_cmod_"], [class*="st-key-pacs_list_cexam_"],
[class*="st-key-pacs_list_ctime_"], [class*="st-key-pacs_list_cbadge_"],
.st-key-pacs_list_dtitle, .st-key-pacs_list_dname, [class*="st-key-pacs_list_dbadge_"], .st-key-pacs_list_dmeta,
[class*="st-key-pacs_list_dlabel_"], [class*="st-key-pacs_list_dvalue_"], .st-key-pacs_list_dempty {
  position:absolute !important; width:auto !important; white-space:nowrap;
}
/* 넘치면 말줄임(…)으로 자르는 글자 칸 */
[class*="st-key-pacs_list_cname_"], [class*="st-key-pacs_list_cmeta_"], [class*="st-key-pacs_list_cexam_"],
[class*="st-key-pacs_list_cpid_"], [class*="st-key-pacs_list_ccid_"], .st-key-pacs_list_dname,
[class*="st-key-pacs_list_dvalue_"] { overflow:hidden; }
:is([class*="st-key-pacs_list_cname_"], [class*="st-key-pacs_list_cmeta_"], [class*="st-key-pacs_list_cexam_"],
    [class*="st-key-pacs_list_cpid_"], [class*="st-key-pacs_list_ccid_"], .st-key-pacs_list_dname, [class*="st-key-pacs_list_dvalue_"])
  :is([data-testid="stElementContainer"], [data-testid="stMarkdown"], [data-testid="stMarkdownContainer"], p) {
  width:100% !important; max-width:100%; overflow:hidden; text-overflow:ellipsis;
}

/* ── 본문 (상단 바 아래, 사이드바 오른쪽) ── */
.st-key-pacs_list_main {
  left:calc(204 * var(--u)); right:0; top:calc(64 * var(--u)); bottom:0; width:auto !important;
}
.st-key-pacs_list_title { left:calc(32 * var(--u)); top:calc(25 * var(--u)); width:auto !important; white-space:nowrap; }
.st-key-pacs_list_title_text { font-size:calc(26 * var(--u)); line-height:calc(39 * var(--u)); font-weight:700; color:#1d1d1d; }
.st-key-pacs_list_subtitle { margin:calc(5 * var(--u)) 0 0 1px; font-size:calc(13 * var(--u)); line-height:calc(20 * var(--u)); color:#727272; }

/* 상태 카드 5개: 높이 88, 화면 폭 5등분 */
.st-key-pacs_list_stage .st-key-pacs_list_stats {
  left:calc(32 * var(--u)); right:calc(32 * var(--u)); top:calc(110 * var(--u)); width:auto !important;
  flex-wrap:nowrap !important; gap:calc(17.33 * var(--u)) !important;
}
.st-key-pacs_list_stats > div { flex:1 1 0 !important; width:auto !important; min-width:0 !important; }
[class*="st-key-pacs_list_stat_card_"] {
  position:relative; width:100% !important; height:calc(88 * var(--u)) !important; flex:0 0 auto !important;
  background:#fff; border:1px solid #e1e1e1;
  border-radius:calc(7 * var(--u)); overflow:hidden;
}
[class*="st-key-pacs_list_stat_card_accent_"]::before {
  content:''; position:absolute; left:-1px; top:calc(16 * var(--u)); width:3px; height:calc(54 * var(--u));
  border-radius:1px; background:#333;
}
.st-key-pacs_list_stat_card_accent_reviewing::before { background:#3266c3; }  /* 검토 중 카드는 파란 막대 */
[class*="st-key-pacs_list_stat_label_"] {
  left:calc(17 * var(--u)); top:calc(12 * var(--u)); font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:500; color:#626262;
}
[class*="st-key-pacs_list_stat_value_"] {
  left:calc(17 * var(--u)); top:calc(33 * var(--u)); font-size:calc(28 * var(--u)); line-height:calc(42 * var(--u)); font-weight:700; color:#222;
}
[class*="st-key-pacs_list_stat_note_"] {
  left:calc(107 * var(--u)); top:calc(53 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#777;
}

/* 검색 조건 줄: 라벨(11) + 입력칸(42), 칸 사이 16, 검색 버튼 앞 12 */
.st-key-pacs_list_stage .st-key-pacs_list_filters {
  left:calc(32 * var(--u)); right:calc(32 * var(--u)); top:calc(220 * var(--u)); width:auto !important;
  flex-wrap:nowrap !important; align-items:flex-end !important; gap:calc(16 * var(--u)) !important;
}
.st-key-pacs_list_filters > div { flex:0 0 auto !important; width:auto !important; min-width:0 !important; }
.st-key-pacs_list_filters > div:has(> .st-key-pacs_list_field_query) { flex:1 1 auto !important; }
[class*="st-key-pacs_list_field_"] { gap:0 !important; }
.st-key-pacs_list_field_query { width:100% !important; min-width:calc(200 * var(--u)) !important; }
.st-key-pacs_list_field_dates { width:calc(280 * var(--u)) !important; }
.st-key-pacs_list_field_modality { width:calc(202 * var(--u)) !important; }
.st-key-pacs_list_field_status { width:calc(182 * var(--u)) !important; }
.st-key-pacs_list_field_search { width:calc(68 * var(--u)) !important; }
.st-key-pacs_list_filters > div:has(> .st-key-pacs_list_field_search) { margin-left:calc(-4 * var(--u)) !important; }
[class*="st-key-pacs_list_label_"] {
  margin-bottom:calc(5 * var(--u)); white-space:nowrap;
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); font-weight:500; color:#666;
}
[class*="st-key-pacs_list_field_"] [data-testid="stTextInput"],
[class*="st-key-pacs_list_field_"] [data-testid="stDateInput"],
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] { width:100% !important; }
[class*="st-key-pacs_list_field_"] [data-testid="stTextInputRootElement"],
[class*="st-key-pacs_list_field_"] [data-testid="stDateInputField"],
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] > div > div {
  height:calc(42 * var(--u)) !important; min-height:0 !important;
  background-color:#fff !important; border:1px solid #d7d7d7 !important; border-radius:calc(6 * var(--u)) !important;
  box-shadow:none !important;
}
[class*="st-key-pacs_list_field_"] [data-testid="stTextInputRootElement"]:focus-within,
[class*="st-key-pacs_list_field_"] [data-testid="stDateInputField"]:focus-within,
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] > div > div:focus-within { border-color:#555 !important; }
[class*="st-key-pacs_list_field_"] [data-testid="stTextInputRootElement"] > div,
[class*="st-key-pacs_list_field_"] [data-baseweb="base-input"] { background:transparent !important; }
[class*="st-key-pacs_list_field_"] input {
  height:100% !important; background:transparent !important; color:#444 !important; -webkit-text-fill-color:#444;
  caret-color:#222; font-family:inherit !important; font-size:calc(12 * var(--u)) !important;
}
[class*="st-key-pacs_list_field_"] input::placeholder { color:#858585 !important; -webkit-text-fill-color:#858585; opacity:1; }
[class*="st-key-pacs_list_field_"] [data-testid="InputInstructions"] { display:none !important; }
/* 환자 검색 칸: 왼쪽 아이콘 (12, 11) 18×18, 글자는 x 40부터 */
.st-key-pacs_list_field_query [data-testid="stTextInputRootElement"] {
  background:#fff @ICON_SEARCH_FIELD@ calc(12 * var(--u)) center / calc(18 * var(--u)) no-repeat !important;
}
.st-key-pacs_list_field_query input { padding:0 calc(12 * var(--u)) 0 calc(39 * var(--u)) !important; }
/* 등록일 칸: 버튼을 입력칸 모양으로 */
.st-key-pacs_list_field_dates { position:relative !important; overflow:visible !important; }
.st-key-pacs_list_dates_button button {
  width:100% !important; height:calc(42 * var(--u)) !important; min-height:0 !important;
  padding:0 calc(12 * var(--u)) 0 calc(39 * var(--u)) !important; justify-content:flex-start !important;
  background:#fff @ICON_CALENDAR@ calc(12 * var(--u)) center / calc(18 * var(--u)) no-repeat !important;
  border:1px solid #d7d7d7 !important; border-radius:calc(6 * var(--u)) !important; box-shadow:none !important;
  color:#444 !important; font-size:calc(12 * var(--u)) !important; font-weight:400 !important; cursor:pointer;
}
.st-key-pacs_list_dates_button button > div { justify-content:flex-start !important; width:100%; }
.st-key-pacs_list_dates_button button p { font-size:calc(12 * var(--u)) !important; white-space:pre; }
.st-key-pacs_list_dates_button button:hover,
.st-key-pacs_list_dates_box_open .st-key-pacs_list_dates_button button { border-color:#555 !important; }

/* ── 등록일 달력: 등록일 칸(280)과 같은 폭, 글자는 검색 조건 줄과 같은 10~12 ── */
.st-key-pacs_list_cal_backdrop {
  position:fixed !important; inset:0; z-index:30; width:100vw !important; height:100vh !important; opacity:0;
}
.st-key-pacs_list_cal_backdrop * { width:100% !important; height:100% !important; cursor:default !important; }
.st-key-pacs_list_stage .st-key-pacs_list_cal {
  position:absolute !important; z-index:31; left:0; top:calc(100% + 6 * var(--u));
  width:100% !important; min-width:0 !important; max-width:none !important;
  padding:calc(14 * var(--u)) !important; gap:calc(10 * var(--u)) !important;
  background:#fff; border:1px solid #e1e1e1; border-radius:calc(8 * var(--u));
  box-shadow:0 calc(6 * var(--u)) calc(18 * var(--u)) rgba(0, 0, 0, 0.08);
  color:#252525; line-height:1.5;
}
.st-key-pacs_list_cal > div { width:100% !important; max-width:none !important; }
/* 달력 안 버튼: 기본 모양 제거, 칸 채우기 (:where로 우선순위 낮춤) */
.st-key-pacs_list_cal :where([data-testid="stElementContainer"], [data-testid="stButton"]) { width:100% !important; height:100% !important; }
.st-key-pacs_list_cal [data-testid="stButton"] { display:flex !important; line-height:0; }
.st-key-pacs_list_cal button {
  width:100% !important; height:100% !important; min-height:0 !important; padding:0 !important;
  border:0 !important; border-radius:calc(6 * var(--u)) !important; background:transparent !important; box-shadow:none !important;
  color:inherit !important; font-size:inherit !important; font-weight:inherit !important; line-height:1.5 !important;
}
.st-key-pacs_list_cal button p { font-size:inherit !important; font-weight:inherit !important; line-height:inherit !important; }
/* 제목 줄: 12 Bold + 닫기 16×16 */
.st-key-pacs_list_stage .st-key-pacs_list_cal_head { flex-wrap:nowrap !important; align-items:center !important; }
.st-key-pacs_list_cal_head > div:first-child { flex:1 1 auto !important; min-width:0; }
.st-key-pacs_list_cal_title { font-size:calc(12 * var(--u)); font-weight:700; color:#252525; }
.st-key-pacs_list_cal_head > div:last-child, .st-key-pacs_list_cal_close {
  flex:0 0 auto !important; width:calc(16 * var(--u)) !important; height:calc(16 * var(--u)) !important;
}
.st-key-pacs_list_cal_close button, .st-key-pacs_list_cal_prev button, .st-key-pacs_list_cal_next button {
  font-size:0 !important; background-position:center !important; background-size:calc(16 * var(--u)) !important;
  background-repeat:no-repeat !important; cursor:pointer; opacity:0.75;
}
:is(.st-key-pacs_list_cal_close, .st-key-pacs_list_cal_prev, .st-key-pacs_list_cal_next) button:hover { opacity:1; }
.st-key-pacs_list_cal_close button { background-image:@ICON_CLOSE@ !important; }
.st-key-pacs_list_cal_close button p, .st-key-pacs_list_cal_prev button p, .st-key-pacs_list_cal_next button p { font-size:0 !important; }
/* 시작일·종료일 칸: 배경 #f7f7f7, 사이 6 */
.st-key-pacs_list_stage .st-key-pacs_list_cal_range { flex-wrap:nowrap !important; gap:calc(6 * var(--u)) !important; }
.st-key-pacs_list_cal_range > div { flex:1 1 0 !important; min-width:0; }
.st-key-pacs_list_stage [class*="st-key-pacs_list_cal_box_"] {
  gap:calc(1 * var(--u)) !important; padding:calc(6 * var(--u)) calc(10 * var(--u)) !important;
  background:#f7f7f7; border:1px solid #ececec; border-radius:calc(6 * var(--u));
}
[class*="st-key-pacs_list_cal_boxlabel_"] { font-size:calc(10 * var(--u)); color:#858585; }
[class*="st-key-pacs_list_cal_boxvalue_"] { font-size:calc(12 * var(--u)); font-weight:500; color:#252525; font-variant-numeric:tabular-nums; }
/* 빠른 기간 버튼 4개: 폭 4등분, 높이 26, 고른 버튼은 검정 */
.st-key-pacs_list_stage .st-key-pacs_list_cal_presets { flex-wrap:nowrap !important; gap:calc(4 * var(--u)) !important; }
.st-key-pacs_list_cal_presets > div { flex:1 1 0 !important; width:auto !important; min-width:0 !important; }
[class*="st-key-pacs_list_cal_preset_"] { width:100% !important; }
[class*="st-key-pacs_list_cal_preset_"] :is([data-testid="stElementContainer"], [data-testid="stButton"]) { width:100% !important; }
.st-key-pacs_list_cal [class*="st-key-pacs_list_cal_preset_"] button {
  width:100% !important; height:calc(26 * var(--u)) !important; padding:0 calc(4 * var(--u)) !important;
  border:1px solid #e1e1e1 !important; background:#fff !important; color:#555 !important;
  font-size:calc(11 * var(--u)) !important; font-weight:500 !important; cursor:pointer; white-space:nowrap;
}
.st-key-pacs_list_cal [class*="st-key-pacs_list_cal_preset_"] button:hover { background:#f5f5f5 !important; }
.st-key-pacs_list_cal [class*="st-key-pacs_list_cal_preset_on_"] button {
  background:#252525 !important; border-color:#252525 !important; color:#fff !important;
}
/* 구분선 */
.st-key-pacs_list_cal_rule_top, .st-key-pacs_list_cal_rule_bottom {
  height:1px !important; min-height:1px; flex:0 0 auto !important; overflow:hidden;
  background:#ececec; font-size:0 !important; line-height:0 !important;
}
/* 월 이동: 양 끝 16×16 화살표, 가운데 12 Bold */
.st-key-pacs_list_stage .st-key-pacs_list_cal_nav { flex-wrap:nowrap !important; align-items:center !important; justify-content:space-between !important; }
.st-key-pacs_list_cal_nav > div { flex:0 0 auto !important; width:auto !important; }
.st-key-pacs_list_cal_prev, .st-key-pacs_list_cal_next,
:is(.st-key-pacs_list_cal_prev, .st-key-pacs_list_cal_next, .st-key-pacs_list_cal_close) :is([data-testid="stButton"], button) {
  width:calc(16 * var(--u)) !important; height:calc(16 * var(--u)) !important;
}
.st-key-pacs_list_cal_prev button { background-image:@ICON_MONTH_PREV@ !important; }
.st-key-pacs_list_cal_next button { background-image:@ICON_MONTH_NEXT@ !important; }
.st-key-pacs_list_cal_month { font-size:calc(12 * var(--u)); font-weight:700; color:#252525; white-space:nowrap; }
/* 날짜 표: 요일 줄 높이 20, 날짜 칸은 폭을 7등분 × 높이 28, 줄 사이 2 */
.st-key-pacs_list_stage .st-key-pacs_list_cal_grid { gap:calc(2 * var(--u)) !important; }
.st-key-pacs_list_stage :is(.st-key-pacs_list_cal_weekdays, [class*="st-key-pacs_list_cal_week_"]) { flex-wrap:nowrap !important; }
:is(.st-key-pacs_list_cal_weekdays, [class*="st-key-pacs_list_cal_week_"]) > div { flex:1 1 0 !important; width:auto !important; min-width:0 !important; }
[class*="st-key-pacs_list_cal_wd_"] {
  width:100% !important; height:calc(20 * var(--u)) !important; flex:0 0 auto !important; display:flex !important;
  flex-direction:column; justify-content:center; font-size:calc(10 * var(--u)); color:#858585;
}
[class*="st-key-pacs_list_cal_d_"] {
  width:100% !important; height:calc(28 * var(--u)) !important; flex:0 0 auto !important;
  border-radius:calc(6 * var(--u)); font-size:calc(11 * var(--u)); color:#444; font-variant-numeric:tabular-nums;
}
[class*="st-key-pacs_list_cal_d_"] button { cursor:pointer; }
[class*="st-key-pacs_list_cal_d_in_"]:hover, [class*="st-key-pacs_list_cal_d_out_"]:hover { background:#f5f5f5; }
[class*="st-key-pacs_list_cal_d_out_"] { color:#b5b5b5; }
[class*="st-key-pacs_list_cal_d_mid_"] { background:#f2f2f2; color:#252525; }
[class*="st-key-pacs_list_cal_d_sel_"] { background:#252525; color:#fff; font-weight:700; }
/* 아래 줄: 고른 기간(11) + 적용 버튼(검정, 높이 30) */
.st-key-pacs_list_stage .st-key-pacs_list_cal_foot {
  flex-wrap:nowrap !important; align-items:center !important; justify-content:space-between !important; gap:calc(8 * var(--u)) !important;
}
.st-key-pacs_list_cal_foot > div { flex:0 1 auto !important; width:auto !important; min-width:0; }
.st-key-pacs_list_cal_summary { font-size:calc(11 * var(--u)); color:#777; }
.st-key-pacs_list_cal_apply { width:auto !important; flex:0 0 auto !important; }
.st-key-pacs_list_cal_apply :is([data-testid="stElementContainer"], [data-testid="stButton"]) { width:auto !important; }
.st-key-pacs_list_cal .st-key-pacs_list_cal_apply button {
  width:auto !important; height:calc(30 * var(--u)) !important; padding:0 calc(14 * var(--u)) !important;
  background:#252525 !important; color:#fff !important; font-size:calc(12 * var(--u)) !important; font-weight:500 !important; cursor:pointer;
}
.st-key-pacs_list_cal .st-key-pacs_list_cal_apply button:hover { background:#3a3a3a !important; }

/* ── 선택 메뉴 (화면 밖 층이라 --u 대신 100vh 사용) ── */
[data-testid="stSelectboxVirtualDropdown"] {
  height:auto !important; max-height:none !important; padding:calc(6 * 100vh / 960) !important;
  background:#fff !important; border:1px solid #dedede !important; border-radius:calc(8 * 100vh / 960) !important;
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
  background:transparent !important; color:#252525 !important;
  font-size:calc(12 * 100vh / 960) !important; font-weight:400; line-height:1.5;
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover > div { background:#fafafa !important; }
[data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] > div {
  background:#f5f5f5 @ICON_CHECK@ right calc(10 * 100vh / 960) center / calc(20 * 100vh / 960) no-repeat !important;
  font-weight:700;
}

/* ── 수정 확인창: 상단 바 아래 가운데 440 폭 ── */
.st-key-pacs_list_modal_backdrop {
  position:fixed !important; inset:0; z-index:40; width:100vw !important; height:100vh !important;
  background:rgba(37, 37, 37, 0.35); backdrop-filter:blur(2px); -webkit-backdrop-filter:blur(2px);
}
.st-key-pacs_list_modal_backdrop * { width:100% !important; height:100% !important; }
.st-key-pacs_list_modal_backdrop button { opacity:0; cursor:default !important; }
.st-key-pacs_list_stage .st-key-pacs_list_modal_edit {
  position:fixed !important; z-index:41; left:50%; top:calc(50% + 32 * var(--u)); transform:translate(-50%, -50%);
  width:calc(440 * var(--u)) !important; max-width:calc(100vw - 32px) !important;
  max-height:calc(100vh - 64 * var(--u) - 32px); overflow-y:auto;
  padding:calc(28 * var(--u)) !important; gap:calc(20 * var(--u)) !important;
  background:#fff; border:1px solid #dedede; border-radius:calc(8 * var(--u));
  box-shadow:0 calc(8 * var(--u)) calc(24 * var(--u)) rgba(0, 0, 0, 0.12); line-height:1.5;
}
.st-key-pacs_list_modal_edit > div { width:100% !important; }
.st-key-pacs_list_stage .st-key-pacs_list_modal_head { flex-wrap:nowrap !important; align-items:center !important; }
.st-key-pacs_list_modal_head > div:first-child { flex:1 1 auto !important; min-width:0; }
.st-key-pacs_list_modal_title { font-size:calc(20 * var(--u)); font-weight:700; color:#252525; }
.st-key-pacs_list_modal_head > div:last-child { flex:0 0 auto !important; }
.st-key-pacs_list_modal_close, .st-key-pacs_list_modal_close :is([data-testid="stButton"], button) {
  width:calc(20 * var(--u)) !important; height:calc(20 * var(--u)) !important;
}
.st-key-pacs_list_modal_close [data-testid="stButton"] { display:flex !important; line-height:0; }
.st-key-pacs_list_modal_close button {
  min-height:0 !important; padding:0 !important; border:0 !important; box-shadow:none !important; cursor:pointer;
  background:transparent @ICON_CLOSE@ center / calc(20 * var(--u)) no-repeat !important;
}
.st-key-pacs_list_modal_close button p { font-size:0 !important; }
.st-key-pacs_list_modal_body { font-size:calc(13 * var(--u)); color:#626262; }
.st-key-pacs_list_stage .st-key-pacs_list_modal_actions {
  flex-wrap:nowrap !important; justify-content:flex-end !important; gap:calc(8 * var(--u)) !important;
}
.st-key-pacs_list_modal_actions > div { flex:0 0 auto !important; width:auto !important; }
:is(.st-key-pacs_list_modal_cancel, .st-key-pacs_list_modal_confirm) [data-testid="stButton"] { display:flex !important; }
:is(.st-key-pacs_list_modal_cancel, .st-key-pacs_list_modal_confirm) button {
  width:auto !important; height:calc(42 * var(--u)) !important; min-height:0 !important; padding:0 calc(16 * var(--u)) !important;
  border-radius:calc(5 * var(--u)) !important; box-shadow:none !important; cursor:pointer;
  font-size:calc(13 * var(--u)) !important; font-weight:500 !important; white-space:nowrap;
}
:is(.st-key-pacs_list_modal_cancel, .st-key-pacs_list_modal_confirm) button p { font-size:inherit !important; font-weight:inherit !important; }
.st-key-pacs_list_modal_cancel button { background:#fff !important; border:1px solid #dedede !important; color:#252525 !important; }
.st-key-pacs_list_modal_cancel button:hover { background:#f5f5f5 !important; }
.st-key-pacs_list_modal_confirm button { background:#252525 !important; border:1px solid #252525 !important; color:#fff !important; }
.st-key-pacs_list_modal_confirm button:hover { background:#3a3a3a !important; }
/* 선택 상자: 글자 x 13, 오른쪽 ▾ 아이콘 (13, 11) */
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] > div > div { display:flex; align-items:center; overflow:hidden; }
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] input {
  flex:1 1 auto; min-width:0; padding:0 0 0 calc(13 * var(--u)) !important; cursor:pointer;
}
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] button {
  flex:0 0 auto; width:calc(44 * var(--u)) !important; height:100% !important; padding:0 !important; border:0 !important;
  background:transparent @ICON_CHEVRON_DOWN@ right calc(13 * var(--u)) center / calc(18 * var(--u)) no-repeat !important;
}
[class*="st-key-pacs_list_field_"] [data-testid="stSelectbox"] button svg { display:none !important; }
/* 검색 버튼: 68×42, 배경 #f7f7f7 */
.st-key-pacs_list_field_search button {
  width:100% !important; height:calc(42 * var(--u)) !important; min-height:0 !important; padding:0 !important;
  border:1px solid #d7d7d7 !important; border-radius:calc(6 * var(--u)) !important; box-shadow:none !important;
  background:#f7f7f7 @ICON_SEARCH_BUTTON@ center / calc(18 * var(--u)) no-repeat !important;
}
.st-key-pacs_list_field_search button:hover { background-color:#eee !important; }
.st-key-pacs_list_field_search button p { font-size:0 !important; }

/* 총 N건 · 적용된 검색 조건 */
.st-key-pacs_list_stage .st-key-pacs_list_count {
  left:calc(32 * var(--u)); top:calc(301 * var(--u)); width:auto !important;
  flex-wrap:nowrap !important; align-items:baseline !important; white-space:nowrap;
}
.st-key-pacs_list_count > div { flex:0 0 auto !important; width:auto !important; }
.st-key-pacs_list_count_total { font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:700; color:#222; }
.st-key-pacs_list_count_cond { margin-left:calc(8 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(18 * var(--u)); color:#858585; }

/* ── 검사 표: 왼쪽 32, 오른쪽은 상세 패널(324) 앞 16 ── */
.st-key-pacs_list_table {
  left:calc(32 * var(--u)); right:calc(372 * var(--u)); top:calc(328 * var(--u)); height:calc(520 * var(--u));
  width:auto !important; background:#fff; border:1px solid #dedede; border-radius:calc(7 * var(--u)); overflow:hidden;
}
/* 탭 줄 (검토 담당자만, 검토 배정 화면과 같은 모양): 탭 78×42, 고른 탭은 굵은 글자 + 아래 2px 막대 */
.st-key-pacs_list_tabbar { position:relative; flex:0 0 auto; height:calc(42 * var(--u)); }
[class*="st-key-pacs_list_tab_"] { position:absolute !important; top:0; width:calc(78 * var(--u)) !important; height:calc(42 * var(--u)); }
:is(.st-key-pacs_list_tab_on_all, .st-key-pacs_list_tab_off_all) { left:0; }
:is(.st-key-pacs_list_tab_on_mine, .st-key-pacs_list_tab_off_mine) { left:calc(81 * var(--u)); }
[class*="st-key-pacs_list_tab_"] :is([data-testid="stElementContainer"], [data-testid="stButton"]) { width:100% !important; height:100% !important; }
[class*="st-key-pacs_list_tab_"] button {
  width:100% !important; height:100% !important; min-height:0 !important; padding:0 !important;
  border:0 !important; border-radius:0 !important; background:transparent !important; box-shadow:none !important; cursor:pointer;
}
[class*="st-key-pacs_list_tab_"] button p {
  font-size:calc(12 * var(--u)) !important; line-height:calc(18 * var(--u)) !important; color:#757575 !important; white-space:pre;
}
[class*="st-key-pacs_list_tab_on_"] button p { color:#212121 !important; font-weight:700 !important; }
[class*="st-key-pacs_list_tab_on_"]::after {
  content:''; position:absolute; left:calc(1 * var(--u)); right:calc(-1 * var(--u)); bottom:calc(-1 * var(--u)); height:2px; background:#292929; z-index:1;
}
/* 탭이 있으면 줄 영역이 탭 높이(42)만큼 짧아진다 */
.st-key-pacs_list_table:has(.st-key-pacs_list_tabbar) :is(.st-key-pacs_list_rows, .st-key-pacs_list_empty) {
  height:calc(437 * var(--u)) !important;
}
.st-key-pacs_list_thead { position:relative; flex:0 0 auto; height:calc(39 * var(--u)); background:#f8f8f8; }
[class*="st-key-pacs_list_th_"] {
  top:calc(11 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); font-weight:500; color:#6d6d6d;
}
/* 칸 위치: 머리줄과 내용 칸이 같은 규칙을 쓴다 (화면 비율이 달라도 위아래가 맞도록).
   환자명만 왼쪽 고정, 나머지는 표 너비의 % (Figma 1440 화면의 위치를 비율로 바꾼 값: 표 너비 832 기준) */
.st-key-pacs_list_th_name, [class*="st-key-pacs_list_cname_"], [class*="st-key-pacs_list_cmeta_"] { left:calc(28 * var(--u)); }
.st-key-pacs_list_th_pid, [class*="st-key-pacs_list_cpid_"] { left:16.5%; }
.st-key-pacs_list_th_cid, [class*="st-key-pacs_list_ccid_"] { left:28%; }
.st-key-pacs_list_th_exam, [class*="st-key-pacs_list_cexam_"] { left:43%; }
/* 장비·등록 시간·상태: 칸 가운데 기준으로 가운데 정렬 */
.st-key-pacs_list_th_mod, [class*="st-key-pacs_list_cmod_"] { left:38%; transform:translateX(-50%); text-align:center; }
.st-key-pacs_list_th_time, [class*="st-key-pacs_list_ctime_"] { left:69.5%; transform:translateX(-50%); text-align:center; }
.st-key-pacs_list_th_status, [class*="st-key-pacs_list_cbadge_"] { left:89.5%; transform:translateX(-50%); text-align:center; }
.st-key-pacs_list_rows {
  flex:0 0 auto !important; min-height:0 !important; display:block !important;
  height:calc(479 * var(--u)) !important; max-height:none !important; overflow-y:auto !important; overflow-x:hidden;
  scrollbar-width:thin; scrollbar-color:#cfcfcf transparent;
}
/* 줄: 일반 줄(pacs_list_row_N)과 선택된 줄(pacs_list_selrow_N) */
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) {
  position:relative; flex:0 0 auto; height:calc(48 * var(--u)); background:#fff; border-bottom:1px solid #ececec;
}
[class*="st-key-pacs_list_row_"]:hover { background:#fafafa; }
[class*="st-key-pacs_list_selrow_"] { background:#eee; }
[class*="st-key-pacs_list_selrow_"]::before {
  content:''; position:absolute; left:0; top:0; width:3px; height:100%; background:#292929; z-index:1;
}
[class*="st-key-pacs_list_cname_"] {
  top:calc(6 * var(--u)); max-width:calc(108 * var(--u));
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); font-weight:500; color:#292929;
}
[class*="st-key-pacs_list_cmeta_"] {
  top:calc(25 * var(--u)); max-width:calc(108 * var(--u));
  font-size:calc(9 * var(--u)); line-height:calc(14 * var(--u)); color:#7a7a7a;
}
[class*="st-key-pacs_list_cpid_"] {
  top:calc(15 * var(--u)); max-width:calc(11.5% - 8 * var(--u));   /* 케이스 ID 칸 앞에서 끝남 (넘치면 …) */
  font-size:calc(10 * var(--u)); line-height:calc(15 * var(--u)); color:#656565;
}
[class*="st-key-pacs_list_ccid_"] {
  top:calc(15 * var(--u)); max-width:calc(10% - 22 * var(--u));   /* 장비 칸 앞에서 끝남 (넘치면 …) */
  font-size:calc(10 * var(--u)); line-height:calc(15 * var(--u)); color:#444; font-variant-numeric:tabular-nums;
}
[class*="st-key-pacs_list_cmod_"] {
  top:calc(14 * var(--u)); width:calc(32 * var(--u)) !important; height:calc(21 * var(--u));
  display:flex !important; align-items:center; justify-content:center;
  border:1px solid #d9d9d9; border-radius:calc(3 * var(--u)); background:#f4f4f4; text-align:center;
  font-size:calc(10 * var(--u)); line-height:calc(15 * var(--u)); font-weight:500; color:#555;
}
[class*="st-key-pacs_list_cexam_"] {
  right:calc(30.5% + 40 * var(--u)); top:calc(15 * var(--u));   /* 등록 시간 칸 앞에서 끝남 (넘치면 …) */
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#333;
}
[class*="st-key-pacs_list_ctime_"] {
  top:calc(15 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u));
  color:#666; font-variant-numeric:tabular-nums;
}
[class*="st-key-pacs_list_cbadge_"] { top:calc(12 * var(--u)); }
/* 줄 전체를 덮는 투명 선택 버튼 */
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stElementContainer"]:has([data-testid="stButton"]) {
  position:absolute !important; inset:0; z-index:2; width:100% !important; height:100% !important;
}
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stButton"],
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stButton"] button {
  width:100% !important; height:100% !important; min-height:0 !important;
}
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stButton"] button {
  padding:0 !important; border:0 !important; border-radius:0 !important; box-shadow:none !important;
  background:transparent !important; cursor:pointer;
}
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stButton"] button p { font-size:0 !important; }
:is([class*="st-key-pacs_list_row_"], [class*="st-key-pacs_list_selrow_"]) [data-testid="stButton"] button:focus-visible {
  outline:2px solid #555 !important; outline-offset:-2px;
}
.st-key-pacs_list_empty {
  display:flex !important; flex:0 0 auto !important; align-items:center; justify-content:center;
  height:calc(479 * var(--u)) !important;
  padding:0 calc(24 * var(--u)); text-align:center; white-space:normal;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); color:#858585;
}

/* 상태 배지 80×26 (key: done / reviewing / assigned / unassigned) */
[class*="st-key-pacs_list_cbadge_"], [class*="st-key-pacs_list_dbadge_"] {
  width:calc(80 * var(--u)) !important; height:calc(26 * var(--u)); display:flex !important;
  align-items:center; justify-content:center; border-radius:calc(6 * var(--u)); text-align:center;
  font-size:calc(11 * var(--u)); line-height:calc(15 * var(--u));
}
[class*="st-key-pacs_list_cbadge_done_"], .st-key-pacs_list_dbadge_done { background:#252525; color:#fff; }
/* 검토 중: 파란 배지 */
[class*="st-key-pacs_list_cbadge_reviewing_"], .st-key-pacs_list_dbadge_reviewing {
  background:#edf3fc; color:#3266c3; border:1px solid #c5d6f2; font-weight:700;
}
[class*="st-key-pacs_list_cbadge_assigned_"], .st-key-pacs_list_dbadge_assigned { background:#f4f4f4; color:#222; font-weight:700; }
[class*="st-key-pacs_list_cbadge_unassigned_"], .st-key-pacs_list_dbadge_unassigned { background:#fff; color:#666; border:1px solid #d8d8d8; }

/* ── 검사 상세 패널: 324×520 ── */
.st-key-pacs_list_detail {
  right:calc(32 * var(--u)); top:calc(328 * var(--u)); width:calc(324 * var(--u)) !important; height:calc(520 * var(--u));
  background:#fff; border:1px solid #dedede; border-radius:calc(7 * var(--u)); overflow:hidden;
}
.st-key-pacs_list_detail::before {
  content:''; position:absolute; left:0; right:0; top:calc(46 * var(--u)); height:1px; background:#e5e5e5;
}
.st-key-pacs_list_dtitle {
  left:calc(19 * var(--u)); top:calc(14 * var(--u)); font-size:calc(13 * var(--u)); line-height:calc(20 * var(--u)); font-weight:700; color:#333;
}
.st-key-pacs_list_dname {
  left:calc(19 * var(--u)); top:calc(64 * var(--u)); max-width:calc(196 * var(--u));
  font-size:calc(21 * var(--u)); line-height:calc(32 * var(--u)); font-weight:700; color:#222;
}
[class*="st-key-pacs_list_dbadge_"] { left:calc(223 * var(--u)); top:calc(71 * var(--u)); }
.st-key-pacs_list_dmeta {
  left:calc(19 * var(--u)); top:calc(99 * var(--u)); white-space:pre; overflow:visible;
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#777;
}
.st-key-pacs_list_dmeta::after {
  content:''; position:absolute; left:0; top:calc(33 * var(--u)); width:calc(284 * var(--u)); height:1px; background:#e8e8e8;
}
[class*="st-key-pacs_list_dlabel_"] { left:calc(19 * var(--u)); font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#7a7a7a; }
[class*="st-key-pacs_list_dvalue_"] {
  left:calc(98 * var(--u)); max-width:calc(205 * var(--u)); white-space:pre;
  font-size:calc(11 * var(--u)); line-height:calc(17 * var(--u)); color:#333;
}
.st-key-pacs_list_dvalue_1 { font-weight:500; }  /* 검사명 강조 */
.st-key-pacs_list_dlabel_0, .st-key-pacs_list_dvalue_0 { top:calc(150 * var(--u)); }
.st-key-pacs_list_dlabel_1, .st-key-pacs_list_dvalue_1 { top:calc(178 * var(--u)); }
.st-key-pacs_list_dlabel_2, .st-key-pacs_list_dvalue_2 { top:calc(206 * var(--u)); }
.st-key-pacs_list_dlabel_3, .st-key-pacs_list_dvalue_3 { top:calc(234 * var(--u)); }
.st-key-pacs_list_dempty {
  left:calc(19 * var(--u)); right:calc(19 * var(--u)); top:calc(47 * var(--u)); bottom:0;
  display:flex !important; align-items:center; justify-content:center; text-align:center; white-space:normal;
  font-size:calc(12 * var(--u)); line-height:calc(18 * var(--u)); color:#858585;
}
.st-key-pacs_list_edit { left:calc(242 * var(--u)); top:calc(11 * var(--u)); width:calc(67 * var(--u)) !important; height:calc(23 * var(--u)); }
.st-key-pacs_list_viewer { left:calc(19 * var(--u)); top:calc(458 * var(--u)); width:calc(284 * var(--u)) !important; height:calc(41 * var(--u)); }
/* 영상 뷰어 버튼 위 구분선(패널 기준 y 440) */
.st-key-pacs_list_viewer::before {
  content:''; position:absolute; left:0; top:calc(-18 * var(--u)); width:100%; height:1px; background:#e8e8e8;
}
.st-key-pacs_list_edit [data-testid="stElementContainer"], .st-key-pacs_list_viewer [data-testid="stElementContainer"],
.st-key-pacs_list_edit [data-testid="stButton"], .st-key-pacs_list_viewer [data-testid="stButton"],
.st-key-pacs_list_edit [data-testid="stButton"] > div, .st-key-pacs_list_edit [data-testid="stTooltipIcon"],
.st-key-pacs_list_edit [data-testid="stTooltipHoverTarget"],
.st-key-pacs_list_edit button, .st-key-pacs_list_viewer button { width:100% !important; height:100% !important; min-height:0 !important; }
.st-key-pacs_list_edit button, .st-key-pacs_list_viewer button {
  padding:0 !important; border:0 !important; border-radius:calc(5 * var(--u)) !important; box-shadow:none !important;
  background:#252525 !important; color:#fff !important;
}
.st-key-pacs_list_edit button:hover:enabled, .st-key-pacs_list_viewer button:hover:enabled { background:#353535 !important; }
.st-key-pacs_list_edit button:disabled { background:#cfcfcf !important; cursor:not-allowed; }
.st-key-pacs_list_edit button p, .st-key-pacs_list_viewer button p {
  color:#fff !important; font-size:calc(12 * var(--u)) !important; line-height:calc(18 * var(--u)) !important; font-weight:500;
}
.st-key-pacs_list_stage button:focus-visible { outline:2px solid #555 !important; outline-offset:2px; }
</style>
"""

_STYLE = (
    _STYLE.replace("@ICON_SEARCH_FIELD@", _css_icon(ICON_SEARCH_FIELD))
    .replace("@ICON_CALENDAR@", _css_icon(ICON_CALENDAR))
    .replace("@ICON_CHEVRON_DOWN@", _css_icon(_ICON_CHEVRON_DOWN))
    .replace("@ICON_SEARCH_BUTTON@", _css_icon(ICON_SEARCH_BUTTON))
    .replace("@ICON_CLOSE@", _css_icon(ICON_CLOSE))
    .replace("@ICON_MONTH_PREV@", _css_icon(ICON_MONTH_PREV))
    .replace("@ICON_MONTH_NEXT@", _css_icon(ICON_MONTH_NEXT))
    .replace("@ICON_CHECK@", _css_icon(_ICON_CHECK))
)


# ── 이벤트 처리 (버튼 콜백) ──────────────────────────────────────────────────

def _emit(kind: str, case_id: str | None = None) -> None:
    st.session_state[_EVENT_KEY] = ExamListEvent(kind=kind, case_id=case_id)


def _select(case_id: str) -> None:
    st.session_state[_SELECTED_KEY] = case_id


def _default_condition() -> SearchFilter:
    """기본 검색 조건: 모든 역할 전체 기간(모든 검사)."""
    return default_filter(all_dates=True)


def _current_tab(user: CurrentUser) -> str | None:
    """고른 탭. 검토 담당자가 아니면 None(탭 없음), 처음에는 내 담당."""
    if not is_reviewer(user):
        return None
    tab = st.session_state.get(_TAB_KEY)
    return tab if tab in TAB_LABELS else TAB_MINE


def _switch_tab(tab: str) -> None:
    st.session_state[_TAB_KEY] = tab
    st.session_state.pop(_SELECTED_KEY, None)


def _filter_key(name: str) -> str:
    # 검색 후 입력칸을 비우려고 key에 버전 번호를 붙인다
    return f"_pacs_list_{name}_{st.session_state.get(_FILTER_VERSION_KEY, 0)}"


def _normalize_dates(value: object) -> tuple[date, date] | None:
    """등록일 칸 값을 (시작, 종료)로 맞춘다. 알 수 없으면 None."""
    if isinstance(value, date):
        return value, value
    if isinstance(value, (tuple, list)) and value:
        start = value[0]
        end = value[1] if len(value) > 1 else value[0]
        if isinstance(start, date) and isinstance(end, date):
            return start, end
    return None


def _pending_dates() -> tuple[date | None, date | None]:
    """검색 전 등록일 칸의 기간. 전체 기간이면 (None, None), 고르지 않았으면 기본 조건."""
    value = st.session_state.get(_filter_key("dates"))
    if value == _ALL_DATES:
        return None, None
    dates = _normalize_dates(value)
    if dates:
        return dates
    defaults = _default_condition()
    return defaults.start, defaults.end


def _cal_toggle() -> None:
    """등록일 칸: 달력 열기·닫기."""
    state = st.session_state
    if state.get(_CAL_OPEN_KEY):
        _cal_close()
        return
    start, end = _pending_dates()
    state[_CAL_OPEN_KEY] = True
    state[_CAL_DRAFT_KEY] = (start, end)
    state[_CAL_MONTH_KEY] = _month_start(end or _today())


def _cal_close() -> None:
    """달력 닫기 (적용 전 기간은 버림)."""
    for key in (_CAL_OPEN_KEY, _CAL_DRAFT_KEY, _CAL_MONTH_KEY):
        st.session_state.pop(key, None)


def _cal_pick(day: date) -> None:
    """첫 번째 누른 날은 시작일, 두 번째는 종료일."""
    state = st.session_state
    start, end = state.get(_CAL_DRAFT_KEY) or (None, None)
    if start is None or end is not None:
        state[_CAL_DRAFT_KEY] = (day, None)  # 새로 고르기 시작
    elif day < start:
        state[_CAL_DRAFT_KEY] = (day, start)
    else:
        state[_CAL_DRAFT_KEY] = (start, day)
    if _month_start(day) != state.get(_CAL_MONTH_KEY):
        state[_CAL_MONTH_KEY] = _month_start(day)  # 앞뒤 달 날짜면 그 달로


def _cal_preset(days: int | None) -> None:
    """빠른 기간 버튼. days가 None이면 전체 기간."""
    st.session_state[_CAL_DRAFT_KEY] = (None, None) if days is None else _preset_range(days)
    st.session_state[_CAL_MONTH_KEY] = _month_start(_today())


def _cal_move(step: int) -> None:
    state = st.session_state
    state[_CAL_MONTH_KEY] = _shift_month(state.get(_CAL_MONTH_KEY) or _month_start(_today()), step)


def _cal_apply() -> None:
    """고른 기간을 등록일 칸에 넣고 달력을 닫는다 (검색은 검색 버튼에서)."""
    state = st.session_state
    draft = state.get(_CAL_DRAFT_KEY)
    if draft:
        start, end = draft
        state[_filter_key("dates")] = (start, end or start) if start else _ALL_DATES
    _cal_close()


def _ask_confirm(kind: str, case_id: str | None = None) -> None:
    """확인창 열기 (달력은 닫음)."""
    _cal_close()
    st.session_state[_CONFIRM_KEY] = (kind, case_id)


def _close_confirm() -> None:
    st.session_state.pop(_CONFIRM_KEY, None)


def _on_confirm() -> None:
    """확인창의 수정 버튼: EVENT_EDIT(case_id)."""
    kind, case_id = st.session_state.pop(_CONFIRM_KEY, (None, None))
    if kind == "edit" and case_id:
        _emit(EVENT_EDIT, case_id)


def _on_search() -> None:
    """검색 버튼: 입력한 조건을 적용하고 입력칸은 되돌린다."""
    state = st.session_state
    _cal_close()
    start, end = _pending_dates()
    if start is not None and end is not None and start > end:
        state[_NOTICE_KEY] = MSG_INVALID_DATES
        return
    state[_APPLIED_FILTER_KEY] = SearchFilter(
        query=str(state.get(_filter_key("query")) or "").strip(),
        start=start,
        end=end,
        modality=str(state.get(_filter_key("modality")) or ALL),
        status=str(state.get(_filter_key("status")) or ALL),
    )
    state[_FILTER_VERSION_KEY] = state.get(_FILTER_VERSION_KEY, 0) + 1
    state.pop(_SELECTED_KEY, None)
    exam_list.refresh_exams()  # 검색할 때는 새로 조회


# ── 화면 그리기 ──────────────────────────────────────────────────────────────

def _badge_kind(status: str) -> str:
    return {STATUS_DONE: "done", STATUS_REVIEWING: "reviewing", STATUS_ASSIGNED: "assigned"}.get(status, "unassigned")


def _render_title() -> None:
    with st.container(key="pacs_list_title"):
        with st.container(key="pacs_list_title_text"):
            st.title("검사 목록", anchor=False)
        _text("pacs_list_subtitle", "환자의 검사 영상을 확인하고 검토 업무를 시작하세요.")


def _render_stats(exams: list[ExamRecord]) -> None:
    counts = {status: sum(1 for e in exams if e.status == status) for status in STATUS_OPTIONS}
    # (key 이름, 라벨, 숫자, 보조 문구, 강조 막대 여부)
    cards = [
        ("total", "전체 검사", len(exams), "접수된 검사", False),
        ("unassigned", STATUS_UNASSIGNED, counts[STATUS_UNASSIGNED], "배정 대기 중", True),
        ("assigned", STATUS_ASSIGNED, counts[STATUS_ASSIGNED], "검토 대기 중", True),
        ("reviewing", STATUS_REVIEWING, counts[STATUS_REVIEWING], "진행 중", True),
        ("done", STATUS_DONE, counts[STATUS_DONE], "", False),
    ]
    with st.container(key="pacs_list_stats", horizontal=True):
        for name, label, value, note, accent in cards:
            with st.container(key=f"pacs_list_stat_card_{'accent_' if accent else ''}{name}"):
                _text(f"pacs_list_stat_label_{name}", label)
                _text(f"pacs_list_stat_value_{name}", value)
                if note:
                    _text(f"pacs_list_stat_note_{name}", note)


def _render_calendar() -> None:
    """등록일 기간 선택 달력 (등록일 칸 바로 아래)."""
    state = st.session_state
    start, end = state.get(_CAL_DRAFT_KEY) or _pending_dates()
    month = state.get(_CAL_MONTH_KEY) or _month_start(end or start or _today())
    last = end or start

    # 바깥을 누르면 닫히는 투명 덮개
    st.button("달력 닫기", key="pacs_list_cal_backdrop", on_click=_cal_close)
    with st.container(key="pacs_list_cal"):
        with st.container(key="pacs_list_cal_head", horizontal=True):
            _text("pacs_list_cal_title", "등록일 선택")
            st.button("달력 닫기", key="pacs_list_cal_close", on_click=_cal_close)
        with st.container(key="pacs_list_cal_range", horizontal=True):
            for name, label, value in (("start", "시작일", start), ("end", "종료일", end)):
                with st.container(key=f"pacs_list_cal_box_{name}"):
                    _text(f"pacs_list_cal_boxlabel_{name}", label)
                    _text(f"pacs_list_cal_boxvalue_{name}", f"{value:%Y.%m.%d}" if value else "-")
        with st.container(key="pacs_list_cal_presets", horizontal=True):
            for name, label, days in CALENDAR_PRESETS:
                active = start is None if days is None else (start, end) == _preset_range(days)
                with st.container(key=f"pacs_list_cal_preset_{'on' if active else 'off'}_{name}"):
                    st.button(label, key=f"pacs_list_cal_presetbtn_{name}", on_click=_cal_preset, args=(days,))
        _text("pacs_list_cal_rule_top", " ")
        with st.container(key="pacs_list_cal_nav", horizontal=True):
            st.button("이전 달", key="pacs_list_cal_prev", on_click=_cal_move, args=(-1,))
            _text("pacs_list_cal_month", f"{month.year}년 {month.month}월", align="center")
            st.button("다음 달", key="pacs_list_cal_next", on_click=_cal_move, args=(1,))
        with st.container(key="pacs_list_cal_grid"):
            with st.container(key="pacs_list_cal_weekdays", horizontal=True):
                for index, label in enumerate(WEEKDAY_LABELS):
                    _text(f"pacs_list_cal_wd_{index}", label, align="center")
            for week_index, week in enumerate(_calendar_weeks(month)):
                with st.container(key=f"pacs_list_cal_week_{week_index}", horizontal=True):
                    for day in week:
                        if day in (start, end):
                            kind = "sel"  # 시작일·종료일
                        elif end is not None and start < day < end:
                            kind = "mid"  # 기간 안의 날짜
                        elif day.month != month.month:
                            kind = "out"  # 앞뒤 달의 날짜
                        else:
                            kind = "in"
                        with st.container(key=f"pacs_list_cal_d_{kind}_{day:%Y%m%d}"):
                            st.button(str(day.day), key=f"pacs_list_cal_pick_{day:%Y%m%d}", on_click=_cal_pick, args=(day,))
        _text("pacs_list_cal_rule_bottom", " ")
        with st.container(key="pacs_list_cal_foot", horizontal=True):
            if start is None:
                summary = f"{ALL_DATES_LABEL} 선택"
            elif end is None or end == start:
                summary = f"{start:%Y.%m.%d} 선택"
            else:
                summary = f"{start:%Y.%m.%d} – {last:%Y.%m.%d} 선택 · {(last - start).days + 1}일"
            _text("pacs_list_cal_summary", summary)
            st.button("적용", key="pacs_list_cal_apply", on_click=_cal_apply)


def _render_confirm(kind: str) -> None:
    """수정 확인창. 바깥·닫기·취소는 그냥 닫는다."""
    title, lines, confirm_label = CONFIRM_TEXTS[kind]
    st.button("확인창 닫기", key="pacs_list_modal_backdrop", on_click=_close_confirm)
    with st.container(key=f"pacs_list_modal_{kind}"):
        with st.container(key="pacs_list_modal_head", horizontal=True):
            _text("pacs_list_modal_title", title)
            st.button("확인창 닫기", key="pacs_list_modal_close", on_click=_close_confirm)
        _text("pacs_list_modal_body", "\n".join(lines))
        with st.container(key="pacs_list_modal_actions", horizontal=True):
            st.button("취소", key="pacs_list_modal_cancel", on_click=_close_confirm)
            st.button(confirm_label, key="pacs_list_modal_confirm", on_click=_on_confirm)


def _render_filters() -> None:
    is_calendar_open = bool(st.session_state.get(_CAL_OPEN_KEY))
    start, end = _pending_dates()
    with st.container(key="pacs_list_filters", horizontal=True):
        with st.container(key="pacs_list_field_query"):
            _text("pacs_list_label_query", "환자 검색")
            st.text_input(
                "환자 검색",
                key=_filter_key("query"),
                placeholder="환자명, 환자 ID, 케이스 ID 검색",
                max_chars=64,
                label_visibility="collapsed",
            )
        with st.container(key="pacs_list_field_dates"):
            _text("pacs_list_label_dates", "등록일")
            # 등록일 칸: 누르면 달력이 열림
            with st.container(key=f"pacs_list_dates_box_{'open' if is_calendar_open else 'closed'}"):
                st.button(
                    _md(_period_text(start, end, "  –  ")),
                    key="pacs_list_dates_button",
                    width="stretch",
                    on_click=_cal_toggle,
                )
            if is_calendar_open:
                _render_calendar()
        with st.container(key="pacs_list_field_modality"):
            _text("pacs_list_label_modality", "검사 장비")
            st.selectbox("검사 장비", (ALL, *MODALITY_OPTIONS), key=_filter_key("modality"), label_visibility="collapsed")
        with st.container(key="pacs_list_field_status"):
            _text("pacs_list_label_status", "검토 상태")
            st.selectbox("검토 상태", (ALL, *STATUS_OPTIONS), key=_filter_key("status"), label_visibility="collapsed")
        with st.container(key="pacs_list_field_search"):
            st.button("검색", key="pacs_list_search_button", width="stretch", on_click=_on_search)


def _render_count(total: int, condition: SearchFilter) -> None:
    parts = [_period_text(condition.start, condition.end)]
    if condition.query:
        parts.append(f"‘{condition.query}’")
    if condition.modality != ALL:
        parts.append(condition.modality)
    if condition.status != ALL:
        parts.append(condition.status)
    with st.container(key="pacs_list_count", horizontal=True):
        _text("pacs_list_count_total", f"총 {total}건")
        _text("pacs_list_count_cond", f"검색 조건: {' · '.join(parts)}")


def _render_row(index: int, exam: ExamRecord, selected: bool) -> None:
    """검사 한 줄 (선택된 줄은 key가 selrow)."""
    time_text = exam.registered_at.astimezone(KST).strftime("%m.%d %H:%M")  # 예: 11.22 10:38
    with st.container(key=f"pacs_list_{'selrow' if selected else 'row'}_{index}"):
        _text(f"pacs_list_cname_{index}", exam.patient_name)
        _text(f"pacs_list_cmeta_{index}", _patient_meta(exam))
        _text(f"pacs_list_cpid_{index}", exam.patient_id)
        _text(f"pacs_list_ccid_{index}", exam.case_id)
        _text(f"pacs_list_cmod_{index}", exam.modality, align="center")
        _text(f"pacs_list_cexam_{index}", exam.exam_name)
        _text(f"pacs_list_ctime_{index}", time_text, align="right")
        _text(f"pacs_list_cbadge_{_badge_kind(exam.status)}_{index}", exam.status, align="center")
        st.button(
            f"{exam.patient_name} 검사 선택",
            key=f"pacs_list_pick_{index}_{exam.case_id}",
            width="stretch",
            on_click=_select,
            args=(exam.case_id,),
        )


def _render_table(
    rows: list[ExamRecord], selected_id: str | None, empty_message: str,
    tab: str | None = None, tab_counts: dict[str, int] | None = None,
) -> None:
    with st.container(key="pacs_list_table"):
        if tab is not None:  # 검토 담당자만: [전체 | 내 담당] 탭
            with st.container(key="pacs_list_tabbar"):
                for name, label in TAB_LABELS.items():
                    with st.container(key=f"pacs_list_tab_{'on' if name == tab else 'off'}_{name}"):
                        st.button(
                            f"{label}  {(tab_counts or {}).get(name, 0)}", key=f"pacs_list_tabbtn_{name}",
                            on_click=_switch_tab, args=(name,),
                        )
        with st.container(key="pacs_list_thead"):
            for name, label in (
                ("name", "환자명"), ("pid", "환자 ID"), ("cid", "케이스 ID"), ("mod", "장비"),
                ("exam", "검사명"), ("time", "등록 시간 ↓"), ("status", "상태"),
            ):
                _text(f"pacs_list_th_{name}", label)
        # 줄 영역 높이와 스크롤은 CSS가 정한다
        with st.container(key="pacs_list_rows"):
            if not rows:
                _text("pacs_list_empty", empty_message, align="center")
                return
            for index, exam in enumerate(rows):
                _render_row(index, exam, exam.case_id == selected_id)


def _render_detail(user: CurrentUser, exam: ExamRecord | None) -> None:
    with st.container(key="pacs_list_detail"):
        with st.container(key="pacs_list_dtitle"):
            st.subheader("검사 상세", anchor=False)
        if exam is None:
            _text("pacs_list_dempty", MSG_NO_SELECTION, align="center")
            return

        # 순서: 케이스 ID → 검사명(굵게) → 등록 시간 → 진료과 (진료과는 아직 연결하지 않아 "-")
        fields = [
            ("케이스 ID", exam.case_id),
            ("검사명", exam.exam_name),
            ("등록 시간", exam.registered_at.astimezone(KST).strftime("%Y.%m.%d  %H:%M")),
            ("진료과", exam.department),
        ]
        _text("pacs_list_dname", exam.patient_name)
        _text(f"pacs_list_dbadge_{_badge_kind(exam.status)}", exam.status, align="center")
        _text("pacs_list_dmeta", f"{_patient_meta(exam)}  /  {exam.patient_id}")
        for index, (label, value) in enumerate(fields):
            _text(f"pacs_list_dlabel_{index}", label)
            _text(f"pacs_list_dvalue_{index}", value or "-")

        # 수정 버튼: 본인이 등록한 검사에만 보인다. 미배정이면 켜지고, 아니면 꺼진 채 상태별 이유를 보여 준다
        if is_own_exam(user, exam):
            reason = edit_block_reason(user, exam)
            with st.container(key="pacs_list_edit"):
                st.button(
                    "수정",
                    key="pacs_list_edit_button",
                    width="stretch",
                    disabled=reason is not None,
                    help=reason,
                    on_click=_ask_confirm,
                    args=("edit", exam.case_id),
                )
        with st.container(key="pacs_list_viewer"):
            st.button(
                "영상 뷰어", key="pacs_list_viewer_button", width="stretch",
                on_click=_emit, args=(EVENT_OPEN_VIEWER, exam.case_id),
            )


def render(user: CurrentUser) -> ExamListEvent | None:
    """검사 목록 화면을 그린다. 화면 이동 버튼이 눌리면 ExamListEvent를 돌려준다."""
    st.html(_STYLE)

    notice = st.session_state.pop(_NOTICE_KEY, None)
    if notice:
        st.toast(notice)

    exams, _ = exam_list.get_exams(user)  # 상태 카드: 검사 전체 (두 탭 같음)
    condition = st.session_state.get(_APPLIED_FILTER_KEY) or _default_condition()
    found, search_failed = exam_list.search_exams(user, condition)  # 표: 검색 결과

    # 탭 (검토 담당자만): 검색 결과 중 내 담당만 거른다
    tab = _current_tab(user)
    mine = exam_list.assigned_to(user, found) if tab else []
    rows = mine if tab == TAB_MINE else found
    if search_failed:
        empty_message = MSG_LOAD_FAILED
    elif tab == TAB_MINE and condition == _default_condition():
        empty_message = MSG_NO_MINE
    else:
        empty_message = MSG_NO_RESULT

    # 선택한 검사가 결과에 없으면 첫 번째를 선택
    selected_id = st.session_state.get(_SELECTED_KEY)
    if rows and selected_id not in {e.case_id for e in rows}:
        selected_id = rows[0].case_id
        st.session_state[_SELECTED_KEY] = selected_id
    selected = next((e for e in rows if e.case_id == selected_id), None)

    with st.container(key="pacs_list_stage"):
        with st.container(key="pacs_list_main"):
            _render_title()
            _render_stats(exams)
            _render_filters()
            _render_count(len(rows), condition)
            _render_table(rows, selected_id, empty_message, tab, {TAB_ALL: len(found), TAB_MINE: len(mine)})
            _render_detail(user, selected)
        confirm = st.session_state.get(_CONFIRM_KEY)
        if confirm and confirm[0] in CONFIRM_TEXTS:
            _render_confirm(confirm[0])

    return st.session_state.pop(_EVENT_KEY, None)
