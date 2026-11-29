"""화면 공통 도우미: 한국 시간, 글자 칸, SVG 아이콘, 등록일 달력 계산.

검사 목록·검사 등록·검토 배정 화면과 공통 레이아웃이 함께 쓴다.
"""

from __future__ import annotations

import base64
import calendar
import re
from datetime import date, datetime, timedelta, timezone

import streamlit as st

# 한국 시간(UTC+9, 서머타임 없음). 서버 시간이 UTC여도 화면에는 한국 시간을 표시한다.
KST = timezone(timedelta(hours=9), "KST")


def clean(value: object) -> str:
    """None은 빈 칸, 나머지는 앞뒤 공백을 지운 글자."""
    return "" if value is None else str(value).strip()


# ── 글자 칸 ─────────────────────────────────────────────────────────────────

_MARKDOWN_SYMBOLS = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~:$=&^])")


def md(value: object) -> str:
    """Markdown 기호를 글자 그대로 보이게 바꾼다."""
    return _MARKDOWN_SYMBOLS.sub(r"\\\1", str(value))


def text(key: str, body: object, align: str = "left") -> None:
    """글자 한 칸. 모양·위치는 key의 CSS가 정하고, 줄바꿈(\\n)은 줄을 바꾼다."""
    with st.container(key=key):
        st.markdown("  \n".join(md(line) for line in str(body).split("\n")), text_alignment=align)


# ── 아이콘 (Figma SVG) ───────────────────────────────────────────────────────

STROKE = 'stroke-linecap="round" stroke-linejoin="round"'


def svg(width: float, height: float, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" fill="none">{body}</svg>'
    )


def css_icon(icon: str) -> str:
    """SVG → CSS background-image용 data URI."""
    return "url('data:image/svg+xml;base64," + base64.b64encode(icon.encode("utf-8")).decode("ascii") + "')"


# 검색칸·달력 공통 아이콘 (검사 목록, 검토 배정)
ICON_SEARCH_FIELD = svg(18, 18, (
    f'<path d="M12.75 7.875C12.75 10.5674 10.5674 12.75 7.875 12.75C5.18261 12.75 3 10.5674 3 7.875'
    f'C3 5.18261 5.18261 3 7.875 3C10.5674 3 12.75 5.18261 12.75 7.875Z" stroke-width="1.6" {STROKE} stroke="#555555"/>'
    f'<path d="M12 12L15 15" stroke-width="1.6" {STROKE} stroke="#555555"/>'
))
ICON_CALENDAR = svg(18, 18, (
    f'<path d="M3.75 3.75H14.25C15.0784 3.75 15.75 4.42157 15.75 5.25V14.25C15.75 15.0784 15.0784 15.75 14.25 15.75'
    f'H3.75C2.92157 15.75 2.25 15.0784 2.25 14.25V5.25C2.25 4.42157 2.92157 3.75 3.75 3.75Z" '
    f'stroke-width="1.6" {STROKE} stroke="#555555"/>'
    f'<path d="M5.25 2.25V5.25M12.75 2.25V5.25M2.25 8.25H15.75" stroke-width="1.6" {STROKE} stroke="#555555"/>'
))
ICON_SEARCH_BUTTON = svg(18, 18, (
    '<path d="M11.5355 10.8293L15 15.7062M13 7.29378C13 8.61987 12.4732 9.89164 11.5355 10.8293'
    'C10.5979 11.767 9.32608 12.2938 8 12.2938C6.67392 12.2938 5.40215 11.767 4.46447 10.8293'
    'C3.52678 9.89164 3 8.61987 3 7.29378C3 5.9677 3.52678 4.69593 4.46447 3.75825C5.40215 2.82057 6.67392 2.29378 8 2.29378'
    'C9.32608 2.29378 10.5979 2.82057 11.5355 3.75825C12.4732 4.69593 13 5.9677 13 7.29378Z" '
    'stroke-width="1.6" stroke="#555555"/>'
))
_FIGMA_STROKE = f'stroke-width="1.41667" {STROKE} stroke="#626262"'
ICON_CLOSE = svg(20, 20, f'<path d="M5 5L15 15M15 5L5 15" {_FIGMA_STROKE}/>')
ICON_MONTH_PREV = svg(20, 20, f'<path d="M12.5 5L7.5 10L12.5 15" {_FIGMA_STROKE}/>')
ICON_MONTH_NEXT = svg(20, 20, f'<path d="M7.5 5L12.5 10L7.5 15" {_FIGMA_STROKE}/>')


# ── 등록일 달력 계산 ─────────────────────────────────────────────────────────

# 빠른 기간 버튼: (key 이름, 표시 글자, 오늘을 포함한 일수)
CALENDAR_PRESETS = (("today", "오늘", 1), ("week", "최근 7일", 7), ("month", "최근 30일", 30))
WEEKDAY_LABELS = ("일", "월", "화", "수", "목", "금", "토")


def today() -> date:
    """오늘 (한국 시간)."""
    return datetime.now(KST).date()


def preset_range(days: int) -> tuple[date, date]:
    """오늘을 포함한 최근 days일 기간."""
    end = today()
    return end - timedelta(days=days - 1), end


def month_start(day: date) -> date:
    return day.replace(day=1)


def shift_month(month: date, step: int) -> date:
    index = month.year * 12 + month.month - 1 + step
    return date(index // 12, index % 12 + 1, 1)


def calendar_weeks(month: date) -> list[list[date]]:
    """month의 달력 주 목록 (일요일 시작, 앞뒤 달 날짜 포함)."""
    return calendar.Calendar(firstweekday=6).monthdatescalendar(month.year, month.month)
