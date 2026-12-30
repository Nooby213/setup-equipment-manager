"""항목 트리와 상태 계산. 상태는 최하위 항목에만 저장하고 상위는 여기서 계산한다."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from .models import Item

NONE, DOING, DONE, ISSUE = "None", "Doing", "Done", "Issue"


@dataclass
class Node:
    item: Item
    children: list["Node"] = field(default_factory=list)

    def leaves(self) -> Iterator[Item]:
        if not self.children:
            yield self.item
        for child in self.children:
            yield from child.leaves()

    def walk(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            yield from child.walk()


def build(items: Iterable[Item]) -> list[Node]:
    items = sorted(items, key=lambda i: (i.position, i.id))
    nodes = {i.id: Node(i) for i in items}
    roots = []
    for i in items:
        siblings = nodes[i.parent_id].children if i.parent_id else roots
        siblings.append(nodes[i.id])
    return roots


def all_leaves(nodes: list[Node]) -> list[Item]:
    return [leaf for node in nodes for leaf in node.leaves()]


def combined_state(leaves: list[Item]) -> str:
    if leaves and all(x.state == DONE for x in leaves):
        return DONE
    return DOING if any(x.state != NONE for x in leaves) else NONE


def node_view(node: Node, open_item_ids: set[str]) -> dict:
    children = [node_view(c, open_item_ids) for c in node.children]
    leaves = list(node.leaves())
    has_issue = node.item.id in open_item_ids or any(c["status"] == ISSUE for c in children)
    state = combined_state(leaves)
    return {
        "id": node.item.id,
        "name": node.item.name,
        "state": state,
        "status": ISSUE if has_issue else state,
        "done": sum(x.state == DONE for x in leaves),
        "total": len(leaves),
        "children": children,
    }


def set_state(node: Node, state: str, now: datetime) -> None:
    for leaf in node.leaves():
        if leaf.state == state:
            continue  # 이미 완료한 항목의 완료 시각은 유지한다
        if state == DOING and node.children and leaf.state == DONE:
            continue  # 상위 항목을 '진행 중'으로 바꿔도 끝난 하위 항목은 되돌리지 않는다
        leaf.state, leaf.state_at = state, None if state == NONE else now


def insert_child(
    db: Session,
    owner: dict,
    parent: Node | None,
    siblings: list[Node],
    name: str,
    index: int | None = None,
) -> Node:
    """owner는 {"unit_id": ...} 또는 {"equipment_id": ...}. index가 없으면 맨 뒤에 넣는다."""
    if parent and not parent.children:
        # 최하위 항목이 상위 항목으로 바뀌므로 저장돼 있던 상태를 지운다.
        parent.item.state, parent.item.state_at = NONE, None
    item = Item(
        **owner, parent_id=parent.item.id if parent else None, name=name, state=NONE, position=0
    )
    db.add(item)
    node = Node(item)
    siblings.insert(len(siblings) if index is None else index, node)
    renumber(siblings)
    db.flush()
    return node


def renumber(siblings: list[Node]) -> None:
    for i, node in enumerate(siblings):
        node.item.position = i


def add_missing(
    db: Session, owner: dict, source: list[Node], target: list[Node], parent: Node | None = None
) -> int:
    """source에만 있는 항목을 이름으로 비교해 같은 순서 위치에 추가하고, 추가한 개수를 돌려준다."""
    added = position = 0
    for src in source:
        node = next((n for n in target if n.item.name == src.item.name), None)
        if node is None:
            node = insert_child(db, owner, parent, target, src.item.name, position)
            added += 1
        position = target.index(node) + 1
        added += add_missing(db, owner, src.children, node.children, node)
    return added


def count_missing(source: list[Node], target: list[Node]) -> int:
    by_name = {n.item.name: n for n in reversed(target)}
    total = 0
    for src in source:
        node = by_name.get(src.item.name)
        total += node is None
        total += count_missing(src.children, node.children if node else [])
    return total
