import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# 시각은 모두 설정된 시간대(기본 Asia/Seoul)의 현지 시각으로 저장한다.
# 보고서가 '그날' 기준이라 날짜 비교를 단순하게 하기 위함이다.

# 보고서의 기본 근무 시간
DEFAULT_HOURS = ("08:00", "17:00")


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    nickname: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    # admin(관리자)은 계정을 관리한다. 설비 권한과는 상관없다.
    role: Mapped[str | None] = mapped_column(String(10))


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Equipment(Base):
    """만든 사람(owner)이 관리하고, 다른 사람은 EquipmentMember로 초대받아야 본다."""

    __tablename__ = "equipments"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(default=0)
    owner: Mapped[User] = relationship()
    units: Mapped[list["Unit"]] = relationship(
        back_populates="equipment", order_by="Unit.number", passive_deletes=True
    )
    template: Mapped[list["Item"]] = relationship(order_by="Item.position", viewonly=True)


class EquipmentMember(Base):
    """설비에 초대된 사람. 소유자는 여기에 넣지 않는다."""

    __tablename__ = "equipment_members"
    equipment_id: Mapped[str] = mapped_column(
        ForeignKey("equipments.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(10))  # editor(편집) / viewer(보기)
    invited_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    # 초대받은 사람이 알림을 확인했는지
    seen: Mapped[bool] = mapped_column(default=False)


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (UniqueConstraint("equipment_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipments.id", ondelete="CASCADE"))
    number: Mapped[int]
    due_on: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    equipment: Mapped[Equipment] = relationship(back_populates="units")
    items: Mapped[list["Item"]] = relationship(order_by="Item.position", viewonly=True)
    issues: Mapped[list["Issue"]] = relationship(back_populates="unit", passive_deletes=True)


class Item(Base):
    """체크리스트 항목. unit_id가 있으면 호기 항목, equipment_id가 있으면 설비 템플릿 항목."""

    __tablename__ = "items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    unit_id: Mapped[str | None] = mapped_column(
        ForeignKey("units.id", ondelete="CASCADE"), index=True
    )
    equipment_id: Mapped[str | None] = mapped_column(
        ForeignKey("equipments.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(default=0)
    name: Mapped[str] = mapped_column(String(200))
    # 최하위 항목에서만 의미가 있다. 상위 항목의 상태는 tree.py에서 계산한다.
    state: Mapped[str] = mapped_column(String(10), default="None")
    state_at: Mapped[datetime | None] = mapped_column(DateTime)


class Issue(Base):
    __tablename__ = "issues"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.id", ondelete="CASCADE"), index=True)
    # 항목이 삭제돼도 기록은 남아야 하므로 외래 키를 걸지 않고 이름을 같이 저장한다.
    item_id: Mapped[str | None] = mapped_column(String(36))
    item_name: Mapped[str] = mapped_column(String(500), default="")
    occurred_on: Mapped[date] = mapped_column(Date, index=True)
    symptom: Mapped[str] = mapped_column(Text)
    cause: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="")
    resolved: Mapped[bool] = mapped_column(default=False)
    resolved_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    # 다른 사람이 먼저 고친 내용을 모르고 덮어쓰지 않도록, 저장할 때마다 1씩 늘어난다.
    version: Mapped[int] = mapped_column()
    __mapper_args__ = {"version_id_col": version}
    unit: Mapped[Unit] = relationship(back_populates="issues")
    photos: Mapped[list["Photo"]] = relationship(order_by="Photo.position", passive_deletes=True)


class Photo(Base):
    __tablename__ = "photos"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issue_id: Mapped[str] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(default=0)
    # WPF에서 가져온 기록은 사진 파일이 나중에 올라오므로 그 전까지 stored=False다.
    source_name: Mapped[str] = mapped_column(String(300), default="", index=True)
    stored: Mapped[bool] = mapped_column(default=True)


class PhotoFile(Base):
    """사진 내용. 배포 서버의 디스크는 재시작하면 지워지므로 DB에 넣는다."""

    __tablename__ = "photo_files"
    photo_id: Mapped[str] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), primary_key=True
    )
    thumb: Mapped[bool] = mapped_column(primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class WorkLog(Base):
    __tablename__ = "work_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    date: Mapped[date] = mapped_column(Date, index=True)
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipments.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(50))
    units: Mapped[list[int]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    version: Mapped[int] = mapped_column()
    __mapper_args__ = {"version_id_col": version}


class DayInfo(Base):
    """보고서의 근무 시간과 직접 수정본. 사람마다 보이는 설비가 달라서 따로 저장한다."""

    __tablename__ = "day_infos"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    start: Mapped[str] = mapped_column(String(5), default=DEFAULT_HOURS[0])
    end: Mapped[str] = mapped_column(String(5), default=DEFAULT_HOURS[1])
    edited_report: Mapped[str | None] = mapped_column(Text)
