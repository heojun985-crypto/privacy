"""카카오 i 오픈빌더 스킬 응답 포맷 헬퍼."""

from __future__ import annotations


def simple_text(text: str) -> dict:
    return {
        "version": "2.0",
        "template": {"outputs": [{"simpleText": {"text": text}}]},
    }


def callback_response(waiting_text: str) -> dict:
    """AI 챗봇 콜백 사용 시의 즉시 응답. 실제 답변은 callbackUrl로 POST한다."""
    return {
        "version": "2.0",
        "useCallback": True,
        "data": {"text": waiting_text},
    }
