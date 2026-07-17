"""미수금 대사(對査) 로직.

금액 계산은 전부 이 모듈(파이썬 코드)에서 수행하고,
Claude는 결과를 설명하는 역할만 맡는다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .datasource import CsvDataSource, Transaction


def won(n: int) -> str:
    return f"{n:,}원"


@dataclass
class Issue:
    kind: str        # 단가불일치 | 중복의심
    description: str
    amount_delta: int  # 이 문제로 인해 장부 미수금이 (기준 대비) 얼마나 커졌는지


@dataclass
class ReconcileResult:
    client_name: str
    total_sales: int = 0
    total_payments: int = 0
    balance: int = 0            # 장부상 미수금 = 매출 - 입금
    issues: list[Issue] = field(default_factory=list)
    claimed_amount: int | None = None
    claimed_delta: int | None = None   # 고객 주장 금액 - 장부 금액
    delta_explanations: list[str] = field(default_factory=list)


def summarize(source: CsvDataSource, client_code: str) -> ReconcileResult:
    client = source.get_client(client_code)
    txs = source.get_transactions(client_code)
    r = ReconcileResult(client_name=client.name if client else client_code)
    r.total_sales = sum(t.amount for t in txs if t.tx_type == "매출")
    r.total_payments = sum(t.amount for t in txs if t.tx_type == "입금")
    r.balance = r.total_sales - r.total_payments
    return r


def reconcile(source: CsvDataSource, client_code: str,
              claimed_amount: int | None = None) -> ReconcileResult:
    r = summarize(source, client_code)
    txs = source.get_transactions(client_code)
    prices = source.price_map()

    # 1) 기준 단가와 다른 단가로 청구된 매출 건
    for t in txs:
        if t.tx_type != "매출" or not t.item_code:
            continue
        std = prices.get(t.item_code)
        if std is None or t.quantity <= 0:
            continue
        if t.unit_price != std:
            delta = (t.unit_price - std) * t.quantity
            r.issues.append(Issue(
                kind="단가불일치",
                description=(
                    f"{t.tx_date} {t.item_name} {t.quantity}개가 "
                    f"기준 단가 {won(std)}이 아닌 {won(t.unit_price)}로 청구됨 "
                    f"(차액 {won(delta)})"
                ),
                amount_delta=delta,
            ))

    # 2) 같은 날짜/품목/수량/금액의 매출 건 중복 (이중 청구 의심)
    keys = Counter(
        (t.tx_date, t.tx_type, t.item_code, t.quantity, t.amount)
        for t in txs if t.tx_type == "매출"
    )
    for (d, _ty, code, qty, amount), n in keys.items():
        if n > 1:
            name = next(t.item_name for t in txs
                        if t.tx_date == d and t.item_code == code and t.amount == amount)
            r.issues.append(Issue(
                kind="중복의심",
                description=(
                    f"{d} {name} {qty}개 {won(amount)} 매출이 {n}건 기록됨 "
                    f"(이중 청구라면 {won(amount * (n - 1))} 과다)"
                ),
                amount_delta=amount * (n - 1),
            ))

    # 3) 고객이 주장하는 금액과 장부 금액의 차이 설명 시도
    if claimed_amount is not None:
        r.claimed_amount = claimed_amount
        r.claimed_delta = claimed_amount - r.balance
        gap = abs(r.claimed_delta)
        if gap == 0:
            r.delta_explanations.append("고객 주장 금액과 장부 미수금이 일치합니다.")
        else:
            issue_total = sum(i.amount_delta for i in r.issues)
            if issue_total and abs(r.claimed_delta + issue_total) < abs(r.claimed_delta):
                r.delta_explanations.append(
                    f"발견된 문제 건들의 합계 {won(issue_total)}가 차이의 원인일 수 있습니다."
                )
            # 차이 금액과 정확히 일치하는 단일 거래(누락/이중 반영 의심)
            for t in txs:
                if t.amount == gap:
                    r.delta_explanations.append(
                        f"{t.tx_date} {t.tx_type} {won(t.amount)}"
                        f"({t.item_name or t.memo}) 건이 차이 금액과 정확히 일치합니다. "
                        f"이 건의 반영 여부를 확인하세요."
                    )
    return r


def result_to_dict(r: ReconcileResult) -> dict:
    return {
        "거래처": r.client_name,
        "총매출": r.total_sales,
        "총입금": r.total_payments,
        "장부상_미수금": r.balance,
        "발견된_문제": [
            {"유형": i.kind, "내용": i.description, "차액": i.amount_delta}
            for i in r.issues
        ],
        "고객_주장_금액": r.claimed_amount,
        "주장_금액과의_차이": r.claimed_delta,
        "차이_원인_후보": r.delta_explanations,
    }
