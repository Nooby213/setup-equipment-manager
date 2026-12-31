import { useQuery, useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useEffect, useState } from 'react';
import { createBrowserRouter, Navigate, NavLink, Outlet, RouterProvider } from 'react-router';
import { AccountsPage } from './AccountsPage';
import { api, ApiError, connection, meQuery, type User } from './api';
import { Icon } from './icons';
import { NoticeBell } from './Members';
import { ReportPage } from './ReportPage';
import { ScreenPage, SharingBar } from './ScreenPage';
import { LogoutButton, SettingsPage } from './SettingsPage';
import { TemplatePage } from './TemplatePage';
import { Workspace } from './Workspace';

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Workspace /> },
      { path: '/units/:unitId', element: <Workspace /> },
      { path: '/units/:unitId/issues', element: <Workspace /> },
      { path: '/units/:unitId/issues/:issueId', element: <Workspace /> },
      { path: '/report', element: <ReportPage /> },
      { path: '/templates', element: <TemplatePage /> },
      { path: '/screen', element: <ScreenPage /> },
      { path: '/members', element: <AccountsPage /> },
      { path: '/settings', element: <SettingsPage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
]);

const Brand = () => (
  <span className="brand">
    <img src="/icon.svg" alt="" width="30" height="30" />
    CheckBoard
  </span>
);

function Layout() {
  const me = useQuery(meQuery).data;
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    const on = () => setOffline(false);
    const off = () => setOffline(true);
    connection.addEventListener('online', on);
    connection.addEventListener('offline', off);
    return () => {
      connection.removeEventListener('online', on);
      connection.removeEventListener('offline', off);
    };
  }, []);
  if (!me) return <p className="empty">불러오는 중...</p>;
  return (
    <div className="app">
      <header className="top">
        <Brand />
        <span className="who" title={me.username}>
          <span className="avatar" aria-hidden="true">
            {me.nickname.slice(0, 1)}
          </span>
          <span className="who-name">{me.nickname}</span>
        </span>
        <NoticeBell />
        <LogoutButton />
      </header>
      <nav className="nav" aria-label="메뉴">
        <NavLink to="/" className={() => (/^\/($|units)/.test(location.pathname) ? 'active' : '')}>
          <Icon name="board" />
          설비 셋업
        </NavLink>
        <NavLink to="/report">
          <Icon name="report" />
          일일 보고서
        </NavLink>
        <NavLink to="/templates">
          <Icon name="layers" />
          템플릿
        </NavLink>
        <NavLink to="/screen">
          <Icon name="screen" />
          화면 공유
        </NavLink>
        {me.role === 'admin' && (
          <NavLink to="/members">
            <Icon name="users" />
            회원관리
          </NavLink>
        )}
        <NavLink to="/settings">
          <Icon name="sliders" />
          설정
        </NavLink>
      </nav>
      <div className="content">
        {offline && (
          <div className="offline" role="status">
            서버와 연결이 끊겼습니다. 연결되면 자동으로 다시 불러옵니다.
          </div>
        )}
        <SharingBar />
        <Outlet />
      </div>
    </div>
  );
}

export function App() {
  const client = useQueryClient();
  const [auth, setAuth] = useState<'checking' | 'in' | 'out' | 'error'>('checking');
  // 로그인이 풀려도 작성 중인 내용이 사라지지 않도록, 한 번 연 화면은 로그인 창 뒤에 그대로 둔다.
  const [opened, setOpened] = useState(false);

  useEffect(() => {
    const out = () => setAuth('out');
    connection.addEventListener('unauthorized', out);
    return () => connection.removeEventListener('unauthorized', out);
  }, []);

  useEffect(() => {
    if (auth !== 'checking') return;
    api<User>('GET', '/me').then(
      (me) => {
        client.setQueryData(meQuery.queryKey, me);
        setAuth('in');
        setOpened(true);
      },
      (e) => e instanceof ApiError && e.status !== 401 && setAuth('error'),
    );
  }, [auth, client]);

  return (
    <>
      {opened && <RouterProvider router={router} />}
      {auth === 'error' && !opened && (
        <div className="login">
          <p>서버에 연결할 수 없습니다.</p>
          <button type="button" className="btn" onClick={() => setAuth('checking')}>
            다시 시도
          </button>
        </div>
      )}
      {auth === 'out' && (
        <Login
          onDone={(user) => {
            const before = client.getQueryData(meQuery.queryKey);
            // 다른 사람으로 로그인하면 앞 사람의 화면과 입력이 남지 않게 처음부터 연다.
            if (opened && before?.id !== user.id) return location.assign('/');
            client.setQueryData(meQuery.queryKey, user);
            setAuth('in');
            setOpened(true);
            void client.invalidateQueries();
          }}
        />
      )}
    </>
  );
}

function Login({ onDone }: { onDone: (user: User) => void }) {
  const [signup, setSignup] = useState(false);
  const [show, setShow] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError('');
    try {
      onDone(await api<User>('POST', signup ? '/signup' : '/login', values));
    } catch (x) {
      setError((x as Error).message);
      setBusy(false);
    }
  };
  return (
    <div className="login split">
      <form onSubmit={submit}>
        <Brand />
        <h1>{signup ? '회원가입' : '로그인'}</h1>
        <p className="muted">
          {signup
            ? '가입하면 내 설비를 만들고, 초대받은 설비도 볼 수 있습니다.'
            : '설비 셋업 현황을 확인하고 기록하세요.'}
        </p>
        <label>
          {signup ? '아이디 (영문, 숫자 3자 이상)' : '아이디'}
          <input
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            required
            {...(signup && { minLength: 3, maxLength: 30, pattern: '[A-Za-z0-9_.\\-]+' })}
          />
        </label>
        {signup && (
          <label>
            이름 (닉네임)
            <input name="nickname" autoComplete="off" required maxLength={20} />
          </label>
        )}
        <label>
          {signup ? '비밀번호 (10자 이상)' : '비밀번호'}
          <input
            name="password"
            type={signup && show ? 'text' : 'password'}
            autoComplete={signup ? 'new-password' : 'current-password'}
            minLength={signup ? 10 : undefined}
            required
          />
        </label>
        {signup && (
          <label className="inline">
            <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />
            비밀번호 보기
          </label>
        )}
        <p className="error" role="alert">
          {error}
        </p>
        <button className="btn primary wide" disabled={busy}>
          {signup ? '가입' : '로그인'}
        </button>
        <button
          type="button"
          className="btn wide"
          onClick={() => {
            setSignup(!signup);
            setError('');
          }}
        >
          {signup ? '로그인으로 돌아가기' : '회원가입'}
        </button>
      </form>
      <div className="login-art" aria-hidden="true">
        <svg viewBox="0 0 600 800" preserveAspectRatio="xMidYMid slice">
          <path
            className="thin"
            d="M-40 560L300 220 640 560M-40 720L300 380 640 720M300 -120L640 220"
          />
          <path className="thick" d="M120 430l130 130 270-300" />
        </svg>
      </div>
    </div>
  );
}
