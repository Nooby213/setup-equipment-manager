"""WPF 버전의 data.json 가져오기와, 같은 형식으로 설비 하나의 템플릿만 주고받기.

전체 가져오기는 이미 있는 호기(번호 기준)를 건드리지 않고, 내용이 다른 템플릿은 replace일 때만
바꾸므로 여러 번 실행해도 안전하다.
사진 파일은 이름만 먼저 기록하고, 이후 /api/import/photos 로 하나씩 올린다.
"""

import json
import re
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .models import DayInfo, Equipment, Issue, Item, Photo, Unit, WorkLog
from .tree import DOING, DONE, NONE, Node, build

MAX_DEPTH = 50


class InvalidData(ValueError):
    pass


def _get(obj: dict, key: str, kind, default):
    value = obj.get(key)
    if value is None:
        return default
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise InvalidData(f"'{key}' 값의 형식이 다릅니다.")
    return value


def _datetime(value, tz: ZoneInfo) -> datetime | None:
    if not value:
        return None
    # .NET은 소수점 7자리까지 적으므로 6자리로 줄인다.
    text = re.sub(r"(\.\d{6})\d+", r"\1", str(value))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as e:
        raise InvalidData(f"'{value}'은(는) 날짜로 읽을 수 없습니다.") from e
    return parsed.astimezone(tz).replace(tzinfo=None) if parsed.tzinfo else parsed


def _items(
    db: Session, nodes: list, owner: dict, tz: ZoneInfo, ids: dict, parent=None, path="", depth=0
) -> None:
    if depth > MAX_DEPTH:
        raise InvalidData("항목이 너무 깊습니다.")
    for position, node in enumerate(nodes):
        children = _get(node, "Children", list, [])
        state = node.get("State") or NONE
        state = {0: NONE, 1: DOING, 2: DONE}.get(state, state)
        if state not in (NONE, DOING, DONE):
            raise InvalidData(f"알 수 없는 상태입니다: {state}")
        if children:
            state = NONE
        item = Item(
            id=str(uuid.uuid4()),
            **owner,
            parent_id=parent,
            position=position,
            name=_get(node, "Name", str, "")[:200],
            state=state,
            state_at=None if state == NONE else _datetime(node.get("StateAt"), tz),
        )
        db.add(item)
        db.flush()
        full = path + item.name
        ids[node.get("Id")] = (item.id, full)
        _items(db, children, owner, tz, ids, item.id, full + " > ", depth + 1)


