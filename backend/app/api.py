import re
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from . import photos, tree
from .deps import NOT_FOUND, Allowed, CurrentUser, Db, Now, current_user
from .importer import InvalidData, export_template, import_data, import_template
from .models import (
    DEFAULT_HOURS,
    DayInfo,
    Equipment,
    Issue,
    Item,
    Photo,
    Unit,
    WorkLog,
)
from .ranges import format_numbers, parse_numbers
from .report import build_report, in_order

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ItemName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Uuid = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


# ───────── 공통 ─────────

# 데이터는 반드시 Allowed로 찾는다. 초대받은 설비인지, 편집 권한이 있는지를 거기서 확인한다.
router = APIRouter(dependencies=[Depends(current_user)])


CONFLICT = "그사이 다른 사람이 수정했습니다."


def numbers_or_400(text: str) -> list[int]:
    try:
        return parse_numbers(text)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ───────── 화면용 데이터 ─────────


def unit_summary(unit: Unit) -> dict:
    leaves = tree.all_leaves(tree.build(unit.items))
    open_issues = sum(not i.resolved for i in unit.issues)
    return {
        "id": unit.id,
        "number": unit.number,
        "due_on": unit.due_on,
        "status": tree.ISSUE if open_issues else tree.combined_state(leaves),
        "done": sum(x.state == tree.DONE for x in leaves),
        "total": len(leaves),
        "open_issues": open_issues,
        "updated_at": unit.updated_at,
    }


def issue_view(issue: Issue) -> dict:
    return {
        "id": issue.id,
        "version": issue.version,
        "item_id": issue.item_id,
        "item_name": issue.item_name,
        "occurred_on": issue.occurred_on,
        "symptom": issue.symptom,
        "cause": issue.cause,
        "action": issue.action,
        "resolved": issue.resolved,
        "resolved_on": issue.resolved_on,
        "photos": [{"id": p.id, "stored": p.stored} for p in issue.photos],
    }


def unit_view(db: Session, unit: Unit) -> dict:
    db.flush()
    db.expire(unit)
    open_ids = {i.item_id for i in unit.issues if not i.resolved and i.item_id}
    issues = sorted(unit.issues, key=lambda i: (i.occurred_on, i.created_at), reverse=True)
    issues.sort(key=lambda i: i.resolved)
    return {
        **unit_summary(unit),
        "equipment_id": unit.equipment_id,
        "equipment_name": unit.equipment.name,
        "items": [tree.node_view(n, open_ids) for n in tree.build(unit.items)],
        "issues": [issue_view(i) for i in issues],
    }


def unit_changes(template: list[tree.Node], unit: Unit) -> tree.Changes:
    recorded = {i.item_id for i in unit.issues if i.item_id}
    return tree.compare(template, tree.build(unit.items), recorded)


def template_view(db: Session, eq: Equipment) -> dict:
    db.flush()
    db.expire(eq)
    nodes = tree.build(eq.template)
    return {
        "id": eq.id,
        "name": eq.name,
        "items": [tree.node_view(n, set()) for n in nodes],
        "outdated": sum(
            bool(c.added or c.removed) for c in (unit_changes(nodes, u) for u in eq.units)
        ),
        "unit_count": len(eq.units),
    }


def touch(unit: Unit, now: datetime) -> None:
    unit.updated_at = now


# ───────── 설비 ─────────


@router.get("/equipments")
def list_equipments(allowed: Allowed, db: Db):
    roles = allowed.roles()
    rows = db.scalars(
        select(Equipment)
        .where(Equipment.id.in_(roles))
        .options(
            selectinload(Equipment.owner),
            selectinload(Equipment.units).selectinload(Unit.items),
            selectinload(Equipment.units).selectinload(Unit.issues),
            selectinload(Equipment.template),
        )
    )
    return [
        {
            "id": e.id,
            "name": e.name,
            "role": roles[e.id],
            "owner": e.owner.nickname,
            "has_template": bool(e.template),
            "units": [unit_summary(u) for u in e.units],
        }
        for e in in_order(rows, roles)
    ]


