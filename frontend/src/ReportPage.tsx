import { useQuery } from '@tanstack/react-query';
import { type FormEvent, useEffect, useState } from 'react';
import { useBlocker, useSearchParams } from 'react-router';
import { api, equipmentsQuery, type Report, reportQuery, useAction, type WorkLog } from './api';
import { useUi } from './ui';
import { addDays, copyText, lastEquipment, today } from './util';

const CATEGORIES = ['설비 셋업', '프로그램 수정', '검토'];

export function ReportPage() {
  const [search, setSearch] = useSearchParams();
  const date = search.get('date') ?? today();
  const report = useQuery(reportQuery(date));
  const go = (d: string) => d && setSearch({ date: d }, { replace: true });

  return (
    <main className="page report">
      <h1>일일 보고서</h1>
      <div className="row dates">
        <button type="button" className="btn" aria-label="하루 전" onClick={() => go(addDays(date, -1))}>
          ‹
        </button>
        <input
          type="date"
          aria-label="날짜"
          value={date}
          onChange={(e) => go(e.target.value)}
        />
        <button type="button" className="btn" aria-label="하루 뒤" onClick={() => go(addDays(date, 1))}>
          ›
        </button>
        <button type="button" className="btn" onClick={() => go(today())}>
          오늘
        </button>
      </div>
      {report.data ? (
        <div className="report-cols" key={date}>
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
  const save = useAction((edited_report: string | null) =>
    api('PATCH', `/reports/${report.date}`, { edited_report }),
  );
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
      save.mutate(null, { onError: ui.fail });
  };

  if (draft !== null)
    return (
      <section>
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
            onClick={() =>
              dirty
                ? save.mutate(draft, { onSuccess: () => setDraft(null), onError: ui.fail })
                : setDraft(null)
            }
          >
            저장
          </button>
        </div>
      </section>
    );

  return (
    <section>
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
        <button type="button" className="btn" onClick={() => setDraft(report.text)}>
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
    </section>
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
    <section>
      <h2>근무 시간</h2>
      <div className="row">
        {time('start', '시작')}
        {time('end', '종료')}
      </div>
      <h2>추가 작업</h2>
      <p className="muted">체크리스트에 없는 작업을 보고서에 넣습니다.</p>
      <ul className="cards">
        {report.logs.map((log) => (
          <li key={log.id} className="card log">
            <div className="grow">
              <div className="muted">
                {name(log.equipment_id)} &gt; {log.category}
              </div>
              {log.units && `${log.units}호기 `}
              {log.text}
            </div>
            <button type="button" className="btn small" onClick={() => setEditing(log)}>
              수정
            </button>
            <button
              type="button"
              className="btn small"
              onClick={async () => {
                const message = `'${log.text}' 작업을 삭제할까요?`;
                if (!(await ui.confirm({ title: '작업 삭제', message, ok: '삭제', danger: true })))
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
      {equipments.length > 0 ? (
        <LogForm
          key={editing?.id ?? 'new'}
          date={report.date}
          equipments={equipments}
          log={editing}
          onDone={() => setEditing(null)}
        />
      ) : (
        <p className="empty">설비를 먼저 추가하세요.</p>
      )}
    </section>
  );
}

function LogForm(props: {
  date: string;
  equipments: { id: string; name: string }[];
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
    log ? api('PUT', `/logs/${log.id}`, body) : api('POST', '/logs', body),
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
    <form className="card" onSubmit={submit}>
      <div className="row">
        <label className="grow">
          설비
          <select value={equipment} onChange={(e) => setEquipment(e.target.value)}>
            {equipments.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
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
