"""계정 관리: python -m app.cli set-password <아이디>  (없는 아이디면 새로 만든다)"""

import argparse
import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import set_password
from .config import Settings
from .db import make_engine, migrate
from .deps import OWNER
from .models import User


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["set-password"])
    parser.add_argument("username")
    args = parser.parse_args()
    password = getpass.getpass("비밀번호: ")
    if password != getpass.getpass("한 번 더: "):
        sys.exit("비밀번호가 서로 다릅니다.")
    settings = Settings()
    if not settings.database_url:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    migrate(engine)
    try:
        with Session(engine) as db, db.begin():
            user = set_password(db, args.username, password)
            # 관리자가 아직 없으면 이 계정이 관리자가 된다. 다른 계정은 앱에서 초대한다.
            if not db.scalar(select(func.count(User.id)).where(User.role == OWNER)):
                user.role = OWNER
    except ValueError as e:
        sys.exit(str(e))
    print("저장했습니다.")


if __name__ == "__main__":
    main()
