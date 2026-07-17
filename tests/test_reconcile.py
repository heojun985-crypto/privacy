from pathlib import Path

from app.datasource import CsvDataSource
from app.reconcile import reconcile, summarize

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"


def _source():
    return CsvDataSource(SAMPLE)


def test_summary_balance():
    r = summarize(_source(), "C001")
    assert r.total_sales == 4_400_000
    assert r.total_payments == 3_000_000
    assert r.balance == 1_400_000


def test_detects_price_mismatch_and_duplicate():
    r = reconcile(_source(), "C001")
    kinds = {i.kind for i in r.issues}
    assert kinds == {"단가불일치", "중복의심"}

    price_issue = next(i for i in r.issues if i.kind == "단가불일치")
    assert price_issue.amount_delta == 50_000  # (12500-12000) * 100

    dup_issue = next(i for i in r.issues if i.kind == "중복의심")
    assert dup_issue.amount_delta == 175_000


def test_claimed_amount_delta_explained():
    # 고객 주장: 단가 오류(-50,000)와 중복(-175,000)을 뺀 1,175,000원
    r = reconcile(_source(), "C001", claimed_amount=1_175_000)
    assert r.claimed_delta == -225_000
    assert r.delta_explanations  # 원인 후보가 제시되어야 함


def test_clean_client_has_no_issues():
    r = reconcile(_source(), "C002")
    assert r.balance == 0
    assert r.issues == []


def test_auth_lookup():
    s = _source()
    c = s.find_client_by_credentials("123-45-67890", "5678")
    assert c is not None and c.code == "C001"
    assert s.find_client_by_credentials("123-45-67890", "0000") is None
