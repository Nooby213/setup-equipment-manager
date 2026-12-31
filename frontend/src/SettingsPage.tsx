import { useQuery, useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { Link } from 'react-router';
import { api, fileForm, membersQuery, meQuery, useAction, type User } from './api';
import { Icon } from './icons';
import { PageHead, Panel, useUi } from './ui';
import { shrinkPhoto } from './util';

interface ImportResult {
  equipments: number;
  templates: number;
  units: number;
  issues: number;
  logs: number;
  days: number;
  skipped_units: number;
  /** 이미 템플릿이 있어 바꾸지 않은 설비 이름 */
  skipped_templates: string[];
}

export function LogoutButton() {
  const client = useQueryClient();
  const ui = useUi();
  const logout = async () => {
    try {
      await api('POST', '/logout');
      client.clear();
      location.assign('/');
    } catch (e) {
      ui.fail(e);
    }
  };
  return (
    <button type="button" className="btn small logout" onClick={logout}>
      <Icon name="logout" />
      로그아웃
    </button>
  );
}

export function SettingsPage() {
  const me = useQuery(meQuery).data;
  if (!me) return null;
  return (
    <main className="page">
      <PageHead title="설정" sub="함께 보는 사람과 내 계정을 관리합니다." />
      <div className="cols">
        <div className="stack">
          <Members me={me} />
          <Profile me={me} />
        </div>
        <div className="stack">
          <Password />
          {me.role !== 'viewer' && <ImportData />}
        </div>
      </div>
    </main>
  );
}

const ROLE_TEXT = { owner: '관리자', editor: '보기와 수정', viewer: '보기만' };

function Members({ me }: { me: User }) {
  const ui = useUi();
  const members = useQuery(membersQuery);
  const [name, setName] = useState('');
  const [role, setRole] = useState<'editor' | 'viewer'>('editor');
  const isOwner = me.role === 'owner';
  const invite = useAction(() => api<User>('POST', '/members', { name, role }));
  const change = useAction((v: { id: string; role: string }) =>
    api('PATCH', `/members/${v.id}`, { role: v.role }),
  );
  const remove = useAction((id: string) => api('DELETE', `/members/${id}`));

  return (
    <Panel icon="users" title="함께 보는 사람">
      <ul className="lines">
        {members.data?.map((m) => (
          <li key={m.id} className="row">
            <span className="avatar" aria-hidden="true">
              {m.nickname.slice(0, 1)}
            </span>
            <div className="grow">
              <b>{m.nickname}</b> <span className="muted">{m.username}</span>
            </div>
            {isOwner && m.role !== 'owner' ? (
              <>
                <select
                  className="auto"
                  aria-label={`${m.nickname} 권한`}
                  value={m.role ?? ''}
                  onChange={(e) =>
                    change.mutate({ id: m.id, role: e.target.value }, { onError: ui.fail })
                  }
                >
                  <option value="editor">{ROLE_TEXT.editor}</option>
                  <option value="viewer">{ROLE_TEXT.viewer}</option>
                </select>
                <button
                  type="button"
                  className="btn small"
                  onClick={async () => {
                    const message = `${m.nickname}님이 더는 볼 수 없게 할까요? 이 사람이 남긴 기록은 그대로 있습니다.`;
                    if (
                      await ui.confirm({ title: '내보내기', message, ok: '내보내기', danger: true })
                    )
                      remove.mutate(m.id, { onError: ui.fail });
                  }}
                >
                  내보내기
                </button>
              </>
            ) : (
              <span className="muted">{m.role && ROLE_TEXT[m.role]}</span>
            )}
          </li>
        ))}
      </ul>
      {isOwner && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            invite.mutate(undefined, {
              onSuccess: (user) => {
                setName('');
                ui.toast(`${user.nickname}님을 초대했습니다.`);
              },
            });
          }}
        >
          <label>
            초대할 사람의 아이디나 이름(닉네임)
            <input
              required
              autoCapitalize="none"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <p className="muted">상대방이 먼저 이 사이트에서 가입해야 초대할 수 있습니다.</p>
          <p className="error" role="alert">
            {invite.error?.message}
          </p>
          <div className="row">
            <select
              className="grow"
              aria-label="초대할 권한"
              value={role}
              onChange={(e) => setRole(e.target.value as typeof role)}
            >
              <option value="editor">{ROLE_TEXT.editor}</option>
              <option value="viewer">{ROLE_TEXT.viewer}</option>
            </select>
            <button className="btn primary" disabled={invite.isPending}>
              초대
            </button>
          </div>
        </form>
      )}
    </Panel>
  );
}

function Profile({ me }: { me: User }) {
  const ui = useUi();
  const change = useAction((nickname: string) => api('PATCH', '/me', { nickname }));
  const rename = async () => {
    const name = await ui.prompt({ title: '이름 변경', input: { value: me.nickname } });
    if (name && name !== me.nickname) change.mutate(name, { onError: ui.fail });
  };
  return (
    <Panel icon="user" title="내 계정">
      <div className="row">
        <div className="grow">
          <b>{me.nickname}</b> <span className="muted">{me.username}</span>
        </div>
        <button type="button" className="btn" onClick={rename}>
          이름 변경
        </button>
      </div>
    </Panel>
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
        await api(
          'POST',
          `/import/photos?${query}`,
          fileForm(await shrinkPhoto(file), 'photo.jpg'),
        );
      } catch {
        failed += 1;
      }
    }
    setProgress(
      `사진 ${targets.length - failed}장을 올렸습니다.${failed ? ` 실패 ${failed}장` : ''}`,
    );
  });
  const r = data.data;
  const left = missing.data?.length ?? 0;
  return (
    <Panel icon="upload" title="기존 CheckBoard 데이터 가져오기">
      <p className="muted">
        회사 PC의 %LocalAppData%\CheckBoard 폴더에 있는 data.json을 선택하세요. 이미 있는
        템플릿과 호기는 건너뛰므로 여러 번 실행해도 됩니다.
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
          설비 {r.equipments}개, 템플릿 {r.templates}개, 호기 {r.units}대, 문제 기록 {r.issues}건,
          추가 작업 {r.logs}건, 날짜별 기록 {r.days}일을 가져왔습니다.
          {r.skipped_units > 0 && ` 이미 있는 호기 ${r.skipped_units}대는 건너뛰었습니다.`}
        </p>
      )}
      {r && r.skipped_templates.length > 0 && (
        <p className="notice" role="status">
          이미 템플릿이 있는 설비({r.skipped_templates.join(', ')})는 템플릿을 바꾸지 않았습니다.
          바꾸려면 <Link to="/templates">템플릿</Link> 화면에서 설비를 고르고 가져오기를 누르세요.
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
    </Panel>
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
    <Panel icon="lock" title="비밀번호 변경">
      <form onSubmit={submit}>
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
        <button className="btn primary">변경</button>
      </form>
    </Panel>
  );
}