class EquipmentBody(BaseModel):
    name: Name


def own_equipments(db: Session, user_id: str) -> list[Equipment]:
    mine = select(Equipment).where(Equipment.owner_id == user_id).order_by(Equipment.position)
    return list(db.scalars(mine))


def check_equipment_name(db: Session, user_id: str, name: str, self_id: str | None = None) -> None:
    for e in own_equipments(db, user_id):
        if e.id != self_id and e.name.lower() == name.lower():
            raise HTTPException(409, "같은 이름의 설비가 있습니다.")


@router.post("/equipments", status_code=201)
def add_equipment(body: EquipmentBody, user: CurrentUser, db: Db):
    """누구나 자기 설비를 만들 수 있다. 만든 사람이 소유자가 된다."""
    check_equipment_name(db, user.id, body.name)
    last = max((e.position for e in own_equipments(db, user.id)), default=-1)
    eq = Equipment(owner_id=user.id, name=body.name, position=last + 1)
    db.add(eq)
    db.commit()
    return {"id": eq.id}


@router.patch("/equipments/{eq_id}", status_code=204)
def rename_equipment(eq_id: str, body: EquipmentBody, allowed: Allowed, db: Db):
    eq = allowed.own_equipment(eq_id)
    check_equipment_name(db, eq.owner_id, body.name, eq_id)
    eq.name = body.name
    db.commit()


class Move(BaseModel):
    direction: Literal[-1, 1]


def swap(rows: list, index: int, direction: int) -> None:
    other = index + direction
    if 0 <= other < len(rows):
        rows[index], rows[other] = rows[other], rows[index]


@router.post("/equipments/{eq_id}/move", status_code=204)
def move_equipment(eq_id: str, body: Move, allowed: Allowed, db: Db):
    eq = allowed.own_equipment(eq_id)
    rows = own_equipments(db, eq.owner_id)
    swap(rows, rows.index(eq), body.direction)
    for i, row in enumerate(rows):
        row.position = i
    db.commit()


@router.delete("/equipments/{eq_id}", status_code=204)
def delete_equipment(eq_id: str, allowed: Allowed, db: Db):
    eq = allowed.own_equipment(eq_id)
    db.delete(eq)
    db.commit()


# ───────── 템플릿 ─────────


@router.get("/equipments/{eq_id}/template")
def get_template(eq_id: str, allowed: Allowed, db: Db):
    return template_view(db, allowed.equipment(eq_id))


class SourceRef(BaseModel):
    """구조를 복제해 올 곳. 호기 또는 설비 템플릿."""

    type: Literal["unit", "template"]
    id: str


def source_nodes(allowed: Allowed, ref: SourceRef) -> list[tree.Node]:
    if ref.type == "unit":
        return tree.build(allowed.unit(ref.id, edit=False).items)
    return tree.build(allowed.equipment(ref.id, edit=False).template)


@router.put("/equipments/{eq_id}/template")
def replace_template(eq_id: str, body: SourceRef, allowed: Allowed, db: Db):
    """현재 템플릿을 선택한 구조로 바꾼다."""
    eq = allowed.equipment(eq_id)
    if body.type == "template" and body.id == eq_id:
        raise HTTPException(400, "자기 자신의 템플릿은 가져올 수 없습니다.")
    source = source_nodes(allowed, body)
    db.execute(delete(Item).where(Item.equipment_id == eq_id))
    clone(db, {"equipment_id": eq_id}, source)
    view = template_view(db, eq)
    db.commit()
    return view


@router.get("/equipments/{eq_id}/template/file")
def download_template(eq_id: str, allowed: Allowed, db: Db):
    eq = allowed.equipment(eq_id)
    name = quote(re.sub(r'[\\/:*?"<>|]', "_", eq.name) + ".template.json", safe="")
    return JSONResponse(
        export_template(eq.name, tree.build(eq.template)),
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
    )


