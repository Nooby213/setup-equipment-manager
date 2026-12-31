import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import {
  api,
  type Equipment,
  equipmentsQuery,
  fileForm,
  templateQuery,
  type UnitChanges,
  useAction,
  useCanEdit,
  useIsOwner,
} from './api';
import { ItemTree } from './ItemTree';
import { Modal, PageHead, useUi } from './ui';
import { lastEquipment } from './util';

export function TemplatePage() {
  const ui = useUi();
  const isOwner = useIsOwner();
  const equipments = useQuery(equipmentsQuery);
  const [picked, setPicked] = useState(lastEquipment.get);
  const act = useAction((v: { method: string; path: string; body?: unknown }) =>
    api<{ id: string } | undefined>(v.method, `/equipments${v.path}`, v.body),
  );
  const list = equipments.data;
  if (!list)
    return (
      <p className="empty">{equipments.error ? equipments.error.message : '불러오는 중...'}</p>
    );
  const eq = list.find((e) => e.id === picked) ?? list[0];
  const index = eq ? list.indexOf(eq) : -1;
  const pick = (id: string) => {
    lastEquipment.set(id);
    setPicked(id);
  };
  const run = (method: string, path: string, body?: unknown) =>
    act.mutateAsync({ method, path, body }).catch(ui.fail);

  const add = async () => {
    const name = await ui.prompt({
      title: '설비 추가',
      ok: '추가',
      input: { value: '', label: '설비 이름' },
    });
    if (!name) return;
    const created = await run('POST', '', { name });
    if (created) pick(created.id);
  };

  const menu = (e: Equipment, anchor: DOMRect) =>
    ui.menu(
      e.name,
      [
        {
          text: '이름 변경',
          run: async () => {
            const name = await ui.prompt({ title: '설비 이름 변경', input: { value: e.name } });
            if (name && name !== e.name) await run('PATCH', `/${e.id}`, { name });
          },
        },
        index > 0 && {
          text: '위로 이동',
          run: () => run('POST', `/${e.id}/move`, { direction: -1 }),
        },
        index < list.length - 1 && {
          text: '아래로 이동',
          run: () => run('POST', `/${e.id}/move`, { direction: 1 }),
        },
        {
          text: '삭제',
          danger: true,
          run: async () => {
            const message = `'${e.name}' 설비를 삭제할까요?\n템플릿, 호기 ${e.units.length}대의 체크리스트와 문제 기록, 보고서의 추가 작업이 모두 삭제되며 되돌릴 수 없습니다.`;
            if (await ui.confirm({ title: '설비 삭제', message, ok: '삭제', danger: true }))
              await run('DELETE', `/${e.id}`);
          },
        },
      ].filter((x) => x !== false),
      anchor,
    );

  return (
    <main className="page">
      <PageHead title="설비와 템플릿" sub="템플릿을 고쳐도 기존 호기는 자동으로 바뀌지 않습니다.">
        <div className="row head-actions">
          {eq && (
            <>
              <select
                className="grow"
                aria-label="설비 선택"
                value={eq.id}
                onChange={(e) => pick(e.target.value)}
              >
                {list.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn"
                hidden={!isOwner}
                aria-label="설비 메뉴"
                onClick={(e) => menu(eq, e.currentTarget.getBoundingClientRect())}
              >
                ⋯
              </button>
            </>
          )}
          <button type="button" className="btn primary" hidden={!isOwner} onClick={add}>
            + 설비 추가
          </button>
        </div>
      </PageHead>
      {eq ? (
        <TemplateEditor key={eq.id} eq={eq} list={list} />
      ) : (
        <p className="empty">{isOwner ? '등록된 설비가 없습니다.' : '아직 초대받은 설비가 없습니다.'}</p>
      )}
    </main>
  );
}

function TemplateEditor({ eq, list }: { eq: Equipment; list: Equipment[] }) {
  const template = useQuery(templateQuery(eq.id));
  const canEdit = useCanEdit(eq.id);
  const [importing, setImporting] = useState(false);
  const [applying, setApplying] = useState(false);
  const t = template.data;
  if (!t) return <p className="empty">{template.error?.message ?? '불러오는 중...'}</p>;

  return (
    <>
      <ItemTree
        title={`${eq.name} 템플릿`}
        owner={{ type: 'template', id: eq.id }}
        items={t.items}
        canEdit={canEdit}
        actions={
          <>
            <button type="button" className="btn small" onClick={() => setImporting(true)}>
              가져오기
            </button>
            {t.items.length > 0 && (
              <a className="btn small" href={`/api/equipments/${eq.id}/template/file`} download>
                내보내기
              </a>
            )}
            <button
              type="button"
              className="btn small"
              disabled={!t.outdated || !t.items.length}
              onClick={() => setApplying(true)}
            >
              호기에 반영{t.outdated > 0 && ` (${t.outdated}대)`}
            </button>
          </>
        }
      />
      {applying && <ApplyTemplate eq={eq} onClose={() => setApplying(false)} />}
      {importing && (
        <ImportTemplate
          eq={eq}
          list={list}
          replacing={t.items.length > 0}
          onClose={() => setImporting(false)}
        />
      )}
    </>
  );
}

const CHANGE_TEXT = {
  added: '추가',
  removed: '삭제',
  reset: '새 하위 항목이 생겨 체크가 풀림',
  kept: '템플릿에 없지만 기록이 있어 남김',
} as const;

function ApplyTemplate({ eq, onClose }: { eq: Equipment; onClose: () => void }) {
  const ui = useUi();
  const path = `/equipments/${eq.id}/template`;
  const changes = useQuery({
    queryKey: ['template-changes', eq.id],
    queryFn: () => api<UnitChanges[]>('GET', `${path}/changes`),
    gcTime: 0,
  });
  const [remove, setRemove] = useState(true);
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());
  const run = useAction((unit_ids: string[]) =>
    api<{ units: number; added: number; removed: number }>('POST', `${path}/apply`, {
      unit_ids,
      remove,
    }),
  );
  const units = changes.data?.map((u) => (remove ? u : { ...u, removed: [], kept: [] }));
  const changed = units?.filter((u) => u.added.length + u.removed.length > 0) ?? [];
  const same = units?.filter((u) => !changed.includes(u)) ?? [];
  const chosen = changed.filter((u) => !skipped.has(u.id)).map((u) => u.id);
  const toggle = (id: string) => {
    const next = new Set(skipped);
    if (!next.delete(id)) next.add(id);
    setSkipped(next);
  };
  return (
    <Modal onClose={onClose} label="호기에 반영">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run.mutate(chosen, {
            onSuccess: (r) => {
              ui.toast(`호기 ${r.units}대에 항목 ${r.added}개 추가, ${r.removed}개 삭제했습니다.`);
              onClose();
            },
          });
        }}
      >
        <h2>{eq.name} 호기에 반영</h2>
        <p className="muted">반영할 호기를 고르세요. 문제 기록은 바뀌지 않습니다.</p>
        {!units && <p>{changes.error?.message ?? '불러오는 중...'}</p>}
        <ul className="lines">
          {changed.map((u) => (
            <li key={u.id}>
              <label className="check">
                <input
                  type="checkbox"
                  checked={!skipped.has(u.id)}
                  onChange={() => toggle(u.id)}
                />
                <b className="grow">{u.number}호기</b>
                <span className="muted">
                  추가 {u.added.length} · 삭제 {u.removed.length}
                </span>
              </label>
              {u.reset.length > 0 && (
                <p className="error">체크가 풀리는 항목이 {u.reset.length}개 있습니다.</p>
              )}
              <details>
                <summary>바뀌는 항목 보기</summary>
                {(['reset', 'removed', 'kept', 'added'] as const).map(
                  (kind) =>
                    u[kind].length > 0 && (
                      <div key={kind}>
                        <b>
                          {CHANGE_TEXT[kind]} ({u[kind].length})
                        </b>
                        <ul>
                          {u[kind].map((name, i) => (
                            // oxlint-disable-next-line react/no-array-index-key -- 같은 이름이 있을 수 있다
                            <li key={i}>{name}</li>
                          ))}
                        </ul>
                      </div>
                    ),
                )}
              </details>
            </li>
          ))}
        </ul>
        {same.length > 0 && (
          <p className="muted">바뀔 내용 없음: {same.map((u) => `${u.number}호기`).join(', ')}</p>
        )}
        <label className="inline">
          <input type="checkbox" checked={remove} onChange={(e) => setRemove(e.target.checked)} />
          템플릿에 없는 항목 삭제
        </label>
        <p className="muted">체크나 문제 기록이 있는 항목은 삭제하지 않습니다.</p>
        <p className="error" role="alert">
          {run.error?.message}
        </p>
        <div className="actions stuck">
          <button type="button" className="btn" onClick={onClose}>
            취소
          </button>
          <button className="btn primary" disabled={!chosen.length || run.isPending}>
            {chosen.length}대에 반영
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** 가져올 구조로 호기나 다른 설비 대신 파일을 고른 상태 */
const FILE = 'file';

