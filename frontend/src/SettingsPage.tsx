import { useQuery, useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { api, connection, fileForm, useAction } from './api';
import { useUi } from './ui';
import { shrinkPhoto } from './util';

interface ImportResult {
  equipments: number;
  units: number;
  issues: number;
  logs: number;
  days: number;
  skipped_units: number;
}

export function SettingsPage() {
  const client = useQueryClient();
  const ui = useUi();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: () => api<{ username: string }>('GET', '/me'),
  });
  const logout = async () => {
    try {
      await api('POST', '/logout');
      client.clear();
      connection.dispatchEvent(new Event('unauthorized'));
    } catch (e) {
      ui.fail(e);
    }
  };
  return (
    <main className="page narrow">
      <h1>설정</h1>
      <ImportData />
      <Password />
      <h2>로그인</h2>
      <div className="row">
        <span className="grow">{me.data?.username}</span>
        <button type="button" className="btn" onClick={logout}>
          로그아웃
        </button>
      </div>
    </main>
  );
}

function ImportData() {
  const ui = useUi();
  const [progress, setProgress] = useState('');
  const missing = useQuery({
    queryKey: ['missing-photos'],
    queryFn: () => api<string[]>('GET', '/import/photos'),
  });
  const data = useAction((file: File) =>
    api<ImportResult>('POST', '/import/data', fileForm(file, 'data.json')),
  );
  const photos = useAction(async (files: File[]) => {
    const wanted = new Set(missing.data);
    const targets = files.filter((f) => wanted.has(f.name));
    let failed = 0;
    for (const [i, file] of targets.entries()) {
      setProgress(`사진 올리는 중 ${i + 1} / ${targets.length}`);
      try {
        const query = new URLSearchParams({ name: file.name });
        await api('POST', `/import/photos?${query}`, fileForm(await shrinkPhoto(file), 'photo.jpg'));
      } catch {
        failed += 1;
      }
    }
    setProgress(`사진 ${targets.length - failed}장을 올렸습니다.${failed ? ` 실패 ${failed}장` : ''}`);
  });
  const r = data.data;
  const left = missing.data?.length ?? 0;
  return (
    <section>
      <h2>기존 CheckBoard 데이터 가져오기</h2>
      <p className="muted">
        회사 PC의 %LocalAppData%\CheckBoard 폴더에 있는 data.json을 선택하세요. 이미 있는 호기는 건너뛰므로
        여러 번 실행해도 됩니다.
      </p>
      <label>
        1. data.json
        <input
          type="file"
          accept=".json,application/json"
          disabled={data.isPending}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) data.mutate(file, { onError: ui.fail });
            e.target.value = '';
          }}
        />
      </label>
      {data.error && (
        <p className="error" role="alert">
          {data.error.message}
        </p>
      )}
      {r && (
        <p className="notice" role="status">
          설비 {r.equipments}개, 호기 {r.units}대, 문제 기록 {r.issues}건, 추가 작업 {r.logs}건, 날짜별 기록{' '}
          {r.days}일을 가져왔습니다.
          {r.skipped_units > 0 && ` 이미 있는 호기 ${r.skipped_units}대는 건너뛰었습니다.`}
        </p>
      )}
      {left > 0 && (
        <label>
          2. photos 폴더의 사진 전체 선택 (남은 사진 {left}장)
          <input
            type="file"
            accept="image/*"
            multiple
            disabled={photos.isPending}
            onChange={(e) => {
              photos.mutate([...(e.target.files ?? [])]);
              e.target.value = '';
            }}
          />
        </label>
      )}
      {progress && <p role="status">{progress}</p>}
    </section>
  );
}

function Password() {
  const ui = useUi();
  const [error, setError] = useState('');
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    setError('');
    if (values.new !== values.again) return setError('새 비밀번호가 서로 다릅니다.');
    try {
      await api('PUT', '/password', { current: values.current, new: values.new });
      form.reset();
      ui.toast('비밀번호를 바꿨습니다. 다른 기기는 다시 로그인해야 합니다.');
    } catch (x) {
      setError((x as Error).message);
    }
  };
  return (
    <form onSubmit={submit}>
      <h2>비밀번호 변경</h2>
      <label>
        현재 비밀번호
        <input name="current" type="password" autoComplete="current-password" required />
      </label>
      <label>
        새 비밀번호 (10자 이상)
        <input name="new" type="password" autoComplete="new-password" minLength={10} required />
      </label>
      <label>
        새 비밀번호 확인
        <input name="again" type="password" autoComplete="new-password" required />
      </label>
      <p className="error" role="alert">
        {error}
      </p>
      <button className="btn">변경</button>
    </form>
  );
}