@router.post("/equipments/{eq_id}/template/file")
def upload_template(eq_id: str, file: UploadFile, request: Request, allowed: Allowed, db: Db):
    """현재 템플릿을 파일의 템플릿으로 바꾼다. 기존 호기는 그대로 둔다."""
    eq = allowed.equipment(eq_id)
    try:
        source = import_template(db, file.file.read(), eq, request.app.state.tz)
    except InvalidData as e:
        raise HTTPException(400, f"가져오지 못했습니다. {e}") from e
    db.commit()
    return {"source": source}


@router.get("/equipments/{eq_id}/template/changes")
def preview_template(eq_id: str, allowed: Allowed, db: Db):
    """템플릿을 반영하면 호기마다 무엇이 바뀌는지 미리 보여 준다."""
    eq = allowed.equipment(eq_id)
    source = tree.build(eq.template)
    rows = []
    for unit in eq.units:
        c = unit_changes(source, unit)
        rows.append(
            {
                "id": unit.id,
                "number": unit.number,
                "added": c.added,
                "removed": c.removed,
                "kept": c.kept,
                "reset": c.reset,
            }
        )
    return rows


class ApplyBody(BaseModel):
    unit_ids: list[str]
    # 템플릿에 없는 항목도 지울지. 체크나 문제 기록이 있는 항목은 어느 쪽이든 남긴다.
    remove: bool


@router.post("/equipments/{eq_id}/template/apply")
def apply_template(eq_id: str, body: ApplyBody, allowed: Allowed, db: Db, now: Now):
    """고른 호기에 없는 항목을 추가하고, 원하면 템플릿에 없는 빈 항목을 지운다."""
    eq = allowed.equipment(eq_id)
    source = tree.build(eq.template)
    result = {"units": 0, "added": 0, "removed": 0}
    for unit in eq.units:
        if unit.id not in body.unit_ids:
            continue
        # 미리보기를 본 뒤 체크했을 수 있으므로 지울 항목은 지금 상태로 다시 정한다.
        removed = unit_changes(source, unit).removed_ids if body.remove else []
        added = tree.add_missing(db, {"unit_id": unit.id}, source, tree.build(unit.items))
        if removed:
            db.execute(delete(Item).where(Item.id.in_(removed)))
        if added or removed:
            touch(unit, now)
            result["units"] += 1
        result["added"] += added
        result["removed"] += len(removed)
    db.commit()
    return result


# ───────── 호기 ─────────


class UnitsBody(BaseModel):
    numbers: str
    source: SourceRef
    due_on: date | None = None


@router.post("/equipments/{eq_id}/units", status_code=201)
def add_units(eq_id: str, body: UnitsBody, allowed: Allowed, db: Db, now: Now):
    allowed.equipment(eq_id)
    numbers = numbers_or_400(body.numbers)
    if not numbers:
        raise HTTPException(400, "호기 번호를 입력하세요. 예: 6 또는 6~8")
    used = set(db.scalars(select(Unit.number).where(Unit.equipment_id == eq_id)))
    if used & set(numbers):
        raise HTTPException(409, f"{format_numbers(used & set(numbers))}호기는 이미 있습니다.")
    source = source_nodes(allowed, body.source)
    units = [
        Unit(equipment_id=eq_id, number=n, due_on=body.due_on, updated_at=now) for n in numbers
    ]
    db.add_all(units)
    db.flush()
    for unit in units:
        clone(db, {"unit_id": unit.id}, source)
    db.commit()
    return {"ids": [u.id for u in units]}


def clone(
    db: Session, owner: dict, nodes: list[tree.Node], parent: tree.Node | None = None
) -> list[tree.Node]:
    """이름만 복제하고 체크 상태는 비운다."""
    siblings: list[tree.Node] = []
    for node in nodes:
        new = tree.insert_child(db, owner, parent, siblings, node.item.name)
        new.children = clone(db, owner, node.children, new)
    return siblings


@router.get("/units/{unit_id}")
def get_unit(unit_id: str, allowed: Allowed, db: Db):
    return unit_view(db, allowed.unit(unit_id))


class UnitPatch(BaseModel):
    """보낸 값만 바꾼다. due_on에 null을 보내면 마감일을 지운다."""

    number: int | None = None
    due_on: date | None = None


