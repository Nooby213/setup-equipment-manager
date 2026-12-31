import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import {
  api,
  type Equipment,
  equipmentsQuery,
  fileForm,
  templateQuery,
  useAction,
  useCanEdit,
} from './api';
import { ItemTree } from './ItemTree';
import { Modal, PageHead, useUi } from './ui';
import { lastEquipment } from './util';

export function TemplatePage() {
  const ui = useUi();
  const canEdit = useCanEdit();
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
                hidden={!canEdit}
                aria-label="설비 메뉴"
                onClick={(e) => menu(eq, e.currentTarget.getBoundingClientRect())}
              >
                ⋯
              </button>
            </>
          )}
          <button type="button" className="btn primary" hidden={!canEdit} onClick={add}>
            + 설비 추가
          </button>
        </div>
      </PageHead>
      {eq ? (
        <TemplateEditor key={eq.id} eq={eq} list={list} />
      ) : (
        <p className="empty">등록된 설비가 없습니다.</p>
      )}
    </main>
  );
}

function TemplateEditor({ eq, list }: { eq: Equipment; list: Equipment[] }) {
  const ui = useUi();
  const template = useQuery(templateQuery(eq.id));
  const [importing, setImporting] = useState(false);
  const apply = useAction(() =>
    api<{ added: number }>('POST', `/equipments/${eq.id}/template/apply`),
  );
  const t = template.data;
  if (!t) return <p className="empty">{template.error?.message ?? '불러오는 중...'}</p>;

  const onApply = async () => {
    const message =
      `${eq.name}의 모든 호기(${t.unit_count}대)에 없는 항목만 추가할까요?\n` +
      '기존 체크와 문제 기록은 그대로 유지됩니다. 단, 완료한 항목 아래에 새 하위 항목이 생기면 그 항목은 미완료로 바뀝니다.';
    if (!(await ui.confirm({ title: '호기에 반영', message, ok: '추가' }))) return;
    apply.mutate(undefined, {
      onSuccess: ({ added }) => ui.toast(`항목 ${added}개를 추가했습니다.`),
      onError: ui.fail,
    });
  };

  return (
    <>
      <ItemTree
        title={`${eq.name} 템플릿`}
        owner={{ type: 'template', id: eq.id }}
        items={t.items}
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
            <button type="button" className="btn small" disabled={!t.missing} onClick={onApply}>
              호기에 반영{t.missing > 0 && ` (${t.missing})`}
            </button>
          </>
        }
      />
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
