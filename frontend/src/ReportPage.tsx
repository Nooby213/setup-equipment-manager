import { useQuery } from '@tanstack/react-query';
import { type FormEvent, useEffect, useState } from 'react';
import { useBlocker, useSearchParams } from 'react-router';
import {
  api,
  ApiError,
  type Equipment,
  equipmentLabel,
  equipmentsQuery,
  type Report,
  reportQuery,
  useAction,
  type WorkLog,
} from './api';
import { PageHead, Panel, useUi } from './ui';
import { addDays, copyText, lastEquipment, today } from './util';

const CATEGORIES = ['설비 셋업', '프로그램 수정', '검토'];

export function ReportPage() {
  const [search, setSearch] = useSearchParams();
  const date = search.get('date') ?? today();
  const report = useQuery(reportQuery(date));
  const go = (d: string) => d && setSearch({ date: d }, { replace: true });

  return (
    <main className="page report">
      <PageHead title="일일 보고서" sub="내가 볼 수 있는 설비의 기록으로 자동 작성되며, 근무 시간과 직접 수정한 내용은 나에게만 보입니다.">
        <div className="row dates head-actions">
          <button
            type="button"
            className="btn"
            aria-label="하루 전"
            onClick={() => go(addDays(date, -1))}
          >
            ‹
          </button>
          <input type="date" aria-label="날짜" value={date} onChange={(e) => go(e.target.value)} />
          <button
            type="button"
            className="btn"
            aria-label="하루 뒤"
            onClick={() => go(addDays(date, 1))}
          >
            ›
          </button>
          <button type="button" className="btn" onClick={() => go(today())}>
            오늘
          </button>
        </div>
      </PageHead>
      {report.data ? (
        <div className="cols" key={date}>
          <Preview report={report.data} />
          <Inputs report={report.data} />
        </div>
      ) : (
        <p className="empty">{report.error?.message ?? '불러오는 중...'}</p>
      )}
    </main>
  );
}

function Preview({ report }: { report: Report }) {
  const ui = useUi();
  const [draft, setDraft] = useState<string | null>(null);
  // 수정을 시작할 때 저장돼 있던 직접 수정본. 그사이 다른 기기에서 고쳤는지 서버가 비교한다.
  const [base, setBase] = useState<string | null>(null);
  const saved = report.edited ? report.text : null;
  const save = useAction((v: { edited_report: string | null; base_edited_report: string | null }) =>
    api('PATCH', `/reports/${report.date}`, v),
  );
  const submit = async (text: string, from: string | null): Promise<void> => {
    try {
      await save.mutateAsync({ edited_report: text, base_edited_report: from });
      setDraft(null);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 412)) return ui.fail(e);
      const latest = await api<Report>('GET', `/reports/${report.date}`).catch(() => null);
      if (!latest) return ui.fail(e);
      const ok = await ui.confirm({
        title: '다른 기기에서 보고서를 수정했습니다',
        message: `지금 저장된 내용\n${latest.text}\n\n내가 쓴 내용으로 바꿀까요?`,
        ok: '내 내용으로 저장',
        cancel: '계속 수정',
        danger: true,
      });
      if (ok) await submit(text, latest.edited ? latest.text : null);
    }
  };
  const dirty = draft !== null && draft !== report.text;
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    void ui
      .confirm({
        title: '수정 중인 보고서가 있습니다',
        message: '저장하지 않고 나갈까요?',
        ok: '나가기',
        cancel: '계속 수정',
        danger: true,
      })
      .then((leave) => (leave ? blocker.proceed() : blocker.reset()));
  }, [blocker, ui]);

  const reset = async () => {
    const message = '직접 수정한 내용을 버리고 자동으로 다시 만들까요?';
    if (await ui.confirm({ title: '되돌리기', message, ok: '다시 만들기', danger: true }))
      save.mutate({ edited_report: null, base_edited_report: saved }, { onError: ui.fail });
  };

  if (draft !== null)
    return (
      <Panel icon="report" title="보고서 수정">
        <textarea
          className="report-text"
          aria-label="보고서 내용"
          rows={Math.max(12, draft.split('\n').length + 2)}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <div className="actions">
          <button type="button" className="btn" onClick={() => setDraft(null)}>
            취소
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={save.isPending}
            onClick={() => (dirty ? submit(draft, base) : setDraft(null))}
          >
            저장
          </button>
        </div>
      </Panel>
    );

  return (
    <Panel icon="report" title="보고서 미리보기">
      {report.edited && (
        <p className="notice">
          직접 수정한 보고서입니다. 이후 변경은 자동으로 반영되지 않습니다.
          <button type="button" className="btn small" onClick={reset}>
            자동 내용으로 되돌리기
          </button>
        </p>
      )}
      <pre className="report-text">{report.text}</pre>
      <div className="actions">
        <button
          type="button"
          className="btn"
          onClick={() => {
            setBase(saved);
            setDraft(report.text);
          }}
        >
          직접 수정
        </button>
        <button
          type="button"
          className="btn primary"
          onClick={async () =>
            ui.toast(
              (await copyText(report.text))
                ? '복사했습니다.'
                : '복사하지 못했습니다. 글자를 길게 눌러 복사하세요.',
            )
          }
        >
          보고서 복사
        </button>
      </div>
    </Panel>
  );
}

