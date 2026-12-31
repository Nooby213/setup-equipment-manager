"""초대를 설비 단위로 나누고, 일일 보고서의 시간과 직접 수정본을 사람마다 따로 둔다"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_members",
        sa.Column("equipment_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("invited_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("seen", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["equipment_id"], ["equipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("equipment_id", "user_id"),
    )
    op.create_index("ix_equipment_members_user_id", "equipment_members", ["user_id"])
    # 전체를 함께 보던 사람은 지금 있는 모든 설비의 멤버로 옮긴다.
    op.execute(
        "INSERT INTO equipment_members (equipment_id, user_id, role, created_at, seen) "
        "SELECT e.id, u.id, u.role, CURRENT_TIMESTAMP, true FROM equipments e CROSS JOIN users u "
        "WHERE u.role IN ('editor', 'viewer')"
    )
    op.execute("UPDATE users SET role = NULL WHERE role <> 'owner'")

    # 지금까지의 보고서는 모든 설비가 들어 있으므로 관리자에게만 남긴다.
    op.rename_table("day_infos", "day_infos_old")
    op.create_table(
        "day_infos",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("start", sa.String(length=5), nullable=False),
        sa.Column("end", sa.String(length=5), nullable=False),
        sa.Column("edited_report", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "date", name="pk_day_infos"),
    )
    op.execute(
        'INSERT INTO day_infos (user_id, date, start, "end", edited_report) '
        'SELECT u.id, d.date, d.start, d."end", d.edited_report '
        "FROM day_infos_old d CROSS JOIN users u WHERE u.role = 'owner'"
    )
    op.drop_table("day_infos_old")


def downgrade() -> None:
    op.rename_table("day_infos", "day_infos_new")
    op.create_table(
        "day_infos",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("start", sa.String(length=5), nullable=False),
        sa.Column("end", sa.String(length=5), nullable=False),
        sa.Column("edited_report", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("date"),
    )
    op.execute(
        'INSERT INTO day_infos (date, start, "end", edited_report) '
        'SELECT d.date, d.start, d."end", d.edited_report FROM day_infos_new d '
        "WHERE d.user_id = (SELECT min(id) FROM users WHERE role = 'owner')"
    )
    op.drop_table("day_infos_new")
    # 전체 권한으로 넓히지 않는다. 필요한 사람은 다시 초대한다.
    op.drop_index("ix_equipment_members_user_id", "equipment_members")
    op.drop_table("equipment_members")
