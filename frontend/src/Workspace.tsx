import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import {
  api,
  ApiError,
  type Equipment,
  equipmentsQuery,
  type ItemNode,
  type Owner,
  type UnitSummary,
  unitQuery,
  useAction,
  meQuery,
  useCanEdit,
  useIsOwner,
} from './api';
import { IssueForm, IssueList } from './Issues';
import { Icon } from './icons';
import { ItemTree } from './ItemTree';
import { MemberBar } from './Members';
import { Badge, Bar, Modal, useUi } from './ui';
import { daysLeft, lastEquipment, percent, STATUS_TEXT, useWide } from './util';

/** PC는 호기 목록 / 체크리스트 / 문제 기록 3단, 폰은 주소에 맞는 한 화면만 보여 준다. */
export function Workspace() {
  const { unitId, issueId } = useParams();
  const { pathname } = useLocation();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const wide = useWide();
  const [dueOpen, setDueOpen] = useState(false);
  const equipments = useQuery(equipmentsQuery);
  const unit = useQuery({ ...unitQuery(unitId ?? ''), enabled: !!unitId });

  const list = equipments.data;
  const eqId = unit.data?.equipment_id ?? lastEquipment.get();
  const eq = list?.find((e) => e.id === eqId) ?? list?.[0];
  const canEdit = useCanEdit(eqId ?? undefined);
  const shownEquipment = unit.data?.equipment_id;
  useEffect(() => {
    if (shownEquipment) lastEquipment.set(shownEquipment);
  }, [shownEquipment]);

  if (unit.error instanceof ApiError && unit.error.status === 404)
    return <Navigate to="/" replace />;
  if (!list)
    return (
      <p className="empty">{equipments.error ? equipments.error.message : '불러오는 중...'}</p>
    );
  if (wide && !unitId && eq?.units[0]) return <Navigate to={`/units/${eq.units[0].id}`} replace />;

  const view = !unitId
    ? 'list'
    : issueId
      ? 'form'
      : pathname.endsWith('/issues')
        ? 'issues'
        : 'check';
  const shownEq = list.find((e) => e.id === shownEquipment);
  const base = `/units/${unitId}`;
  const u = unit.data;

  return (
    <main className={`workspace view-${view}`}>
      <section className="pane units" aria-label="설비 셋업 목록">
        <UnitList
          list={list}
          eq={eq}
          current={unitId}
          onPick={(id) => {
            lastEquipment.set(id);
            // 주소가 이미 '/'여도 다시 그려지도록 상태를 바꾼다.
            void navigate('/', { state: id, replace: !unitId });
          }}
        />
      </section>

      <section className="pane checklist" aria-label="체크리스트">
        {dueOpen && u && <DueForm units={[u]} onClose={() => setDueOpen(false)} />}
        {!unitId && eq && <p className="empty">아직 호기가 없습니다.</p>}
        {unitId && !u && <p className="empty">{unit.error?.message ?? '불러오는 중...'}</p>}
        {u && (
          <>
            <header className="unit-head">
              <Link className="back" to="/" aria-label="설비 셋업 목록으로">
                ‹
              </Link>
              <div className="grow">
                <h1>
                  {u.equipment_name} {u.number}호기 셋업
                </h1>
                <p className="muted">
                  {u.done} / {u.total} 완료 · 최종 수정{' '}
                  {u.updated_at.slice(0, 16).replace('T', ' ')}
                </p>
              </div>
              <Badge status={u.status} />
              <b className="percent">{percent(u)}%</b>
            </header>
            <Bar x={u} />
            {shownEq && <MemberBar key={shownEq.id} eq={shownEq} unitId={u.id} />}
            {(canEdit || u.due_on) && (
              <button
                type="button"
                className="card due-row"
                disabled={!canEdit}
                onClick={() => setDueOpen(true)}
              >
                <Icon name="clock" />
                <span className="grow">마감일 {u.due_on ? <b>{u.due_on}</b> : '없음'}</span>
                <Due unit={u} />
                {canEdit && <span className="link">{u.due_on ? '변경' : '지정'}</span>}
              </button>
            )}
            {u.items.length > 0 && <Steps items={u.items} />}
            <Tabs base={base} issues={view === 'issues'} open={u.open_issues} />
            <div className="check-body">
              <ItemTree
                key={u.id}
                owner={{ type: 'unit', id: u.id }}
                items={u.items}
                canEdit={canEdit}
                title="체크리스트"
                onIssue={(id) => navigate(`${base}/issues/new?item=${id}`)}
              />
            </div>
          </>
        )}
      </section>

      <section className="pane issues" aria-label="문제 기록">
        {u && issueId && (
          <IssueForm
            key={issueId + (search.get('item') ?? '')}
            unit={u}
            issueId={issueId}
            itemId={search.get('item')}
          />
        )}
        {u && !issueId && <IssueList unit={u} />}
      </section>
    </main>
  );
}

