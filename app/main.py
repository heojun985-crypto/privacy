"""카카오 i 오픈빌더 스킬 서버.

카카오 비즈니스 채널 → 오픈빌더 챗봇 → (이 서버 /skill) → Claude → 답변.

- 오픈빌더 스킬은 5초 안에 응답해야 하므로, 시간이 걸리는 답변은
  * KAKAO_USE_CALLBACK=true  : AI 챗봇 콜백(callbackUrl)으로 나중에 전송
  * KAKAO_USE_CALLBACK=false : 답변을 백그라운드에서 완성해 두고, 사용자가
    다음 메시지를 보내면 이어서 전달
"""

from __future__ import annotations

import asyncio
import logging
import re

import httpx
from fastapi import FastAPI, Request

from . import config
from .agent import Agent
from .datasource import CsvDataSource
from .kakao import callback_response, simple_text
from .store import Store

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("kakao-bot")

app = FastAPI(title="Kakao ERP 상담봇")
source = CsvDataSource(config.DATA_DIR)
store = Store(config.DB_PATH)
agent = Agent(source)

# 사용자별로 아직 전달하지 못한 답변 (sync 모드에서 5초 초과 시)
_pending: dict[str, asyncio.Task] = {}

# "1234567890 5678" 형태의 본인 확인 입력
_VERIFY_RE = re.compile(r"(\d{3}-?\d{2}-?\d{5})\s+(\d{4})\b")

VERIFY_GUIDE = (
    "미수금 조회를 위해 본인 확인이 필요합니다.\n"
    "사업자번호 10자리와 등록된 담당자 휴대폰 뒷 4자리를 한 줄로 보내주세요.\n"
    "예) 1234567890 5678"
)


def _try_verify(user_id: str, utterance: str) -> str | None:
    """본인 확인 입력이면 처리하고 안내 문구를 돌려준다. 아니면 None."""
    m = _VERIFY_RE.search(utterance)
    if not m:
        return None
    client = source.find_client_by_credentials(m.group(1), m.group(2))
    if client is None:
        return ("입력하신 정보와 일치하는 거래처를 찾지 못했습니다.\n"
                "사업자번호와 담당자 휴대폰 뒷 4자리를 다시 확인해 주세요.")
    store.set_verified_client(user_id, client.code)
    return (f"{client.name} 담당자님, 본인 확인이 완료되었습니다.\n"
            "이제 미수금 확인과 거래내역 조회가 가능합니다. 무엇을 도와드릴까요?")


def _generate_answer(user_id: str, utterance: str) -> str:
    client_code = store.get_verified_client(user_id)
    client = source.get_client(client_code) if client_code else None
    history = store.recent_messages(user_id, limit=10)
    answer = agent.answer(utterance, history, client_code,
                          client.name if client else None)
    store.append_message(user_id, "user", utterance)
    store.append_message(user_id, "assistant", answer)
    return answer


async def _post_callback(callback_url: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.post(callback_url, json=simple_text(text))
        log.info("callback POST %s -> %s", callback_url, r.status_code)


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/reload")
async def reload_data():
    """CSV 파일을 새로 올린 뒤 호출하면 데이터를 재적재한다."""
    source.reload()
    return {"ok": True, "clients": len(source.clients),
            "products": len(source.products),
            "transactions": len(source.transactions)}


@app.post("/skill")
async def skill(request: Request):
    body = await request.json()
    user_req = body.get("userRequest", {})
    utterance = (user_req.get("utterance") or "").strip()
    user_id = user_req.get("user", {}).get("id", "unknown")
    callback_url = user_req.get("callbackUrl")

    log.info("user=%s utterance=%r", user_id, utterance)

    if utterance in ("인증해제", "로그아웃"):
        store.clear_verification(user_id)
        return simple_text("인증이 해제되었습니다. 미수금 조회 시 다시 본인 확인이 필요합니다.")

    verify_msg = _try_verify(user_id, utterance)
    if verify_msg is not None:
        return simple_text(verify_msg)

    # 이전 턴에서 5초를 넘겨 보관해 둔 답변이 있으면 먼저 전달
    prev = _pending.pop(user_id, None)
    if prev is not None:
        if prev.done():
            return simple_text(prev.result())
        _pending[user_id] = prev
        return simple_text("아직 확인 중입니다. 잠시 후 다시 메시지를 보내주세요.")

    task = asyncio.create_task(asyncio.to_thread(_generate_answer, user_id, utterance))

    if config.KAKAO_USE_CALLBACK and callback_url:
        async def _finish():
            try:
                text = await task
            except Exception:
                log.exception("answer generation failed")
                text = "죄송합니다, 처리 중 오류가 발생했습니다. 잠시 후 다시 문의해 주세요."
            await _post_callback(callback_url, text)

        asyncio.create_task(_finish())
        return callback_response("문의하신 내용을 확인하고 있습니다. 잠시만 기다려 주세요.")

    try:
        text = await asyncio.wait_for(asyncio.shield(task), timeout=config.SYNC_TIMEOUT_SECONDS)
        return simple_text(text)
    except asyncio.TimeoutError:
        _pending[user_id] = task
        return simple_text("확인하는 데 시간이 조금 걸리고 있습니다.\n"
                           "잠시 후 아무 메시지나 보내주시면 결과를 알려드릴게요.")
    except Exception:
        log.exception("answer generation failed")
        return simple_text("죄송합니다, 처리 중 오류가 발생했습니다. 잠시 후 다시 문의해 주세요.")
