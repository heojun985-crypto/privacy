"""거래 데이터 소스.

지금은 '얼마에요'에서 엑셀로 내려받아 CSV로 저장한 파일을 읽는다.
아이퀘스트 API(인증 ID/Key) 발급이 완료되면 CsvDataSource와 같은
인터페이스를 가진 IquestApiDataSource를 구현해 교체하면 된다.

CSV 스키마 (sample_data/ 참고):
  products.csv     품목코드,품목명,단가
  clients.csv      거래처코드,거래처명,사업자번호,담당자전화
  transactions.csv 일자,거래처코드,유형,품목코드,품목명,수량,단가,금액,적요
                   (유형: 매출 | 입금)
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass
class Product:
    code: str
    name: str
    unit_price: int


@dataclass
class Client:
    code: str
    name: str
    biz_no: str          # 사업자번호 (숫자만)
    contact_phone: str   # 담당자 전화 (숫자만)


@dataclass
class Transaction:
    tx_date: date
    client_code: str
    tx_type: str         # "매출" 또는 "입금"
    item_code: str
    item_name: str
    quantity: int
    unit_price: int
    amount: int
    memo: str


def _digits(s: str) -> str:
    return "".join(ch for ch in s if ch.isdigit())


class CsvDataSource:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self._load()

    def _load(self) -> None:
        self.products: list[Product] = []
        with open(self.data_dir / "products.csv", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                self.products.append(Product(
                    code=row["품목코드"].strip(),
                    name=row["품목명"].strip(),
                    unit_price=int(_digits(row["단가"]) or 0),
                ))

        self.clients: dict[str, Client] = {}
        with open(self.data_dir / "clients.csv", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                c = Client(
                    code=row["거래처코드"].strip(),
                    name=row["거래처명"].strip(),
                    biz_no=_digits(row["사업자번호"]),
                    contact_phone=_digits(row["담당자전화"]),
                )
                self.clients[c.code] = c

        self.transactions: list[Transaction] = []
        with open(self.data_dir / "transactions.csv", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                self.transactions.append(Transaction(
                    tx_date=date.fromisoformat(row["일자"].strip()),
                    client_code=row["거래처코드"].strip(),
                    tx_type=row["유형"].strip(),
                    item_code=row.get("품목코드", "").strip(),
                    item_name=row.get("품목명", "").strip(),
                    quantity=int(_digits(row.get("수량", "")) or 0),
                    unit_price=int(_digits(row.get("단가", "")) or 0),
                    amount=int(_digits(row["금액"]) or 0),
                    memo=row.get("적요", "").strip(),
                ))
        self.transactions.sort(key=lambda t: t.tx_date)

    def reload(self) -> None:
        """CSV 파일을 새로 올린 뒤 재적재할 때 호출."""
        self._load()

    # ---- 조회 ----

    def find_products(self, query: str) -> list[Product]:
        q = query.strip().lower().replace(" ", "")
        return [p for p in self.products
                if q in p.name.lower().replace(" ", "") or q == p.code.lower()]

    def get_client(self, code: str) -> Client | None:
        return self.clients.get(code)

    def find_client_by_credentials(self, biz_no: str, phone_last4: str) -> Client | None:
        biz = _digits(biz_no)
        last4 = _digits(phone_last4)[-4:]
        for c in self.clients.values():
            if c.biz_no == biz and c.contact_phone.endswith(last4):
                return c
        return None

    def get_transactions(self, client_code: str) -> list[Transaction]:
        return [t for t in self.transactions if t.client_code == client_code]

    def price_map(self) -> dict[str, int]:
        return {p.code: p.unit_price for p in self.products}