/** 큰 항목별 진행 단계. 누르면 아래 체크리스트의 그 항목으로 이동한다. */
const Steps = ({ items }: { items: ItemNode[] }) => (
  <ol className="card steps" aria-label="큰 항목별 진행 단계">
    {items.map((item, i) => (
      <li key={item.id} className={`s-${item.status}`}>
        <button
          type="button"
          title={item.name}
          aria-label={`${item.name} ${STATUS_TEXT[item.status]}, 항목으로 이동`}
          onClick={() => {
            const row = document.getElementById(`item-${item.id}`);
            row?.scrollIntoView({ block: 'center' });
            row?.animate([{ background: '#17305c' }, {}], 1200);
          }}
        >
          <span className="dot">
            {item.status === 'Done' ? (
              <Icon name="check" />
            ) : item.status === 'Issue' ? (
              <Icon name="alert" />
            ) : (
              i + 1
            )}
          </span>
          <span className="step-name">{item.name}</span>
        </button>
      </li>
    ))}
  </ol>
);

/** 남은 날짜. 끝나지 않았는데 마감일이 지난 호기는 빨간색으로 보인다. */
function Due({ unit }: { unit: UnitSummary }) {
  if (!unit.due_on || unit.status === 'Done') return null;
  const left = daysLeft(unit.due_on);
  const tone = left < 0 ? 'Issue' : left <= 3 ? 'Doing' : 'None';
  const text = left < 0 ? `${-left}일 지남` : left === 0 ? '오늘 마감' : `D-${left}`;
  return <span className={`badge s-${tone}`}>{text}</span>;
}

const unitNames = (units: UnitSummary[]) => `${units.map((u) => u.number).join(', ')}호기`;

function DueForm(props: { units: UnitSummary[]; onClose: () => void; onSaved?: () => void }) {
  const { units, onClose } = props;
  const first = units[0]?.due_on ?? '';
  const [due, setDue] = useState(units.every((u) => u.due_on === first) ? first : '');
  const save = useAction((due_on: string | null) =>
    api('PATCH', '/units', { ids: units.map((u) => u.id), due_on }),
  );
  const onSuccess = () => {
    onClose();
    props.onSaved?.();
  };
  return (
    <Modal onClose={onClose} label="마감일 지정">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(due, { onSuccess });
        }}
      >
        <h2>{units.length > 1 ? `호기 ${units.length}개 마감일` : `${unitNames(units)} 마감일`}</h2>
        {units.length > 1 && <p className="muted">{unitNames(units)}</p>}
        <label>
          마감일
          <input type="date" required value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
        <p className="error" role="alert">
          {save.error?.message}
        </p>
        <div className="actions">
          {units.some((u) => u.due_on) ? (
            <button
              type="button"
              className="btn danger-text"
              disabled={save.isPending}
              onClick={() => save.mutate(null, { onSuccess })}
            >
              마감일 지우기
            </button>
          ) : (
            <button type="button" className="btn" onClick={onClose}>
              취소
            </button>
          )}
          <button className="btn primary" disabled={save.isPending}>
            저장
          </button>
        </div>
      </form>
    </Modal>
  );
}

const Tabs = ({ base, issues, open }: { base: string; issues: boolean; open: number }) => (
  <div className="tabs">
    <Link replace to={base} aria-current={!issues}>
      체크리스트
    </Link>
    <Link replace to={`${base}/issues`} aria-current={issues}>
      문제 기록{open > 0 && ` (${open})`}
    </Link>
  </div>
);