function ImportTemplate(props: {
  eq: Equipment;
  list: Equipment[];
  replacing: boolean;
  onClose: () => void;
}) {
  const { eq, list } = props;
  const sources = [eq, ...list.filter((e) => e !== eq)].flatMap((e) => [
    ...(e !== eq && e.has_template
      ? [{ value: `template:${e.id}`, label: `${e.name} 템플릿` }]
      : []),
    ...e.units.map((u) => ({ value: `unit:${u.id}`, label: `${e.name} ${u.number}호기` })),
  ]);
  const ui = useUi();
  const [source, setSource] = useState(FILE);
  const [file, setFile] = useState<File>();
  const path = `/equipments/${eq.id}/template`;
  const run = useAction(async () => {
    if (source === FILE) {
      const form = fileForm(file!, 'template.json');
      return (await api<{ source: string }>('POST', `${path}/file`, form)).source;
    }
    const [type, id] = source.split(':');
    await api('PUT', path, { type, id });
    return sources.find((s) => s.value === source)?.label;
  });
  return (
    <Modal onClose={props.onClose} label="템플릿 가져오기">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run.mutate(undefined, {
            onSuccess: (from) => {
              ui.toast(`${from}의 구조를 가져왔습니다.`);
              props.onClose();
            },
          });
        }}
      >
        <h2>{eq.name} 템플릿 가져오기</h2>
        <label>
          가져올 구조
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value={FILE}>파일 (.json)</option>
            {sources.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        {source === FILE && (
          <label>
            내보내기로 저장한 파일이나 data.json
            <input
              type="file"
              accept=".json,application/json"
              onChange={(e) => setFile(e.target.files?.[0])}
            />
          </label>
        )}
        {props.replacing && <p>현재 템플릿은 선택한 구조로 바뀝니다. 기존 호기는 그대로입니다.</p>}
        <p className="error" role="alert">
          {run.error?.message}
        </p>
        <div className="actions">
          <button type="button" className="btn" onClick={props.onClose}>
            취소
          </button>
          <button className="btn primary" disabled={(source === FILE && !file) || run.isPending}>
            {props.replacing ? '바꾸기' : '가져오기'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
