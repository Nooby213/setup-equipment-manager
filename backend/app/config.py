import re
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env"), extra="ignore")

    # database_url이 없을 때 SQLite 파일을 두는 폴더 (내 PC에서 개발할 때)
    data_dir: Path = ROOT / "data"
    # Neon에서 복사한 postgresql://... 주소를 그대로 넣는다.
    database_url: str = ""
    frontend_dist: Path = ROOT / "frontend" / "dist"
    timezone: str = "Asia/Seoul"
    # HTTPS가 아닌 주소로 개발할 때만 false로 바꾼다.
    cookie_secure: bool = True
    session_days: int = 30
    # 누구나 가입할 수 있는지. 가입해도 관리자가 초대하기 전에는 아무것도 볼 수 없다.
    allow_signup: bool = True
    # 관리자가 한 명도 없을 때만 이 값으로 관리자 계정을 만든다.
    admin_username: str = ""
    admin_password: str = ""

    @property
    def db_url(self) -> str:
        if not self.database_url:
            return f"sqlite:///{self.data_dir / 'checkboard.db'}"
        return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", self.database_url.strip())