function Inputs({ report }: { report: Report }) {
  const ui = useUi();
  const equipments = useQuery(equipmentsQuery).data ?? [];
  const [editing, setEditing] = useState<WorkLog | null>(null);
  const patch = useAction((body: { start?: string; end?: string }) =>
    api('PATCH', `/reports/${report.date}`, body),
  );
  const remove = useAction((id: string) => api('DELETE', `/logs/${id}`));
  const editable = equipments.filter((e) => e.role !== 'viewer');
  const canEdit = (id: string) => editable.some((e) => e.id === id);
  const name = (id: string) => equipments.find((e) => e.id === id)?.name ?? '';

  const time = (key: 'start' | 'end', label: string) => (
    <label className="grow">
      {label}
      <input
        type="time"
        key={report[key]}
        defaultValue={report[key]}
        onBlur={(e) => {
          const value = e.target.value;
          if (value && value !== report[key]) patch.mutate({ [key]: value }, { onError: ui.fail });
        }}
      />
    </label>
  );

  return (
    <div className="stack">
      <Panel icon="clock" title="근무 시간">
        <div className="row">
          {time('start', '시작')}
          {time('end', '종료')}
        </div>
      </Panel>
      <Panel icon="tool" title="추가 작업">
        <p className="muted">체크리스트에 없는 작업을 보고서에 넣습니다.</p>
        <ul className="lines">
          {report.logs.map((log) => (
            <li key={log.id} className="row">
              <div className="grow">
                <div className="muted">
                  {name(log.equipment_id)} &gt; {log.category}
                </div>
                {log.units && `${log.units}호기 `}
                {log.text}
              </div>
              <button
                type="button"
                className="btn small"
                hidden={!canEdit(log.equipment_id)}
                onClick={() => setEditing(log)}
              >
                수정
              </button>
              <button
                type="button"
                className="btn small"
                hidden={!canEdit(log.equipment_id)}
                onClick={async () => {
                  const message = `'${log.text}' 작업을 삭제할까요?`;
                  if (
                    !(await ui.confirm({ title: '작업 삭제', message, ok: '삭제', danger: true }))
                  )
                    return;
                  if (editing?.id === log.id) setEditing(null);
                  remove.mutate(log.id, { onError: ui.fail });
                }}
              >
                삭제
              </button>
            </li>
          ))}
        </ul>
        {editable.length > 0 ? (
          <LogForm
            key={editing?.id ?? 'new'}
            date={report.date}
            equipments={editable}
            log={editing}
            onDone={() => setEditing(null)}
          />
        ) : (
          equipments.length === 0 && <p className="empty">볼 수 있는 설비가 없습니다.</p>
        )}
      </Panel>
    </div>
  );
}

function LogForm(props: {
  date: string;
  equipments: Equipment[];
  log: WorkLog | null;
  onDone: () => void;
}) {
  const { log, equipments } = props;
  const last = equipments.find((e) => e.id === lastEquipment.get()) ?? equipments[0]!;
  const [equipment, setEquipment] = useState(log?.equipment_id ?? last.id);
  const [category, setCategory] = useState(log?.category ?? CATEGORIES[0]!);
  const [units, setUnits] = useState(log?.units ?? '');
  const [text, setText] = useState(log?.text ?? '');
  const save = useAction((body: unknown) =>
    log
      ? api('PUT', `/logs/${log.id}`, { ...(body as object), base_version: log.version })
      : api('POST', '/logs', body),
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(
      { date: props.date, equipment_id: equipment, category, units, text },
      {
        onSuccess: () => {
          setText('');
          props.onDone();
        },
      },
    );
  };
  return (
    <form onSubmit={submit}>
      <div className="row">
        <label className="grow">
          설비
          <select value={equipment} onChange={(e) => setEquipment(e.target.value)}>
            {equipments.map((e) => (
              <option key={e.id} value={e.id}>
                {equipmentLabel(e)}
              </option>
            ))}
          </select>
        </label>
        <label className="grow">
          구분
          <input
            list="categories"
            required
            value={category}
            onFocus={(e) => e.target.select()}
            onChange={(e) => setCategory(e.target.value)}
          />
        </label>
      </div>
      <datalist id="categories">
        {CATEGORIES.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>
      <label>
        호기 (없으면 비워 두세요)
        <input placeholder="예: 3, 5~8" value={units} onChange={(e) => setUnits(e.target.value)} />
      </label>
      <label>
        내용
        <input required value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <p className="error" role="alert">
        {save.error?.message}
        {save.error instanceof ApiError &&
          save.error.status === 412 &&
          ' 취소한 뒤 바뀐 내용을 확인하고 다시 수정하세요.'}
      </p>
      <div className="actions">
        {log && (
          <button type="button" className="btn" onClick={props.onDone}>
            취소
          </button>
        )}
        <button className="btn primary" disabled={save.isPending}>
          {log ? '수정 저장' : '작업 추가'}
        </button>
      </div>
    </form>
  );
}
