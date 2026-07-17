import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5")
DATA_DIR = Path(os.getenv("DATA_DIR") or BASE_DIR / "sample_data")
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "bot.db"))
KAKAO_USE_CALLBACK = os.getenv("KAKAO_USE_CALLBACK", "false").lower() == "true"

# 스킬 서버는 5초 안에 응답해야 한다. 콜백을 쓰지 않는 경우
# 이 시간 안에 답을 못 만들면 안내 문구로 대체한다.
SYNC_TIMEOUT_SECONDS = float(os.getenv("SYNC_TIMEOUT_SECONDS", "4.2"))
