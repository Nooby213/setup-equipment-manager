"""설비마다 소유자를 두고, 관리자는 계정만 관리하게 한다"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# SQLite에서는 0001이 만든 제약에 이름이 없어서 이 규칙으로 이름을 붙여 찾는다.
NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def old_name_unique() -> str:
    sqlite = op.get_bind().dialect.name == "sqlite"
    return "uq_equipments_name" if sqlite else "equipments_name_key"


def upgrade() -> None:
    op.add_column("equipments", sa.Column("owner_id", sa.String(length=36), nullable=True))
    # 지금까지의 설비는 관리자가 관리하던 것이므로 관리자의 설비가 된다.
    op.execute(
        "UPDATE equipments SET owner_id = COALESCE("
        "(SELECT min(id) FROM users WHERE role = 'owner'), (SELECT min(id) FROM users))"
    )
    # 관리자가 여럿이었으면 나머지는 계속 볼 수 있게 멤버로 넣는다.
    op.execute(
        "INSERT INTO equipment_members (equipment_id, user_id, role, created_at, seen) "
        "SELECT e.id, u.id, 'editor', CURRENT_TIMESTAMP, true FROM equipments e CROSS JOIN users u "
        "WHERE u.role = 'owner' AND u.id <> e.owner_id AND NOT EXISTS (SELECT 1 "
        "FROM equipment_members m WHERE m.equipment_id = e.id AND m.user_id = u.id)"
    )
    with op.batch_alter_table("equipments", naming_convention=NAMING) as batch:
        batch.drop_constraint(old_name_unique(), type_="unique")
        batch.alter_column("owner_id", existing_type=sa.String(length=36), nullable=False)
        batch.create_foreign_key(
            "fk_equipments_owner", "users", ["owner_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_unique_constraint("uq_equipments_owner_name", ["owner_id", "name"])
    op.execute("UPDATE users SET role = 'admin' WHERE role = 'owner'")


def downgrade() -> None:
    # 다른 사람이 같은 이름의 설비를 만들었으면 이름을 먼저 바꿔야 되돌릴 수 있다.
    op.execute("UPDATE users SET role = 'owner' WHERE role = 'admin'")
    with op.batch_alter_table("equipments") as batch:
        batch.drop_constraint("uq_equipments_owner_name", type_="unique")
        batch.drop_constraint("fk_equipments_owner", type_="foreignkey")
        batch.drop_column("owner_id")
        batch.create_unique_constraint("equipments_name_key", ["name"])
