import logging
import time

import streamlit as st

from src.auth import session
from src.exception import (
    AppError,
    AuthenticationError,
    PermissionDeniedError,
    ValidationError,
)
from src.processing.image_io import decode_image, read_dicom_pixel_spacing
from src.repositories.review import get_case_assignment
from src.services import review as review_service
from src.services.access_policy import require_case_review
from src.services.case import get_case_detail, require_case_editable
from src.services.image import download_image
from src.ui import case_detail, case_list, case_register, login, review_assign
from src.ui.components import exam_list, layout
from src.ui.components.user import current_user_from_profile


logger = logging.getLogger(__name__)
PAGE_KEY = "_pacs_app_page"
CASE_KEY = "_pacs_app_case_id"
NOTICE_KEY = "_pacs_app_notice"

DEFAULT_PAGE = layout.SCREEN_CASE_LIST
CONNECTED_PAGES = {
    layout.SCREEN_CASE_LIST,
    layout.SCREEN_CASE_REGISTER,
    layout.SCREEN_REVIEW_ASSIGN,
    layout.SCREEN_IMAGE_VIEWER,
}


def move_to(target, *, case_id=None):
    """현재 화면과 선택한 검사 ID를 저장하고 화면을 다시 실행한다."""
    current = st.session_state.get(PAGE_KEY, DEFAULT_PAGE)

    if current == layout.SCREEN_CASE_REGISTER and target != current:
        case_register.reset_state()

    if case_id is not None:
        st.session_state[CASE_KEY] = case_id

    st.session_state[PAGE_KEY] = target
    st.rerun()


def show_login():
    """기존 로그인 UI를 표시한다."""
    notice = st.session_state.pop(NOTICE_KEY, None)
    if notice:
        st.toast(notice)

    result = login.render(authenticate=login.authenticate_with_backend)

    if result is not None:
        # 로그인 함수에서 저장한 세션으로 사용자 정보를 다시 확인한다.
        st.session_state[PAGE_KEY] = DEFAULT_PAGE
        time.sleep(1)
        st.rerun()


def render_viewer(user):
    """선택한 검사의 실제 원본 영상과 검토 기능을 연결한다."""
    def back_to_list():
        move_to(DEFAULT_PAGE)

    case_id = st.session_state.get(CASE_KEY)
    viewer_key = f"pacs-app-viewer-{user.uid}"

    if not case_id:
        case_detail.render(case=None, source=None, key=viewer_key, on_back=back_to_list)
        return

    # 검사 상세 조회 함수에서 케이스별 접근 권한도 검사한다.
    case = get_case_detail(user.uid, case_id)
    originals = [
        info for info in case.get("files", [])
        if info.get("kind") == "ORIGINAL"
    ]

    if not originals:
        case_detail.render(case=case, source=None, key=viewer_key, on_back=back_to_list)
        return

    files_by_id = {info["file_id"]: info for info in originals}
    file_key = f"_pacs_app_viewer_file_{user.uid}_{case_id}"

    if st.session_state.get(file_key) not in files_by_id:
        st.session_state[file_key] = originals[0]["file_id"]

    file_id = st.session_state[file_key]

    # 저장소의 실제 파일을 읽는다. 여기서도 접근 권한을 검사한다.
    info, data = download_image(user.uid, file_id)

    if info["case_id"] != case_id or info["kind"] != "ORIGINAL":
        raise ValidationError("선택한 검사의 원본 영상이 아닙니다.")

    source = case_detail.ViewerSource(
        file_id=info["file_id"],
        name=info["original_name"],
        pixels=decode_image(data),
        content_type=info["content_type"],
        modality=case.get("exam_type"),
        view_position=(case.get("dicom_meta") or {}).get("view_position"),
        pixel_spacing=read_dicom_pixel_spacing(data),
    )

    assignment = get_case_assignment(case_id)
    try:
        require_case_review(user.uid, case, assignment)
        can_review = True
    except PermissionDeniedError:
        can_review = False

    records = review_service.list_review_records(user.uid, case_id)

    def start_review():
        review_service.start_review(user.uid, case_id)
        exam_list.refresh_exams()

    def complete_review():
        review_service.complete_review(user.uid, case_id)
        exam_list.refresh_exams()

    def save_memo(original_id, result_id, content):
        review_service.save_memo(
            user.uid, case_id, original_id, result_id, content
        )

    def save_report(content):
        review_service.save_report(user.uid, case_id, content)

    completion_reason = None
    if can_review and case["status"] == "검토 중":
        completion_reason = review_service.get_completion_block_reason(
            user.uid, case_id
        )

    case_detail.render(
        case=case,
        source=source,
        key=viewer_key,
        source_options={
            file_id: info.get("original_name") or file_id
            for file_id, info in files_by_id.items()
        },
        source_selection_key=file_key,
        on_back=back_to_list,
        allow_analysis=can_review,
        processing_uid=user.uid,
        review_records=records,
        start_review=start_review if can_review else None,
        complete_review=complete_review if can_review else None,
        save_memo=save_memo if can_review else None,
        save_report=save_report if can_review else None,
        completion_block_reason=completion_reason,
    )


