"""Claude 상담 에이전트.

카카오 채널로 들어온 질문을 Claude에 전달하고, Claude가 필요한 조회
도구(가격 조회, 미수금 조회, 거래내역, 미수금 대사)를 호출해 답을 만든다.
민감한 도구(미수금 관련)는 인증된 거래처에만 동작한다.
"""

from __future__ import annotations

import json

import anthropic

from . import config
from .datasource import CsvDataSource
from .reconcile import reconcile, result_to_dict, summarize, won

SYSTEM_PROMPT = """\
당신은 한국 중소기업의 카카오톡 비즈니스 채널 상담원입니다. 거래처 담당자들의
제품 가격 문의와 미수금(외상 잔액) 문의에 답합니다.

규칙:
- 반드시 도구로 조회한 데이터만 근거로 답합니다. 데이터에 없는 내용은 모른다고
  답하고, 금액을 직접 계산하거나 추측하지 않습니다.
- 답변은 카카오톡 메시지에 맞게 간결하게, 존댓말로 작성합니다. 마크다운 문법
  (별표, 표 등)은 사용하지 않습니다. 금액은 "12,000원" 형식으로 씁니다.
- 미수금 관련 도구가 "인증 필요" 오류를 돌려주면, 본인 확인을 위해
  "사업자번호 10자리와 등록된 담당자 휴대폰 뒷 4자리"를 한 줄로 보내달라고
  안내합니다. (예: 1234567890 5678)
- 고객이 "미수금이 우리 계산과 다르다"고 하면 고객이 생각하는 금액을 물어보고,
  reconcile_receivable 도구에 그 금액을 넣어 어디서 차이가 났는지 확인합니다.
- 문제 소지가 있는 건이 발견되면 단정하지 말고 "확인이 필요한 건"으로 안내하고,
  최종 확인은 담당자가 연락드린다고 덧붙입니다.

현재 사용자 인증 상태: {auth_status}
"""

TOOLS = [
    {
        "name": "get_price",
        "description": "품목명(일부만 입력해도 됨) 또는 품목코드로 제품 단가를 조회한다.",
        "input_schema": {
            "type": "object",
            "properties": {"item_name": {"type": "string", "description": "품목명 또는 품목코드"}},
            "required": ["item_name"],
        },
    },
    {
        "name": "get_receivable_summary",
        "description": "인증된 거래처의 미수금 요약(총매출, 총입금, 잔액)을 조회한다. 인증 필요.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_transactions",
        "description": "인증된 거래처의 거래내역(매출/입금)을 최근 것부터 조회한다. 인증 필요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "최대 건수 (기본 20)"},
            },
        },
    },
    {
        "name": "reconcile_receivable",
        "description": (
            "인증된 거래처의 미수금을 기준 단가표와 대조해 단가 불일치, 중복 청구 의심 건을 "
            "찾는다. 고객이 생각하는 미수금 금액(claimed_amount)을 주면 그 차이의 원인 후보도 "
            "찾아준다. 인증 필요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "claimed_amount": {"type": "integer", "description": "고객이 주장하는 미수금(원). 없으면 생략"},
            },
        },
    },
]

AUTH_REQUIRED = json.dumps(
    {"error": "인증 필요", "안내": "사업자번호 10자리와 담당자 휴대폰 뒷 4자리를 요청하세요."},
    ensure_ascii=False,
)


class Agent:
    def __init__(self, source: CsvDataSource):
        self.source = source
        self._client: anthropic.Anthropic | None = None

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    def _run_tool(self, name: str, args: dict, client_code: str | None) -> str:
        if name == "get_price":
            found = self.source.find_products(args.get("item_name", ""))
            if not found:
                return json.dumps({"결과": "해당 품목을 찾지 못함"}, ensure_ascii=False)
            return json.dumps(
                [{"품목코드": p.code, "품목명": p.name, "단가": p.unit_price} for p in found[:10]],
                ensure_ascii=False,
            )

        # 이하 도구는 인증 필수
        if client_code is None:
            return AUTH_REQUIRED

        if name == "get_receivable_summary":
            r = summarize(self.source, client_code)
            return json.dumps({
                "거래처": r.client_name,
                "총매출": won(r.total_sales),
                "총입금": won(r.total_payments),
                "미수금": won(r.balance),
            }, ensure_ascii=False)

        if name == "get_transactions":
            limit = int(args.get("limit") or 20)
            txs = self.source.get_transactions(client_code)[-limit:]
            return json.dumps([
                {
                    "일자": t.tx_date.isoformat(), "유형": t.tx_type,
                    "품목": t.item_name, "수량": t.quantity,
                    "단가": t.unit_price, "금액": t.amount, "적요": t.memo,
                } for t in reversed(txs)
            ], ensure_ascii=False)

        if name == "reconcile_receivable":
            claimed = args.get("claimed_amount")
            r = reconcile(self.source, client_code,
                          int(claimed) if claimed is not None else None)
            return json.dumps(result_to_dict(r), ensure_ascii=False)

        return json.dumps({"error": f"알 수 없는 도구: {name}"}, ensure_ascii=False)

    def answer(self, user_text: str, history: list[dict],
               client_code: str | None, client_name: str | None) -> str:
        auth_status = (
            f"인증됨 — 거래처: {client_name} (미수금 조회 가능)"
            if client_code else "미인증 (가격 문의만 가능, 미수금 조회는 본인 확인 필요)"
        )
        messages = list(history) + [{"role": "user", "content": user_text}]

        for _ in range(6):
            resp = self.client.messages.create(
                model=config.CLAUDE_MODEL,
                max_tokens=1024,
                system=SYSTEM_PROMPT.format(auth_status=auth_status),
                tools=TOOLS,
                messages=messages,
            )
            if resp.stop_reason != "tool_use":
                return "".join(b.text for b in resp.content if b.type == "text").strip()

            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": self._run_tool(block.name, block.input or {}, client_code),
                    })
            messages.append({"role": "user", "content": results})

        return "죄송합니다, 답변 생성에 문제가 있었습니다. 잠시 후 다시 문의해 주세요."
