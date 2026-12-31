import { useQuery } from '@tanstack/react-query';
import { Navigate } from 'react-router';
import { type Account, accountsQuery, api, meQuery, useAction } from './api';
import { PageHead, Panel, useUi } from './ui';

/** 관리자만 본다. 남의 설비 내용은 관리자에게도 보이지 않고 개수만 나온다. */
export function AccountsPage() {
  const ui = useUi();
  const me = useQuery(meQuery).data;
  const accounts = useQuery(accountsQuery);
  const reset = useAction((v: { id: string; password: string }) =>
    api('PUT', `/users/${v.id}/password`, { password: v.password }),
  );
  const remove = useAction((id: string) => api('DELETE', `/users/${id}`));

  const askPassword = async (a: Account) => {
    const password = await ui.prompt({
      title: `${a.nickname}님의 임시 비밀번호`,
      ok: '바꾸기',
      input: {
        value: '',
        label: '임시 비밀번호',
        hint: '10자 이상. 이 사람은 모든 기기에서 로그아웃됩니다. 로그인한 뒤 직접 바꾸라고 알려 주세요.',
      },
    });
    if (!password) return;
    reset.mutate(
      { id: a.id, password },
      { onError: ui.fail, onSuccess: () => ui.toast('임시 비밀번호로 바꿨습니다.') },
    );
  };
  const setAdmin = useAction((v: { id: string; admin: boolean }) =>
    api('PUT', `/users/${v.id}/admin`, { admin: v.admin }),
  );
  const askAdmin = async (a: Account, admin: boolean) => {
    const ok = await ui.confirm({
      title: admin ? '관리자로 지정' : '관리자 해제',
      message: admin
        ? `${a.nickname}(${a.username})님을 관리자로 지정할까요?\n모든 회원의 비밀번호를 바꾸고, 계정을 삭제하고, 다른 관리자를 지정하거나 해제할 수 있게 됩니다.`
        : `${a.nickname}(${a.username})님을 일반 회원으로 바꿀까요? 이 사람의 설비는 그대로입니다.`,
      ok: admin ? '지정' : '해제',
      danger: !admin,
    });
    if (ok) setAdmin.mutate({ id: a.id, admin }, { onError: ui.fail });
  };
  const askDelete = async (a: Account) => {
    const lost = a.equipments
      ? `이 사람이 만든 설비 ${a.equipments}개와 그 안의 체크리스트, 문제 기록, 사진도 모두 삭제됩니다. 함께 보던 사람도 볼 수 없게 됩니다.`
      : '이 사람이 만든 설비는 없습니다.';
    const ok = await ui.confirm({
      title: '계정 삭제',
      message: `${a.nickname}(${a.username}) 계정을 삭제할까요? 되돌릴 수 없습니다.\n${lost}`,
      ok: '삭제',
      danger: true,
    });
    if (ok) remove.mutate(a.id, { onError: ui.fail });
  };

  if (!me) return null;
  if (me.role !== 'admin') return <Navigate to="/" replace />;
  return (
    <main className="page">
      <PageHead
        title="회원관리"
        sub="관리자에게만 보이는 메뉴입니다. 다른 사람의 설비 내용은 초대받아야 볼 수 있습니다."
      />
      <Panel icon="users" title={accounts.data ? `회원 ${accounts.data.length}명` : '회원'}>
        <ul className="lines">
          {accounts.data?.map((a) => (
            <li key={a.id} className="row">
              <span className="avatar" aria-hidden="true">
                {a.nickname.slice(0, 1)}
              </span>
              <div className="grow">
                <b>{a.nickname}</b> <span className="muted">{a.username}</span>
                <div className="muted">설비 {a.equipments}개</div>
              </div>
              {a.role === 'admin' && <span className="badge s-Doing">관리자</span>}
              {a.id === me.id ? (
                <span className="muted">나</span>
              ) : (
                <button
                  type="button"
                  className="tap more"
                  aria-label={`${a.nickname} 계정 메뉴`}
                  onClick={(e) =>
                    ui.menu(
                      a.nickname,
                      a.role === 'admin'
                        ? [{ text: '관리자 해제', danger: true, run: () => askAdmin(a, false) }]
                        : [
                            { text: '관리자로 지정', run: () => askAdmin(a, true) },
                            { text: '임시 비밀번호 지정', run: () => askPassword(a) },
                            { text: '계정 삭제', danger: true, run: () => askDelete(a) },
                          ],
                      e.currentTarget.getBoundingClientRect(),
                    )
                  }
                >
                  ⋯
                </button>
              )}
            </li>
          ))}
        </ul>
        {accounts.error && <p className="error">{accounts.error.message}</p>}
      </Panel>
    </main>
  );
}