@router.patch("/units/{unit_id}", status_code=204)
def patch_unit(unit_id: str, body: UnitPatch, allowed: Allowed, db: Db, now: Now):
    unit = allowed.unit(unit_id)
    if body.number is not None:
        if not 1 <= body.number <= 9999:
            raise HTTPException(400, "1 이상의 숫자를 입력하세요.")
        if any(u.number == body.number and u is not unit for u in unit.equipment.units):
            raise HTTPException(409, f"{body.number}호기는 이미 있습니다.")
        unit.number = body.number
    if "due_on" in body.model_fields_set:
        unit.due_on = body.due_on
    touch(unit, now)
    db.commit()


@router.delete("/units/{unit_id}", status_code=204)
def delete_unit(unit_id: str, allowed: Allowed, db: Db):
    unit = allowed.unit(unit_id)
    db.delete(unit)
    db.commit()


class UnitIds(BaseModel):
    """여러 호기를 한 번에 바꿀 때 쓴다. 그사이 삭제된 호기는 건너뛴다."""

    ids: Annotated[list[Uuid], Field(min_length=1, max_length=1000)]


class UnitsPatch(UnitIds):
    due_on: date | None


@router.patch("/units")
def patch_units(body: UnitsPatch, allowed: Allowed, db: Db, now: Now):
    allowed.units(body.ids)
    result = db.execute(
        update(Unit).where(Unit.id.in_(body.ids)).values(due_on=body.due_on, updated_at=now)
    )
    db.commit()
    return {"count": result.rowcount}


@router.post("/units/delete")
def delete_units(body: UnitIds, allowed: Allowed, db: Db):
    allowed.units(body.ids)
    # 체크리스트, 문제 기록, 사진은 외래 키로 함께 삭제된다
    result = db.execute(delete(Unit).where(Unit.id.in_(body.ids)))
    db.commit()
    return {"count": result.rowcount}


# ───────── 항목 (호기와 템플릿 공용) ─────────


class ItemsBody(BaseModel):
    owner: SourceRef
    parent_id: str | None = None
    names: str


class ItemPatch(BaseModel):
    name: ItemName


class ItemMove(BaseModel):
    """before_id 항목의 앞으로 옮긴다. null이면 맨 뒤로 옮긴다."""

    before_id: str | None


class StateBody(BaseModel):
    state: Literal["None", "Doing", "Done"]


def split_names(text: str) -> list[str]:
    """쉼표로 나눈다. 괄호 안의 쉼표는 이름의 일부로 본다."""
    names = [n.strip() for n in re.split(r"[,\n](?![^()]*\))", text)]
    names = [n for n in names if n]
    if not names:
        raise HTTPException(400, "항목 이름을 입력하세요.")
    if len(names) > 200 or any(len(n) > 200 for n in names):
        raise HTTPException(400, "항목 이름이 너무 길거나 많습니다.")
    return names


def owner_of(db: Session, item: Item) -> Unit | Equipment:
    return db.get(Unit, item.unit_id) if item.unit_id else db.get(Equipment, item.equipment_id)


def owner_nodes(owner: Unit | Equipment) -> list[tree.Node]:
    return tree.build(owner.items if isinstance(owner, Unit) else owner.template)


def locate(nodes: list[tree.Node], item_id: str) -> tuple[tree.Node, list[tree.Node]]:
    """항목과 그 형제 목록."""
    if any(n.item.id == item_id for n in nodes):
        return next(n for n in nodes if n.item.id == item_id), nodes
    for root in nodes:
        for node in root.walk():
            for child in node.children:
                if child.item.id == item_id:
                    return child, node.children
    raise HTTPException(404, NOT_FOUND)


def finish(db: Session, owner: Unit | Equipment, now: datetime) -> dict:
    if isinstance(owner, Unit):
        touch(owner, now)
        view = unit_view(db, owner)
    else:
        view = template_view(db, owner)
    db.commit()
    return view


