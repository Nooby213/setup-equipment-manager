import { useState } from 'react';
import { flushSync } from 'react-dom';
import { type ItemNode, type Owner, type State, useCanEdit, useOwnerAction } from './api';
import { startDrag } from './drag';
import { Icon } from './icons';
import { Badge, useUi } from './ui';

const NAMES_HINT = '쉼표로 여러 개를 한 번에 추가할 수 있습니다.';

/** id 항목을 before 항목의 앞으로 옮긴다. before가 null이면 맨 뒤 */
interface Moved {
  id: string;
  before: string | null;
}

function reorder(nodes: ItemNode[], { id, before }: Moved): ItemNode[] {
  const node = nodes.find((n) => n.id === id);
  const rest = nodes.filter((n) => n.id !== id);
  const at = before ? rest.findIndex((n) => n.id === before) : rest.length;
  return node && at >= 0 ? rest.toSpliced(at, 0, node) : nodes;
}

/** 호기 체크리스트와 템플릿 편집에 같이 쓰는 항목 트리 */
export function ItemTree(props: {
  owner: Owner;
  items: ItemNode[];
  title: string;
  onIssue?: (itemId: string) => void;
  actions?: React.ReactNode;
}) {
  const { owner, items, title, onIssue } = props;
  const ui = useUi();
  const action = useOwnerAction(owner);
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  // 응답을 기다리는 동안 누른 결과를 먼저 보여 준다.
  const [pending, setPending] = useState<Record<string, State>>({});
  const [moves, setMoves] = useState<Moved[]>([]);
  const isUnit = owner.type === 'unit';
  const canEdit = useCanEdit();

  const run = (method: string, path: string, body?: unknown) =>
    action.mutateAsync({ method, path, body }).catch(ui.fail);

  const add = async (parent?: ItemNode) => {
    const names = await ui.prompt({
      title: parent ? `'${parent.name}'의 하위 항목 추가` : '항목 추가',
      ok: '추가',
      input: { value: '', hint: NAMES_HINT, label: '항목 이름' },
    });
    if (!names) return;
    await run('POST', '/items', { owner, parent_id: parent?.id ?? null, names });
    if (parent) toggle(parent.id, false);
  };

  const rename = async (node: ItemNode) => {
    const name = await ui.prompt({ title: '이름 변경', input: { value: node.name } });
    if (name && name !== node.name) await run('PATCH', `/items/${node.id}`, { name });
  };

  const remove = async (node: ItemNode) => {
    const extra = node.children.length ? '\n하위 항목도 함께 삭제됩니다.' : '';
    const message = `'${node.name}' 항목을 삭제할까요?${extra}`;
    if (await ui.confirm({ title: '항목 삭제', message, ok: '삭제', danger: true }))
      await run('DELETE', `/items/${node.id}`);
  };

  const setState = async (node: ItemNode, state: State) => {
    // 하위 항목까지 한꺼번에 지우는 실수를 막는다.
    if (state === 'None' && node.children.length && node.state !== 'None') {
      const message = `'${node.name}'의 하위 항목 체크를 모두 해제할까요?`;
      if (!(await ui.confirm({ title: '체크 해제', message, ok: '해제' }))) return;
    }
    setPending((p) => ({ ...p, [node.id]: state }));
    await run('PUT', `/items/${node.id}/state`, { state });
    setPending((p) => Object.fromEntries(Object.entries(p).filter(([id]) => id !== node.id)));
  };

  const move = async (nodes: ItemNode[], node: ItemNode, index: number) => {
    const rest = nodes.filter((n) => n !== node);
    const moved = { id: node.id, before: rest[index]?.id ?? null };
    // 끌어 놓은 자리에서 깜빡이지 않도록 새 순서를 바로 그린다.
    flushSync(() => setMoves((old) => [...old, moved]));
    await run('POST', `/items/${node.id}/move`, { before_id: moved.before });
    // 서버가 돌려준 새 목록이 먼저 그려진 뒤에 지운다.
    setTimeout(() => setMoves((old) => old.filter((m) => m !== moved)));
  };

  const toggle = (id: string, close: boolean) =>
    setCollapsed((old) => {
      const next = new Set(old);
      if (close) next.add(id);
      else next.delete(id);
      return next;
    });

  const parents = (nodes: ItemNode[]): string[] =>
    nodes.flatMap((n) => (n.children.length ? [n.id, ...parents(n.children)] : []));

  const editMenu = (node: ItemNode, anchor: DOMRect) =>
    ui.menu(
      node.name,
      [
        { text: '하위 항목 추가', run: () => add(node) },
        { text: '이름 변경', run: () => rename(node) },
        { text: '삭제', danger: true, run: () => remove(node) },
      ],
      anchor,
    );

  const stateMenu = (node: ItemNode, anchor: DOMRect) =>
    ui.menu(
      node.name,
      [
        { text: '미진행', run: () => setState(node, 'None') },
        { text: '진행 중', run: () => setState(node, 'Doing') },
        { text: '완료', run: () => setState(node, 'Done') },
        { text: '문제 발생 기록', run: () => onIssue?.(node.id) },
      ],
      anchor,
    );

  const rows = (saved: ItemNode[], depth: number): React.ReactNode => {
    const nodes = moves.reduce(reorder, saved);
    return nodes.map((node, index) => {
      const hasChildren = node.children.length > 0;
      const closed = collapsed.has(node.id);
      const state = pending[node.id] ?? node.state;
      const mixed = hasChildren && state !== 'Done' && node.done > 0;
      return (
        <li key={node.id}>
          <div
            id={`item-${node.id}`}
            className={hasChildren ? 'item parent' : 'item'}
            style={{ '--depth': depth } as React.CSSProperties}
          >
            {canEdit && (
              <button
                type="button"
                className="grip"
                disabled={nodes.length < 2}
                title="끌어서 순서 바꾸기"
                aria-label={`${node.name} 순서 바꾸기, 끌거나 위아래 화살표 키를 누르세요`}
                onPointerDown={(e) => startDrag(e, (to) => move(nodes, node, to))}
                onContextMenu={(e) => e.preventDefault()}
                onKeyDown={(e) => {
                  const to = index + ({ ArrowUp: -1, ArrowDown: 1 }[e.key] ?? 0);
                  if (to === index) return;
                  e.preventDefault();
                  const grip = e.currentTarget;
                  if (nodes[to]) void move(nodes, node, to);
                  grip.focus();
                }}
              >
                <Icon name="grip" />
              </button>
            )}
            {hasChildren ? (
              <button
                type="button"
                className="chevron"
                aria-expanded={!closed}
                aria-label={`${node.name} ${closed ? '펼치기' : '접기'}`}
                onClick={() => toggle(node.id, !closed)}
              >
                {closed ? '›' : '⌄'}
              </button>
            ) : (
              <span className="chevron" />
            )}
            {isUnit ? (
              <label className="check">
                <input
                  type="checkbox"
                  checked={state === 'Done'}
                  disabled={!canEdit}
                  ref={(el) => {
                    if (el) el.indeterminate = mixed;
                  }}
                  onChange={() => setState(node, state === 'Done' ? 'None' : 'Done')}
                />
                <span className="grow">{node.name}</span>
                {hasChildren && (
                  <span className="muted">
                    {node.done}/{node.total}
                  </span>
                )}
              </label>
            ) : (
              <span className="check">{node.name}</span>
            )}
            {isUnit && (
              <button
                type="button"
                className="tap"
                disabled={!canEdit}
                aria-label={`${node.name} 상태 변경`}
                onClick={(e) => stateMenu(node, e.currentTarget.getBoundingClientRect())}
              >
                <Badge status={node.status === 'Issue' ? 'Issue' : state} />
              </button>
            )}
            {canEdit && (
              <button
                type="button"
                className="tap more"
                aria-label={`${node.name} 편집`}
                onClick={(e) => editMenu(node, e.currentTarget.getBoundingClientRect())}
              >
                ⋯
              </button>
            )}
          </div>
          {hasChildren && !closed && <ul>{rows(node.children, depth + 1)}</ul>}
        </li>
      );
    });
  };

  return (
    <section className="card tree-card">
      <div className="toolbar">
        <span className="tile desktop">
          <Icon name="board" />
        </span>
        <h2 className="desktop">{title}</h2>
        <span className="grow desktop" />
        {canEdit && (
          <>
            <button type="button" className="btn small" onClick={() => add()}>
              + 항목 추가
            </button>
            {props.actions}
          </>
        )}
        <button type="button" className="btn small" onClick={() => setCollapsed(new Set())}>
          전체 펼치기
        </button>
        <button
          type="button"
          className="btn small"
          onClick={() => setCollapsed(new Set(parents(items)))}
        >
          전체 접기
        </button>
      </div>
      {items.length ? (
        <ul className="tree">{rows(items, 0)}</ul>
      ) : (
        <p className="empty">항목이 없습니다.</p>
      )}
    </section>
  );
}