def render_page(page, user):
    """현재 연결된 화면의 본문을 표시한다."""
    if page == layout.SCREEN_CASE_LIST:
        event = case_list.render(user)

        if event is None or not event.case_id:
            return

        st.session_state[CASE_KEY] = event.case_id

        if event.kind == case_list.EVENT_OPEN_VIEWER:
            move_to(layout.SCREEN_IMAGE_VIEWER, case_id=event.case_id)
        elif event.kind == case_list.EVENT_EDIT:
            # 목록 표시 이후 배정·상태가 바뀌었을 수 있어 진입 시 다시 검사한다.
            require_case_editable(user.uid, event.case_id)
            case = get_case_detail(user.uid, event.case_id)
            originals = [
                info for info in case.get("files", [])
                if info.get("kind") == "ORIGINAL"
            ]
            case_register.start_edit(
                case_register.edit_target_from_case(case, originals)
            )
            move_to(layout.SCREEN_CASE_REGISTER, case_id=event.case_id)

    elif page == layout.SCREEN_CASE_REGISTER:
        event = case_register.render(user)

        if event is None:
            return

        if event.kind == case_register.EVENT_NAVIGATE:
            move_to(event.target or DEFAULT_PAGE)

    elif page == layout.SCREEN_REVIEW_ASSIGN:
        review_assign.render(user)

    elif page == layout.SCREEN_IMAGE_VIEWER:
        render_viewer(user)


def main():
    st.set_page_config(page_title="교육용 PACS", layout="wide")

    session.init_session()

    try:
        with st.spinner("로그인 상태 확인 중..."):
                profile = session.get_current_user()
    except (AuthenticationError, PermissionDeniedError) as error:
        st.session_state[NOTICE_KEY] = str(error)
        st.rerun()

    if profile is None:
        show_login()
        return

    st.session_state.pop("_pacs_login_password", None)
    user = current_user_from_profile(profile)

    screens = [
        screen
        for screen in layout.allowed_screens(user.uid)
        if screen in CONNECTED_PAGES
    ]
    page = st.session_state.get(PAGE_KEY, DEFAULT_PAGE)

    if page not in screens:
        move_to(DEFAULT_PAGE)

    page_title = (
        "검사 수정"
        if page == layout.SCREEN_CASE_REGISTER and case_register.is_editing()
        else None
    )
    target = layout.render(active=page, screens=screens, user=user, page=page_title)

    if target == layout.LOGOUT:
        session.logout()
        st.rerun()

    if target is not None:
        move_to(target)

    render_page(page, user)


if __name__ == "__main__":
    try:
        main()
    except (AppError, PermissionError) as error:
        st.error(str(error))
    except Exception:
        logger.exception("앱 실행 중 오류")
        st.error("실행 중 오류가 발생했습니다. 터미널 로그를 확인하세요.")
