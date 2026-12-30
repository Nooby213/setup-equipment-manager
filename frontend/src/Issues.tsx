import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import { Link, useBlocker, useNavigate } from 'react-router';
import { api, fileForm, type Issue, type Unit, unitQuery } from './api';
import { useUi } from './ui';
import { flatten, newId, shrinkPhoto, today } from './util';

export function IssueList({ unit }: { unit: Unit }) {
  const base = `/units/${unit.id}/issues`;
  return (
    <>
      <div className="row pane-head">
        <h2 className="grow">문제 기록</h2>
        <Link className="btn primary" to={`${base}/new`}>
          + 새 기록
        </Link>
      </div>
      {unit.issues.length === 0 && <p className="empty">아직 기록된 문제가 없습니다.</p>}
      <ul className="cards">
        {unit.issues.map((i) => (
          <li key={i.id} className="card">
            <Link to={`${base}/${i.id}`}>
              <div className="row muted">
                <span className="grow">
                  {i.occurred_on} · {i.item_name || '호기 전체'}
                </span>
                <span className={i.resolved ? 's-Done' : 's-Issue'}>
                  {i.resolved ? '해결' : '미해결'}
                </span>
              </div>
              <b className="pre-line">{i.symptom}</b>
              {i.cause && <div className="muted pre-line">원인 {i.cause}</div>}
              {i.action && <div className="muted pre-line">조치 {i.action}</div>}
              {i.photos.length > 0 && <div className="muted">사진 {i.photos.length}장</div>}
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}

interface NewPhoto {
  id: string;
  blob: Blob;
  url: string;
}

const emptyIssue = (itemId: string | null): Issue => ({
  id: newId(),
  item_id: itemId,
  item_name: '',
  occurred_on: today(),
  symptom: '',
  cause: '',
  action: '',
  resolved: false,
  resolved_on: null,
  photos: [],
});

export function IssueForm(props: { unit: Unit; issueId: string; itemId: string | null }) {
  const { unit, issueId, itemId } = props;
  const ui = useUi();
  const client = useQueryClient();
  const navigate = useNavigate();
  const isNew = issueId === 'new';
  const listUrl = `/units/${unit.id}/issues`;
  const backUrl = itemId ? `/units/${unit.id}` : listUrl;

  // 처음 열 때의 내용만 쓴다. 뒤에서 데이터를 다시 읽어도 입력 중인 내용은 바뀌지 않는다.
  const [issue, setIssue] = useState(() =>
    isNew ? emptyIssue(itemId) : unit.issues.find((i) => i.id === issueId),
  );
  const [added, setAdded] = useState<NewPhoto[]>([]);
  const [reading, setReading] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const dirty = useRef(false);
  const camera = useRef<HTMLInputElement>(null);
  const album = useRef<HTMLInputElement>(null);

  const blocker = useBlocker(() => dirty.current);
  const asking = useRef(false);
  useEffect(() => {
    if (blocker.state !== 'blocked' || asking.current) return;
    asking.current = true;
    void ui
      .confirm({
        title: '작성 중인 내용이 있습니다',
        message: '저장하지 않고 나갈까요?',
        ok: '나가기',
        cancel: '계속 작성',
        danger: true,
      })
      .then((leave) => {
        asking.current = false;
        if (leave) blocker.proceed();
        else blocker.reset();
      });
  }, [blocker, ui]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty.current) e.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, []);

  const addPhotos = async (files: Iterable<File>) => {
    for (const file of files) {
      if (file.type && !file.type.startsWith('image/')) continue;
      setReading((n) => n + 1);
      try {
        const blob = await shrinkPhoto(file);
        dirty.current = true;
        setAdded((old) => [...old, { id: newId(), blob, url: URL.createObjectURL(blob) }]);
      } catch {
        ui.toast(`읽을 수 없는 사진입니다: ${file.name}`);
      } finally {
        setReading((n) => n - 1);
      }
    }
  };

  if (!issue)
    return (
      <p className="empty">
        삭제된 기록입니다. <Link to={listUrl}>목록으로</Link>
      </p>
    );

  const change = (patch: Partial<Issue>) => {
    dirty.current = true;
    setIssue({ ...issue, ...patch });
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!issue.symptom.trim()) return setError('증상을 입력하세요.');
    setSaving(true);
    setError('');
    try {
      const { id, photos, item_name: _, ...fields } = issue;
      await api('PUT', `${listUrl}/${id}`, { ...fields, photo_ids: photos.map((p) => p.id) });
      // 사진은 하나씩 올리고, 끝난 것은 '저장된 사진'으로 옮겨 다시 저장할 때 또 보내지 않는다.
      for (const photo of added) {
        await api('PUT', `/issues/${id}/photos/${photo.id}`, fileForm(photo.blob, 'photo.jpg'));
        URL.revokeObjectURL(photo.url);
        setAdded((old) => old.filter((p) => p !== photo));
        setIssue((old) => old && { ...old, photos: [...old.photos, { id: photo.id, stored: true }] });
      }
      dirty.current = false;
      await client.invalidateQueries({ queryKey: unitQuery(unit.id).queryKey });
      void client.invalidateQueries();
      ui.toast('저장했습니다.');
      void navigate(listUrl, { replace: true });
    } catch (x) {
      setError(`${(x as Error).message} 입력한 내용은 그대로 있으니 다시 저장하세요.`);
      setSaving(false);
    }
  };

  const remove = async () => {
    const message = '이 기록과 첨부 사진을 삭제할까요?';
    if (!(await ui.confirm({ title: '문제 기록 삭제', message, ok: '삭제', danger: true }))) return;
    try {
      const data = await api<Unit>('DELETE', `/issues/${issue.id}`);
      dirty.current = false;
      client.setQueryData(unitQuery(unit.id).queryKey, data);
      void client.invalidateQueries();
      void navigate(listUrl, { replace: true });
    } catch (x) {
      ui.fail(x);
    }
  };

  const targets = flatten(unit.items);
  const picker = (ref: typeof camera, capture: boolean) => (
    <input
      ref={ref}
      type="file"
      accept="image/*"
      hidden
      {...(capture ? { capture: 'environment' as const } : { multiple: true })}
      onChange={(e) => {
        void addPhotos([...(e.target.files ?? [])]);
        e.target.value = '';
      }}
    />
  );

  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- 캡처 붙여넣기와 파일 끌어다 놓기
    <form
      className="issue-form"
      onSubmit={save}
      onPaste={(e) => {
        if (e.clipboardData.files.length) {
          e.preventDefault();
          void addPhotos([...e.clipboardData.files]);
        }
      }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        void addPhotos([...e.dataTransfer.files]);
      }}
    >
      <div className="row pane-head">
        <Link className="back" to={backUrl} aria-label="뒤로">
          ‹
        </Link>
        <h2 className="grow">{isNew ? '새 문제 기록' : '문제 수정'}</h2>
        <span className="muted">
          {unit.equipment_name} {unit.number}호기
        </span>
      </div>
      <fieldset disabled={saving}>
        <label>
          대상 항목
          <select
            value={issue.item_id ?? ''}
            onChange={(e) => change({ item_id: e.target.value || null })}
          >
            <option value="">호기 전체</option>
            {targets.map((t) => (
              <option key={t.id} value={t.id}>
                {t.path}
              </option>
            ))}
            {issue.item_id && !targets.some((t) => t.id === issue.item_id) && (
              <option value={issue.item_id}>{issue.item_name} (삭제된 항목)</option>
            )}
          </select>
        </label>
        <label>
          발생일
          <input
            type="date"
            required
            value={issue.occurred_on}
            onChange={(e) => change({ occurred_on: e.target.value })}
          />
        </label>
        <label>
          증상 (필수)
          <textarea
            rows={3}
            value={issue.symptom}
            onChange={(e) => change({ symptom: e.target.value })}
          />
        </label>
        <label>
          원인
          <textarea rows={2} value={issue.cause} onChange={(e) => change({ cause: e.target.value })} />
        </label>
        <label>
          조치 내용
          <textarea
            rows={2}
            value={issue.action}
            onChange={(e) => change({ action: e.target.value })}
          />
        </label>
        <div className="row resolved">
          <label className="inline">
            <input
              type="checkbox"
              checked={issue.resolved}
              onChange={(e) =>
                change({ resolved: e.target.checked, resolved_on: e.target.checked ? today() : null })
              }
            />
            해결됨
          </label>
          {issue.resolved && (
            <input
              type="date"
              aria-label="해결일"
              required
              value={issue.resolved_on ?? ''}
              onChange={(e) => change({ resolved_on: e.target.value })}
            />
          )}
        </div>

        <div className="photos">
          {issue.photos.map((p) => (
            <div key={p.id}>
              {p.stored ? (
                <a href={`/api/photos/${p.id}`} target="_blank" rel="noreferrer">
                  <img src={`/api/photos/${p.id}?thumb=1`} alt="첨부 사진 크게 보기" />
                </a>
              ) : (
                <span className="muted">사진 파일 없음</span>
              )}
              <button
                type="button"
                aria-label="사진 빼기"
                onClick={() => change({ photos: issue.photos.filter((x) => x !== p) })}
              >
                ×
              </button>
            </div>
          ))}
          {added.map((p) => (
            <div key={p.id}>
              <img src={p.url} alt="추가할 사진" />
              <button
                type="button"
                aria-label="사진 빼기"
                onClick={() => {
                  URL.revokeObjectURL(p.url);
                  setAdded(added.filter((x) => x !== p));
                }}
              >
                ×
              </button>
            </div>
          ))}
          {reading > 0 && <div className="muted">읽는 중...</div>}
        </div>
        <div className="row">
          <button type="button" className="btn grow phone" onClick={() => camera.current?.click()}>
            사진 찍기
          </button>
          <button type="button" className="btn grow" onClick={() => album.current?.click()}>
            앨범에서 선택
          </button>
        </div>
        {picker(camera, true)}
        {picker(album, false)}
        <p className="muted desktop">사진을 끌어다 놓거나 캡처 후 Ctrl+V로도 넣을 수 있습니다.</p>
      </fieldset>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="actions">
        {!isNew && (
          <button type="button" className="btn danger-text" onClick={remove} disabled={saving}>
            삭제
          </button>
        )}
        <Link className="btn" to={backUrl}>
          취소
        </Link>
        <button className="btn primary" disabled={saving || reading > 0}>
          {saving ? '저장하는 중...' : '저장'}
        </button>
      </div>
    </form>
  );
}