@router.post("/items", status_code=201)
def add_items(body: ItemsBody, allowed: Allowed, db: Db, now: Now):
    is_unit = body.owner.type == "unit"
    owner = (allowed.unit if is_unit else allowed.equipment)(body.owner.id)
    nodes = owner_nodes(owner)
    parent, siblings = None, nodes
    if body.parent_id:
        parent, _ = locate(nodes, body.parent_id)
        siblings = parent.children
    key = {"unit_id" if is_unit else "equipment_id": owner.id}
    for name in split_names(body.names):
        tree.insert_child(db, key, parent, siblings, name)
    return finish(db, owner, now)


@router.patch("/items/{item_id}")
def rename_item(item_id: str, body: ItemPatch, allowed: Allowed, db: Db, now: Now):
    item = allowed.item(item_id)
    item.name = body.name
    return finish(db, owner_of(db, item), now)


@router.post("/items/{item_id}/move")
def move_item(item_id: str, body: ItemMove, allowed: Allowed, db: Db, now: Now):
    """같은 상위 항목 안에서 순서를 바꾼다."""
    owner = owner_of(db, allowed.item(item_id))
    node, siblings = locate(owner_nodes(owner), item_id)
    siblings.remove(node)
    ids = [n.item.id for n in siblings]
    if body.before_id is not None and body.before_id not in ids:
        raise HTTPException(409, "그사이 항목이 바뀌었습니다. 다시 옮겨 주세요.")
    siblings.insert(ids.index(body.before_id) if body.before_id else len(ids), node)
    tree.renumber(siblings)
    return finish(db, owner, now)


@router.delete("/items/{item_id}")
def delete_item(item_id: str, allowed: Allowed, db: Db, now: Now):
    item = allowed.item(item_id)
    owner = owner_of(db, item)
    db.execute(delete(Item).where(Item.id == item_id))  # 하위 항목은 외래 키로 함께 삭제된다
    return finish(db, owner, now)


@router.put("/items/{item_id}/state")
def set_item_state(item_id: str, body: StateBody, allowed: Allowed, db: Db, now: Now):
    item = allowed.item(item_id)
    if not item.unit_id:
        raise HTTPException(400, "템플릿 항목에는 상태가 없습니다.")
    unit = db.get(Unit, item.unit_id)
    node, _ = locate(owner_nodes(unit), item_id)
    tree.set_state(node, body.state, now)
    return finish(db, unit, now)


# ───────── 문제 기록 ─────────


class IssueBody(BaseModel):
    item_id: str | None = None
    occurred_on: date
    symptom: Annotated[Text, StringConstraints(min_length=1)]
    cause: Text = ""
    action: Text = ""
    resolved: bool = False
    resolved_on: date | None = None
    # 지울 사진만 보낸다. 그사이 다른 사람이 추가한 사진은 남는다.
    removed_photo_ids: list[str] = []
    # 수정하기 시작할 때의 version. 새 기록이면 null.
    base_version: int | None = None


def path_name(nodes: list[tree.Node], item_id: str, prefix: str = "") -> str | None:
    for node in nodes:
        name = prefix + node.item.name
        if node.item.id == item_id:
            return name
        if found := path_name(node.children, item_id, name + " > "):
            return found
    return None


