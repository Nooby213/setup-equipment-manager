"""일일 보고서 생성. 줄 형식은 회사 양식이므로 바꾸지 않는다."""

from collections.abc import Collection, Iterable, Iterator
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import DEFAULT_HOURS, DayInfo, Equipment, Issue, Item, Unit, WorkLog
from .ranges import format_numbers
from .tree import DOING, DONE, Node, build

SETUP = "설비 셋업"
WEEKDAYS = "월화수목금토일"


def _on(item: Item, state: str, day: date) -> bool:
    return item.state == state and item.state_at is not None and item.state_at.date() == day


def check_lines(nodes: list[Node], day: date, path: str = "") -> Iterator[str]:
    for node in nodes:
        name = path + node.item.name
        if not node.children:
            if _on(node.item, DONE, day):
                yield f"{name} 완료"
            elif _on(node.item, DOING, day):
                yield f"{name} 진행 중"
        elif all(not c.children and _on(c.item, DONE, day) for c in node.children):
            # 하위 항목을 그날 전부 끝냈으면 한 줄로: 프린터 완료 (얼라인, REWIND)
            yield f"{name} 완료 ({', '.join(c.item.name for c in node.children)})"
        else:
            yield from check_lines(node.children, day, name + " ")


def one_line(text: str) -> str:
    return " ".join(filter(None, map(str.strip, text.splitlines())))


def issue_line(issue: Issue, day: date) -> str | None:
    """그날 발생했거나 그날 해결한 문제만 보고서에 넣는다."""
    resolved_today = issue.resolved and issue.resolved_on == day
    if issue.occurred_on != day and not resolved_today:
        return None
    text = one_line(issue.symptom) + (" 조치 완료" if resolved_today else "")
    detail = ", ".join(filter(None, (one_line(issue.cause), one_line(issue.action))))
    return f"{text} ({detail})" if detail else text


def in_order(equipments: Iterable[Equipment], eq_ids: Collection[str]) -> list[Equipment]:
    order = {eq_id: i for i, eq_id in enumerate(eq_ids)}
    return sorted(equipments, key=lambda e: order[e.id])


def build_report(db: Session, day: date, info: DayInfo | None, eq_ids: Collection[str]) -> str:
    """eq_ids에 있는 설비만 그 순서대로 넣는다."""
    start, end = (info.start, info.end) if info else DEFAULT_HOURS
    out = [f"{day:%m/%d}({WEEKDAYS[day.weekday()]}) {start}~{end}"]

    logs = db.scalars(select(WorkLog).where(WorkLog.date == day).order_by(WorkLog.created_at)).all()
    equipments = db.scalars(
        select(Equipment)
        .where(Equipment.id.in_(eq_ids))
        .options(
            selectinload(Equipment.units).selectinload(Unit.items),
            selectinload(Equipment.units).selectinload(Unit.issues),
        )
    ).all()

    index = 0
    for eq in in_order(equipments, eq_ids):
        # 구분 -> (내용, 호기 유무) -> 호기 번호들. 구분은 처음 나온 순서대로 적는다.
        sections: dict[str, dict[tuple[str, bool], set[int]]] = {}

        def add(category: str, text: str, numbers: list[int], sections=sections) -> None:
            section = sections.setdefault(category, {})
            section.setdefault((text, bool(numbers)), set()).update(numbers)

        for log in logs:
            if log.equipment_id == eq.id:
                add(log.category, one_line(log.text), log.units)
        for unit in eq.units:
            for line in check_lines(build(unit.items), day):
                add(SETUP, line, [unit.number])
            for issue in sorted(unit.issues, key=lambda i: i.created_at):
                if line := issue_line(issue, day):
                    add(SETUP, line, [unit.number])

        if not sections:
            continue
        index += 1
        out.append(f"{index}. {eq.name}")
        for category, lines in sections.items():
            out.append(f"  > {category}")
            # 안정 정렬이라 첫 호기 번호가 같으면 추가된 순서를 유지한다.
            for (text, _), numbers in sorted(lines.items(), key=lambda kv: min(kv[1], default=0)):
                prefix = f"{format_numbers(numbers)}호기 " if numbers else ""
                out.append(f"   : {prefix}{text}")
    if not index:
        out.append("(기록된 작업이 없습니다)")
    return "\n".join(out)