function UnitList(props: {
  list: Equipment[];
  eq?: Equipment;
  current?: string;
  onPick: (id: string) => void;
}) {
  const { list, eq, current } = props;
  const ui = useUi();
  const canEdit = useCanEdit(eq?.id);
  const isOwner = useIsOwner();
  const me = useQuery(meQuery).data;
  const navigate = useNavigate();
  const [adding, setAdding] = useState<Owner | null>(null);
  const [due, setDue] = useState<UnitSummary[] | null>(null);
  /** 여러 개 선택 중이면 고른 호기의 id */
  const [picked, setPicked] = useState<ReadonlySet<string> | null>(null);
  const client = useQueryClient();
  const patch = useAction((v: { id: string; number: number }) =>
    api('PATCH', `/units/${v.id}`, { number: v.number }),
  );
  const del = useAction((ids: string[]) => api('POST', '/units/delete', { ids }));

  if (!eq && !isOwner)
    return (
      <p className="empty">
        아직 초대받은 설비가 없습니다.
        <br />
        관리자에게 아이디나 이름을 알려 주세요.
        <br />
        아이디 <b>{me?.username}</b> · 이름 <b>{me?.nickname}</b>
        <br />
        초대되면 위쪽 종 모양에 알림이 옵니다.
      </p>
    );
  if (!eq)
    return (
      <p className="empty">
        등록된 설비가 없습니다.
        <br />
        <Link to="/templates">템플릿</Link>에서 설비를 추가하거나 <Link to="/settings">설정</Link>
        에서 기존 데이터를 가져오세요.
      </p>
    );

  const renumber = async (u: UnitSummary) => {
    const text = await ui.prompt({
      title: '호기 번호 변경',
      input: { value: String(u.number), label: '새 호기 번호' },
    });
    if (!text) return;
    if (!/^\d{1,4}$/.test(text)) return ui.toast('1 이상의 숫자를 입력하세요.');
    patch.mutate({ id: u.id, number: Number(text) }, { onError: ui.fail });
  };
  const remove = async (units: UnitSummary[]) => {
    const many = units.length > 1;
    const ok = await ui.confirm({
      title: many ? `호기 ${units.length}개 삭제` : '호기 삭제',
      message: `${unitNames(units)}를 삭제할까요?\n체크리스트, 문제 기록, 첨부 사진이 모두 삭제되며 되돌릴 수 없습니다.`,
      ok: many ? `${units.length}개 삭제` : '삭제',
      danger: true,
    });
    if (!ok) return;
    const ids = new Set(units.map((u) => u.id));
    del.mutate([...ids], {
      onError: ui.fail,
      onSuccess: () => {
        // 목록을 다시 읽기 전에 지운 호기로 이동하지 않도록 바로 뺀다.
        client.setQueryData(equipmentsQuery.queryKey, (old) =>
          old?.map((e) => ({ ...e, units: e.units.filter((u) => !ids.has(u.id)) })),
        );
        setPicked(null);
        ui.toast(`${unitNames(units)}를 삭제했습니다.`);
        if (current && ids.has(current)) void navigate('/', { replace: true });
      },
    });
  };
  const chosen = eq.units.filter((u) => picked?.has(u.id));
  const toggle = (id: string) => {
    const next = new Set(picked);
    if (!next.delete(id)) next.add(id);
    setPicked(next);
  };

  return (
    <>
      <div className="row">
        <select
          className="grow"
          aria-label="설비 선택"
          value={eq.id}
          onChange={(e) => {
            setPicked(null);
            props.onPick(e.target.value);
          }}
        >
          {list.map((e) => (
            <option key={e.id} value={e.id}>
              {e.name}
            </option>
          ))}
        </select>
        {canEdit && !picked && (
          <button
            type="button"
            className="btn primary"
            onClick={() => {
              const last = eq.units.at(-1);
              setAdding(last ? { type: 'unit', id: last.id } : { type: 'template', id: eq.id });
            }}
          >
            + 호기 추가
          </button>
        )}
      </div>
      {canEdit && !picked && eq.units.length > 1 && (
        <button type="button" className="btn small" onClick={() => setPicked(new Set())}>
          여러 개 선택
        </button>
      )}
      {picked && (
        <div className="card pick-bar" role="group" aria-label="선택한 호기 작업">
          <div className="row">
            <label className="inline grow">
              <input
                type="checkbox"
                checked={eq.units.length > 0 && chosen.length === eq.units.length}
                ref={(el) => {
                  if (el) el.indeterminate = chosen.length > 0 && chosen.length < eq.units.length;
                }}
                onChange={(e) =>
                  setPicked(new Set(e.target.checked ? eq.units.map((u) => u.id) : []))
                }
              />
              {chosen.length ? `${chosen.length}개 선택` : '전체 선택'}
            </label>
            <button type="button" className="btn small" onClick={() => setPicked(null)}>
              취소
            </button>
          </div>
          <div className="row">
            <button
              type="button"
              className="btn small grow"
              disabled={!chosen.length}
              onClick={() => setDue(chosen)}
            >
              마감일 변경
            </button>
            <button
              type="button"
              className="btn small grow danger-text"
              disabled={!chosen.length || del.isPending}
              onClick={() => remove(chosen)}
            >
              삭제
            </button>
          </div>
        </div>
      )}
      {eq.units.length === 0 && (
        <>
          <MemberBar key={eq.id} eq={eq} unitId="" />
          <p className="empty">아직 호기가 없습니다.</p>
        </>
      )}
      <ul className="cards">
        {eq.units.map((u) =>
          picked ? (
            <li key={u.id} className={picked.has(u.id) ? 'card unit picked' : 'card unit'}>
              <label className="check">
                <input
                  type="checkbox"
                  aria-label={`${u.number}호기 선택`}
                  checked={picked.has(u.id)}
                  onChange={() => toggle(u.id)}
                />
                <div className="grow unit-body">
                  <UnitBody unit={u} />
                </div>
              </label>
            </li>
          ) : (
            <li key={u.id} className={u.id === current ? 'card unit current' : 'card unit'}>
              <Link to={`/units/${u.id}`} aria-current={u.id === current ? 'page' : undefined}>
                <UnitBody unit={u} />
              </Link>
              <button
                type="button"
                className="tap more"
                hidden={!canEdit}
                aria-label={`${u.number}호기 메뉴`}
                onClick={(e) =>
                  ui.menu(
                    `${u.number}호기`,
                    [
                      {
                        text: '이 호기를 복제해 추가',
                        run: () => setAdding({ type: 'unit', id: u.id }),
                      },
                      { text: u.due_on ? '마감일 변경' : '마감일 지정', run: () => setDue([u]) },
                      { text: '호기 번호 변경', run: () => renumber(u) },
                      { text: '삭제', danger: true, run: () => remove([u]) },
                    ],
                    e.currentTarget.getBoundingClientRect(),
                  )
                }
              >
                ⋯
              </button>
            </li>
          ),
        )}
      </ul>
      {due && (
        <DueForm
          units={due}
          onClose={() => setDue(null)}
          onSaved={() => {
            setPicked(null);
            if (due.length > 1) ui.toast(`호기 ${due.length}개의 마감일을 바꿨습니다.`);
          }}
        />
      )}
      {adding && (
        <AddUnits
          eq={eq}
          source={adding}
          onClose={(id) => {
            setAdding(null);
            if (id) void navigate(`/units/${id}`);
          }}
        />
      )}
    </>
  );
}