@router.put("/units/{unit_id}/issues/{issue_id}")
def save_issue(unit_id: str, issue_id: Uuid, body: IssueBody, allowed: Allowed, db: Db, now: Now):
    """추가와 수정 공용. id를 화면에서 만들어 보내므로 통신이 끊겨 다시 저장해도 중복되지 않는다."""
    unit = allowed.unit(unit_id)
    issue = db.get(Issue, issue_id)
    is_new = issue is None
    if is_new:
        if body.base_version is not None:
            raise HTTPException(412, "그사이 다른 사람이 이 기록을 삭제했습니다.")
        issue = Issue(id=issue_id, unit_id=unit_id, item_name="", created_at=now)
    elif issue.unit_id != unit_id:
        raise HTTPException(409, "다른 호기의 기록입니다.")
    if body.item_id != issue.item_id:  # 그대로면 이미 삭제된 항목이어도 이름을 유지한다
        name = path_name(tree.build(unit.items), body.item_id) if body.item_id else ""
        if name is None:
            raise HTTPException(409, "대상 항목이 삭제되었습니다. 다른 항목을 선택하세요.")
        issue.item_id, issue.item_name = body.item_id, name[:500]
    issue.occurred_on = body.occurred_on
    issue.symptom, issue.cause, issue.action = body.symptom, body.cause, body.action
    issue.resolved = body.resolved
    issue.resolved_on = (body.resolved_on or now.date()) if body.resolved else None
    # 내용이 같으면(통신이 끊겨 같은 저장을 다시 보낸 경우) 충돌로 보지 않는다.
    if not is_new and body.base_version != issue.version and db.is_modified(issue):
        raise HTTPException(412, CONFLICT)
    db.add(issue)
    db.flush()
    for photo in issue.photos:
        if photo.id in body.removed_photo_ids:
            db.delete(photo)
    return finish(db, unit, now)


@router.delete("/issues/{issue_id}")
def delete_issue(issue_id: str, allowed: Allowed, db: Db, now: Now):
    issue = allowed.issue(issue_id)
    unit = db.get(Unit, issue.unit_id)
    db.delete(issue)
    return finish(db, unit, now)


def store_photo(db: Session, photo_id: str, file: UploadFile) -> None:
    file.file.seek(0)
    try:
        photos.save(db, photo_id, file.file.read(photos.MAX_BYTES + 1))
    except photos.InvalidPhoto as e:
        raise HTTPException(400, str(e)) from e


@router.put("/issues/{issue_id}/photos/{photo_id}", status_code=204)
def add_photo(issue_id: str, photo_id: Uuid, file: UploadFile, allowed: Allowed, db: Db, now: Now):
    issue = allowed.issue(issue_id)
    photo = db.get(Photo, photo_id)
    if photo:
        if photo.issue_id != issue_id:
            raise HTTPException(409, "다른 기록의 사진입니다.")
        return  # 응답을 못 받아 다시 보낸 경우
    position = max((p.position for p in issue.photos), default=-1) + 1
    db.add(Photo(id=photo_id, issue_id=issue_id, position=position))
    db.flush()
    store_photo(db, photo_id, file)
    touch(issue.unit, now)
    db.commit()


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, allowed: Allowed, db: Db, thumb: bool = False):
    allowed.photo(photo_id)
    data = photos.load(db, photo_id, thumb)
    if data is None:
        raise HTTPException(404, "사진 파일이 없습니다.")
    headers = {"Cache-Control": "private, max-age=31536000, immutable"}
    return Response(data, media_type="image/jpeg", headers=headers)


# ───────── 일일 보고서 ─────────


@router.get("/reports/{day}")
def get_report(day: date, allowed: Allowed, db: Db):
    """볼 수 있는 설비로만 만든다. 근무 시간과 직접 수정본은 사람마다 따로다."""
    info = db.get(DayInfo, (allowed.user.id, day))
    eq_ids = allowed.roles()
    logs = db.scalars(
        select(WorkLog)
        .where(WorkLog.date == day, WorkLog.equipment_id.in_(eq_ids))
        .order_by(WorkLog.created_at, WorkLog.id)
    )
    edited = info.edited_report if info else None
    return {
        "date": day,
        "start": info.start if info else DEFAULT_HOURS[0],
        "end": info.end if info else DEFAULT_HOURS[1],
        "edited": edited is not None,
        "text": edited if edited is not None else build_report(db, day, info, eq_ids),
        "logs": [
            {
                "id": x.id,
                "version": x.version,
                "equipment_id": x.equipment_id,
                "category": x.category,
                "units": format_numbers(x.units),
                "text": x.text,
            }
            for x in logs
        ],
    }


class ReportPatch(BaseModel):
    start: Time | None = None
    end: Time | None = None
    # null을 명시해서 보내면 자동 생성 내용으로 되돌린다.
    edited_report: Annotated[str, StringConstraints(max_length=50000)] | None = None
    # 수정하기 시작할 때 저장돼 있던 직접 수정본. 자동 생성 상태였으면 null.
    base_edited_report: str | None = None