@contextmanager
def _open(raw: bytes):
    """파일을 읽어 넘겨주고, 쓰는 도중 구조가 달라서 난 오류를 InvalidData로 바꾼다."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise InvalidData("JSON 파일을 읽을 수 없습니다.") from e
    if not isinstance(data, dict) or "Equipments" not in data:
        raise InvalidData("CheckBoard의 data.json 파일이 아닙니다.")
    try:
        yield data
    except InvalidData:
        raise
    except (AttributeError, TypeError, KeyError, ValueError) as e:
        raise InvalidData("data.json의 구조가 예상과 다릅니다.") from e


def import_data(
    db: Session, raw: bytes, tz: ZoneInfo, now: datetime, user_id: str, replace: bool = False
) -> dict:
    """user_id의 설비와 보고서로 넣는다. 초대받은 다른 사람의 설비는 건드리지 않는다."""
    with _open(raw) as data:
        return _import(db, data, tz, now, user_id, replace)


def export_template(name: str, nodes: list[Node]) -> dict:
    def view(node: Node) -> dict:
        return {"Name": node.item.name, "State": NONE, "Children": [view(c) for c in node.children]}

    return {"Equipments": [{"Name": name, "Template": [view(n) for n in nodes]}]}


def import_template(db: Session, raw: bytes, eq: Equipment, tz: ZoneInfo) -> str:
    """설비의 템플릿을 파일에 있는 것으로 바꾸고, 파일에서 쓴 설비 이름을 돌려준다."""
    with _open(raw) as data:
        found = {
            _get(src, "Name", str, "").strip(): template
            for src in _get(data, "Equipments", list, [])
            if (template := _get(src, "Template", list, []))
        }
        if not found:
            raise InvalidData("파일에 템플릿이 있는 설비가 없습니다.")
        # 이름이 같은 설비가 먼저다. 없으면 하나뿐일 때만 다른 설비의 템플릿을 쓴다.
        name = next((n for n in found if n.lower() == eq.name.lower()), None)
        if name is None:
            if len(found) > 1:
                raise InvalidData(f"파일에 '{eq.name}' 설비가 없습니다. ({', '.join(found)})")
            name = next(iter(found))
        _set_template(db, eq, found[name], tz)
        return name


def _set_template(db: Session, eq: Equipment, nodes: list, tz: ZoneInfo) -> None:
    mine = Item.equipment_id == eq.id
    db.execute(delete(Item).where(mine))
    _items(db, nodes, {"equipment_id": eq.id}, tz, {})
    db.execute(update(Item).where(mine).values(state=NONE, state_at=None))


def _names(nodes: list[Node]) -> list:
    return [(n.item.name, _names(n.children)) for n in nodes]


def _file_names(nodes: list) -> list:
    return [
        (_get(n, "Name", str, "")[:200], _file_names(_get(n, "Children", list, []))) for n in nodes
    ]


def _import(
    db: Session, data: dict, tz: ZoneInfo, now: datetime, user_id: str, replace: bool
) -> dict:
    result = {
        "equipments": 0,
        "templates": 0,
        "units": 0,
        "issues": 0,
        "logs": 0,
        "days": 0,
        "skipped_units": 0,
        # 이미 있던 템플릿과 파일의 내용이 다른 설비 이름
        "replaced_templates": [],
        "skipped_templates": [],
    }
    equipment_ids: dict[str, str] = {}
    mine = Equipment.owner_id == user_id
    existing = {e.name.lower(): e for e in db.scalars(select(Equipment).where(mine))}
    position = db.scalar(select(func.max(Equipment.position)).where(mine))
    position = -1 if position is None else position

    for src in _get(data, "Equipments", list, []):
        name = _get(src, "Name", str, "").strip()[:100]
        if not name:
            raise InvalidData("이름이 없는 설비가 있습니다.")
        eq = existing.get(name.lower())
        if eq is None:
            position += 1
            eq = Equipment(owner_id=user_id, name=name, position=position)
            db.add(eq)
            db.flush()
            existing[name.lower()] = eq
            result["equipments"] += 1
        equipment_ids[src.get("Id")] = eq.id
        if template := _get(src, "Template", list, []):
            current = build(db.scalars(select(Item).where(Item.equipment_id == eq.id)))
            if not current:
                _set_template(db, eq, template, tz)
                result["templates"] += 1
            elif _names(current) != _file_names(template):
                if replace:
                    _set_template(db, eq, template, tz)
                result["replaced_templates" if replace else "skipped_templates"].append(eq.name)

        numbers = set(db.scalars(select(Unit.number).where(Unit.equipment_id == eq.id)))
        for u in _get(src, "Units", list, []):
            number = _get(u, "Number", int, 0)
            if number < 1:
                raise InvalidData("호기 번호가 올바르지 않습니다.")
            if number in numbers:
                result["skipped_units"] += 1
                continue
            numbers.add(number)
            unit = Unit(
                equipment_id=eq.id,
                number=number,
                updated_at=_datetime(u.get("UpdatedAt"), tz) or now,
            )
            db.add(unit)
            db.flush()
            ids: dict = {}
            _items(db, _get(u, "Items", list, []), {"unit_id": unit.id}, tz, ids)
            result["units"] += 1
            for i in _get(u, "Issues", list, []):
                # 원래 순서를 유지하도록 생성 시각을 조금씩 늦춘다.
                _issue(db, i, unit, ids, tz, now + timedelta(microseconds=result["issues"]))
                result["issues"] += 1

    for n, log in enumerate(_get(data, "Logs", list, [])):
        created = now + timedelta(microseconds=n)
        result["logs"] += _log(db, log, equipment_ids, tz, created)

    for key, day in _get(data, "Days", dict, {}).items():
        when = date.fromisoformat(key)
        start = _get(day, "Start", str, "08:00")[:5]
        end = _get(day, "End", str, "18:00")[:5]
        edited = _get(day, "EditedReport", str, None)
        # WPF는 날짜를 보기만 해도 기본값(08:00~18:00)을 저장하므로 의미 있는 날만 가져온다.
        if db.get(DayInfo, (user_id, when)) or (start, end, edited) == ("08:00", "18:00", None):
            continue
        edited = edited.replace("\r\n", "\n") if edited is not None else None
        db.add(DayInfo(user_id=user_id, date=when, start=start, end=end, edited_report=edited))
        result["days"] += 1
    db.flush()
    return result


def _issue(db: Session, src: dict, unit: Unit, ids: dict, tz: ZoneInfo, now: datetime) -> None:
    item_id, item_name = ids.get(src.get("ItemId"), (None, ""))
    if src.get("ItemId") and not item_id:
        # 이미 삭제된 항목: 이름만 남긴다.
        item_id = str(uuid.uuid4())
    occurred = _datetime(src.get("OccurredOn"), tz)
    resolved = _get(src, "Resolved", bool, False)
    resolved_on = _datetime(src.get("ResolvedOn"), tz)
    issue = Issue(
        unit_id=unit.id,
        item_id=item_id,
        item_name=(_get(src, "ItemName", str, "") or item_name)[:500],
        occurred_on=(occurred or now).date(),
        symptom=_get(src, "Symptom", str, ""),
        cause=_get(src, "Cause", str, ""),
        action=_get(src, "Action", str, ""),
        resolved=resolved,
        resolved_on=resolved_on.date() if resolved and resolved_on else None,
        created_at=now,
    )
    db.add(issue)
    db.flush()
    for position, name in enumerate(_get(src, "Photos", list, [])):
        db.add(
            Photo(issue_id=issue.id, position=position, source_name=str(name)[:300], stored=False)
        )


def _log(db: Session, src: dict, equipment_ids: dict, tz: ZoneInfo, now: datetime) -> bool:
    equipment_id = equipment_ids.get(src.get("EquipmentId"))
    when = _datetime(src.get("Date"), tz)
    if not equipment_id or not when:
        return False
    log = WorkLog(
        date=when.date(),
        equipment_id=equipment_id,
        category=_get(src, "Category", str, "")[:50],
        units=[int(n) for n in _get(src, "Units", list, [])],
        text=_get(src, "Text", str, ""),
        created_at=now,
    )
    same = db.scalars(
        select(WorkLog).where(
            WorkLog.date == log.date,
            WorkLog.equipment_id == equipment_id,
            WorkLog.category == log.category,
            WorkLog.text == log.text,
        )
    )
    if any(x.units == log.units for x in same):
        return False
    db.add(log)
    db.flush()
    return True