const UnitBody = ({ unit: u }: { unit: UnitSummary }) => (
  <>
    <div className="row">
      <b className="grow">{u.number}호기</b>
      <Badge status={u.status} />
      <b className="percent">{percent(u)}%</b>
    </div>
    <Bar x={u} />
    <div className="muted">
      {u.done} / {u.total} 완료
      {u.open_issues > 0 && ` · 미해결 문제 ${u.open_issues}건`}
    </div>
    {u.due_on && (
      <div className="row muted">
        <span className="grow">마감 {u.due_on.slice(5).replace('-', '/')}</span>
        <Due unit={u} />
      </div>
    )}
  </>
);

function AddUnits(props: { eq: Equipment; source: Owner; onClose: (addedId?: string) => void }) {
  const { eq } = props;
  const [numbers, setNumbers] = useState(String((eq.units.at(-1)?.number ?? 0) + 1));
  const [due, setDue] = useState('');
  const [source, setSource] = useState(`${props.source.type}:${props.source.id}`);
  const add = useAction((body: unknown) =>
    api<{ ids: string[] }>('POST', `/equipments/${eq.id}/units`, body),
  );
  return (
    <Modal onClose={() => props.onClose()} label="호기 추가">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const [type, id] = source.split(':');
          add.mutate(
            { numbers, source: { type, id }, due_on: due || null },
            { onSuccess: ({ ids }) => props.onClose(ids.length === 1 ? ids[0] : undefined) },
          );
        }}
      >
        <h2>{eq.name} 호기 추가</h2>
        <label>
          호기 번호
          <input
            // oxlint-disable-next-line jsx-a11y/no-autofocus -- 방금 연 입력 창
            autoFocus
            value={numbers}
            onFocus={(e) => e.target.select()}
            onChange={(e) => setNumbers(e.target.value)}
          />
        </label>
        <p className="muted">6~8 또는 6, 9처럼 입력하면 여러 호기를 한 번에 추가합니다.</p>
        <label>
          복제할 체크리스트
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value={`template:${eq.id}`}>{eq.name} 템플릿</option>
            {eq.units.map((u) => (
              <option key={u.id} value={`unit:${u.id}`}>
                {u.number}호기 체크리스트
              </option>
            ))}
          </select>
        </label>
        <p className="muted">항목 구조만 복제하고 체크 상태는 비웁니다.</p>
        <label>
          마감일 (나중에 정해도 됩니다)
          <input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
        <p className="error" role="alert">
          {add.error?.message}
        </p>
        <div className="actions">
          <button type="button" className="btn" onClick={() => props.onClose()}>
            취소
          </button>
          <button className="btn primary" disabled={add.isPending}>
            추가
          </button>
        </div>
      </form>
    </Modal>
  );
}