@router.patch("/reports/{day}")
def patch_report(day: date, body: ReportPatch, allowed: Allowed, db: Db):
    """내 보고서만 바뀌므로 보기 권한으로도 고칠 수 있다."""
    info = db.get(DayInfo, (allowed.user.id, day))
    if info is None:
        info = DayInfo(
            user_id=allowed.user.id, date=day, start=DEFAULT_HOURS[0], end=DEFAULT_HOURS[1]
        )
        db.add(info)
    if body.start:
        info.start = body.start
    if body.end:
        info.end = body.end
    if "edited_report" in body.model_fields_set:
        if info.edited_report not in (body.base_edited_report, body.edited_report):
            raise HTTPException(412, CONFLICT)
        info.edited_report = body.edited_report
    db.commit()
    return get_report(day, allowed, db)


class LogBody(BaseModel):
    date: date
    equipment_id: str
    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    units: str = ""
    text: Annotated[Text, StringConstraints(min_length=1)]


class LogEdit(LogBody):
    base_version: int


def fill_log(allowed: Allowed, log: WorkLog, body: LogBody) -> None:
    allowed.equipment(body.equipment_id)
    log.date, log.equipment_id = body.date, body.equipment_id
    log.category, log.text = body.category, body.text
    log.units = numbers_or_400(body.units)


@router.post("/logs", status_code=201)
def add_log(body: LogBody, allowed: Allowed, db: Db, now: Now):
    log = WorkLog(created_at=now)
    fill_log(allowed, log, body)
    db.add(log)
    db.commit()
    return {"id": log.id}


@router.put("/logs/{log_id}", status_code=204)
def edit_log(log_id: str, body: LogEdit, allowed: Allowed, db: Db):
    log = allowed.log(log_id)
    fill_log(allowed, log, body)
    if body.base_version != log.version and db.is_modified(log):
        raise HTTPException(412, CONFLICT)
    db.commit()


@router.delete("/logs/{log_id}", status_code=204)
def delete_log(log_id: str, allowed: Allowed, db: Db):
    db.delete(allowed.log(log_id))
    db.commit()


# ───────── WPF 데이터 가져오기 ─────────


def waiting_photos(user_id: str):
    """내 설비로 가져온 기록 중 사진 파일이 아직 올라오지 않은 것"""
    return (
        select(Photo)
        .join(Issue, Issue.id == Photo.issue_id)
        .join(Unit, Unit.id == Issue.unit_id)
        .join(Equipment, Equipment.id == Unit.equipment_id)
        .where(~Photo.stored, Equipment.owner_id == user_id)
    )


def missing_photos(db: Session, user_id: str) -> list[str]:
    return sorted({p.source_name for p in db.scalars(waiting_photos(user_id))})


@router.get("/import/photos")
def list_missing_photos(user: CurrentUser, db: Db):
    return missing_photos(db, user.id)


@router.post("/import/data")
def import_json(
    file: UploadFile,
    request: Request,
    db: Db,
    now: Now,
    user: CurrentUser,
    mode: Literal["check", "keep", "replace"] = "keep",
):
    """mode: 결과만 미리 보기(check) / 내용이 다른 기존 템플릿을 두기(keep) / 바꾸기(replace)"""
    try:
        result = import_data(
            db, file.file.read(), request.app.state.tz, now, user.id, replace=mode == "replace"
        )
    except InvalidData as e:
        raise HTTPException(400, f"가져오지 못했습니다. {e}") from e
    if mode == "check":
        db.rollback()
    else:
        db.commit()
    return {**result, "missing_photos": missing_photos(db, user.id)}


@router.post("/import/photos")
def import_photo(file: UploadFile, user: CurrentUser, db: Db, name: Annotated[str, Query()]):
    rows = db.scalars(waiting_photos(user.id).where(Photo.source_name == name)).all()
    for photo in rows:
        store_photo(db, photo.id, file)
        photo.stored = True
    db.commit()
    return {"matched": len(rows)}
