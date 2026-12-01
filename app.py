import logging

import streamlit as st

from src.auth import session
from src.exception import AppError, AuthenticationError, PermissionDeniedError
from src.ui import login


logger = logging.getLogger(__name__)
NOTICE_KEY = "_pacs_app_notice"


def show_login():
    """기존 로그인 UI를 표시한다."""
    notice = st.session_state.pop(NOTICE_KEY, None)
    if notice:
        st.toast(notice)

    result = login.render(authenticate=login.authenticate_with_backend)

    if result is not None:
        # 로그인 함수에서 저장한 세션으로 사용자 정보를 다시 확인한다.
        st.rerun()


def main():
    st.set_page_config(page_title="교육용 PACS", layout="wide")

    session.init_session()

    try:
        profile = session.get_current_user()
    except (AuthenticationError, PermissionDeniedError) as error:
        st.session_state[NOTICE_KEY] = str(error)
        st.rerun()

    if profile is None:
        show_login()
        return

    st.session_state.pop("_pacs_login_password", None)

    st.title("교육용 PACS")
    st.success("로그인되었습니다.")
    st.write(f"{profile.get('name') or profile['uid']}님, 환영합니다.")


if __name__ == "__main__":
    try:
        main()
    except (AppError, PermissionError) as error:
        st.error(str(error))
    except Exception:
        logger.exception("앱 실행 중 오류")
        st.error("실행 중 오류가 발생했습니다. 터미널 로그를 확인하세요.")
