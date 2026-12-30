"""닉네임, 권한, 동시 수정 확인용 버전"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("nickname", sa.String(length=50), nullable=True))
    op.add_column("users", sa.Column("role", sa.String(length=10), nullable=True))
    # 권한이 생기기 전의 계정은 모두 전체 권한이 있었으므로 관리자로 둔다.
    op.execute("UPDATE users SET nickname = username, role = 'owner'")
    with op.batch_alter_table("users") as batch:
        batch.alter_column("nickname", existing_type=sa.String(length=50), nullable=False)
        batch.create_unique_constraint("uq_users_nickname", ["nickname"])
    for table in ("issues", "work_logs"):
        op.add_column(table, sa.Column("version", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    for table in ("issues", "work_logs"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("version")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_nickname", type_="unique")
        batch.drop_column("role")
        batch.drop_column("nickname")
