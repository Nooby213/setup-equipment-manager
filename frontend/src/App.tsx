import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useEffect, useState } from 'react';
import { createBrowserRouter, Navigate, NavLink, Outlet, RouterProvider } from 'react-router';
import { api, ApiError, connection } from './api';
import { ReportPage } from './ReportPage';
import { SettingsPage } from './SettingsPage';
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
      { path: '/settings', element: <SettingsPage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
]);

function Layout() {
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
  return (
    <div className="app">
      <nav className="nav">
        <span className="brand">CheckBoard</span>
        <NavLink to="/" className={() => (/^\/($|units)/.test(location.pathname) ? 'active' : '')}>
          호기
        </NavLink>
        <NavLink to="/report">일일 보고서</NavLink>
        <NavLink to="/templates">템플릿</NavLink>
        <NavLink to="/settings">설정</NavLink>
      </nav>
      {offline && (
        <div className="offline" role="status">
          서버와 연결이 끊겼습니다. 연결되면 자동으로 다시 불러옵니다.
        </div>
      )}
      <Outlet />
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
    api('GET', '/me').then(
      () => {
        setAuth('in');
        setOpened(true);
      },
      (e) => e instanceof ApiError && e.status !== 401 && setAuth('error'),
    );
  }, [auth]);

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
          onDone={() => {
            setAuth('in');
            setOpened(true);
            void client.invalidateQueries();
          }}
        />
      )}
    </>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api('POST', '/login', Object.fromEntries(form));
      onDone();
    } catch (x) {
      setError((x as Error).message);
      setBusy(false);
    }
  };
  return (
    <div className="login">
      <form onSubmit={submit}>
        <h1>CheckBoard</h1>
        <label>
          아이디
          <input name="username" autoComplete="username" autoCapitalize="none" required />
        </label>
        <label>
          비밀번호
          <input name="password" type="password" autoComplete="current-password" required />
        </label>
        <p className="error" role="alert">
          {error}
        </p>
        <button className="btn primary wide" disabled={busy}>
          로그인
        </button>
      </form>
    </div>
  );
}
