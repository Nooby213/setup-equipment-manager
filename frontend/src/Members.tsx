import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  api,
  type Equipment,
  equipmentsQuery,
  type Member,
  meQuery,
  type Notice,
  noticesQuery,
  presenceQuery,
  useAction,
} from './api';
import { Icon } from './icons';
import { Modal, useUi } from './ui';
import { lastEquipment } from './util';

const ROLE_TEXT = { owner: '소유자', editor: '보기와 수정', viewer: '보기만' };

const Face = ({ member: m }: { member: Member }) => (
  <span className={m.online ? 'avatar face online' : 'avatar face'} aria-hidden="true">
    {m.nickname.slice(0, 1)}
  </span>
);

/** 이 설비를 지금 같이 보고 있는 사람. 누르면 전체 멤버와 초대 창이 열린다. */
export function MemberBar({ eq, unitId }: { eq: Equipment; unitId: string }) {
  const isOwner = eq.role === 'owner';
  const me = useQuery(meQuery).data;
  const [open, setOpen] = useState(false);
  const { data: members, error } = useQuery({
    ...presenceQuery(eq.id, unitId),
    // 호기를 옮겨도 잠깐 비지 않게 한다. 설비가 바뀌면 이 컴포넌트를 새로 만든다.
    placeholderData: (old) => old,
  });
  const online = members?.filter((m) => m.online) ?? [];
  const others = online.filter((m) => m.id !== me?.id);
  const text = others.length
    ? `${others.map((m) => m.nickname).join(', ')}님이 같이 보는 중`
    : '지금은 나만 보는 중';
  return (
    <>
      <div className="card member-bar">
        <button type="button" className="grow row" onClick={() => setOpen(true)}>
          <span className="faces">
            {online.slice(0, 4).map((m) => (
              <Face key={m.id} member={m} />
            ))}
          </span>
          <span className="grow">
            <span className="member-text">
              {members ? text : (error?.message ?? '불러오는 중...')}
            </span>
            {members && <span className="muted">전체 멤버 {members.length}명</span>}
          </span>
        </button>
        <button type="button" className="btn small" onClick={() => setOpen(true)}>
          {isOwner ? '+ 초대' : '멤버 보기'}
        </button>
      </div>
      {open && <MembersDialog eq={eq} members={members ?? []} onClose={() => setOpen(false)} />}
    </>
  );
}

function MembersDialog(props: { eq: Equipment; members: Member[]; onClose: () => void }) {
  const { eq, members } = props;
  const ui = useUi();
  const isOwner = eq.role === 'owner';
  const me = useQuery(meQuery).data;
  const navigate = useNavigate();
  const path = `/equipments/${eq.id}/members`;
  const change = useAction((v: { id: string; role: string }) =>
    api('PATCH', `${path}/${v.id}`, { role: v.role }),
  );
  const remove = useAction((id: string) => api('DELETE', `${path}/${id}`));
  const leave = async (id: string) => {
    const message = `${eq.name} 설비에서 나갈까요?\n다시 보려면 ${eq.owner}님이 초대해야 합니다.`;
    if (!(await ui.confirm({ title: '나가기', message, ok: '나가기', danger: true }))) return;
    remove.mutate(id, {
      onError: ui.fail,
      onSuccess: () => {
        props.onClose();
        void navigate('/', { replace: true });
      },
    });
  };
  const where = (m: Member) => {
    if (!m.online) return '';
    const numbers = eq.units.filter((u) => m.unit_ids.includes(u.id)).map((u) => u.number);
    return numbers.length ? `${numbers.join(', ')}호기 보는 중` : '보는 중';
  };
  return (
    <Modal onClose={props.onClose} label={`${eq.name} 멤버`}>
      <h2>{eq.name} 멤버</h2>
      <p className="muted">
        초대받은 사람만 이 설비를 볼 수 있습니다. 초대는 소유자가 합니다.
      </p>
      <ul className="lines">
        {members.map((m) => (
          <li key={m.id} className="row member">
            <Face member={m} />
            <div className="grow">
              <b>{m.nickname}</b> <span className="muted">{m.username}</span>
              {m.online && <div className="online-text">{where(m)}</div>}
            </div>
            {isOwner && m.role !== 'owner' ? (
              <>
                <select
                  className="auto"
                  aria-label={`${m.nickname} 권한`}
                  value={m.role}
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
                    const message = `${m.nickname}님이 ${eq.name} 설비를 더는 볼 수 없게 할까요?\n이 사람이 남긴 기록은 그대로 있습니다.`;
                    const ask = { title: '내보내기', message, ok: '내보내기', danger: true };
                    if (await ui.confirm(ask)) remove.mutate(m.id, { onError: ui.fail });
                  }}
                >
                  내보내기
                </button>
              </>
            ) : (
              <>
                <span className="muted">{ROLE_TEXT[m.role]}</span>
                {!isOwner && m.id === me?.id && (
                  <button type="button" className="btn small" onClick={() => leave(m.id)}>
                    나가기
                  </button>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {isOwner && <InviteForm eq={eq} path={path} />}
      <div className="actions">
        <button type="button" className="btn" onClick={props.onClose}>
          닫기
        </button>
      </div>
    </Modal>
  );
}

function InviteForm({ eq, path }: { eq: Equipment; path: string }) {
  const ui = useUi();
  const [name, setName] = useState('');
  const [role, setRole] = useState<'editor' | 'viewer'>('editor');
  const invite = useAction(() => api<{ nickname: string }>('POST', path, { name, role }));
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        invite.mutate(undefined, {
          onSuccess: (user) => {
            setName('');
            ui.toast(`${user.nickname}님을 ${eq.name}에 초대했습니다.`);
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
      <div className="row invite-row">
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
  );
}

const inviteText = (n: Notice) =>
  `${n.invited_by ? `${n.invited_by}님이 ` : ''}${n.equipment_name} 설비 셋업에 초대했습니다.`;

/** 로그아웃 옆의 종. 읽지 않은 초대가 있으면 숫자가 붙는다. */
export function NoticeBell() {
  const ui = useUi();
  const client = useQueryClient();
  const navigate = useNavigate();
  const notices = useQuery(noticesQuery).data;
  /** 열어 둔 동안은 읽음으로 바뀌어도 새 알림 표시를 유지한다. */
  const [shown, setShown] = useState<Notice[] | null>(null);
  const see = useAction((equipment_ids: string[]) =>
    api('POST', '/notifications/seen', { equipment_ids }),
  );
  const unread = notices?.filter((n) => !n.seen) ?? [];

  const known = useRef<ReadonlySet<string> | null>(null);
  useEffect(() => {
    if (!notices) return;
    const before = known.current;
    known.current = new Set(notices.map((n) => n.equipment_id));
    const fresh = notices.filter((n) => !n.seen && !before?.has(n.equipment_id));
    if (!fresh.length) return;
    ui.toast(fresh.length > 1 ? `새 초대가 ${fresh.length}개 있습니다.` : inviteText(fresh[0]!));
    if (before) void client.invalidateQueries({ queryKey: equipmentsQuery.queryKey });
  }, [notices, ui, client]);

  const open = () => {
    setShown(notices ?? []);
    if (unread.length) see.mutate(unread.map((n) => n.equipment_id));
  };
  const go = (n: Notice) => {
    setShown(null);
    lastEquipment.set(n.equipment_id);
    void navigate('/', { state: n.equipment_id });
  };
  return (
    <>
      <button
        type="button"
        className="btn small bell"
        aria-label={unread.length ? `알림, 읽지 않음 ${unread.length}개` : '알림'}
        onClick={open}
      >
        <Icon name="bell" />
        {unread.length > 0 && <span className="count">{unread.length}</span>}
      </button>
      {shown && (
        <Modal onClose={() => setShown(null)} label="알림">
          <h2>알림</h2>
          {shown.length === 0 && <p className="empty">받은 알림이 없습니다.</p>}
          <ul className="lines notices">
            {shown.map((n) => (
              <li key={n.equipment_id}>
                <button type="button" className={n.seen ? '' : 'new'} onClick={() => go(n)}>
                  {inviteText(n)}
                  <span className="muted">
                    {n.created_at.slice(0, 16).replace('T', ' ')} · {ROLE_TEXT[n.role]}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="actions">
            <button type="button" className="btn" onClick={() => setShown(null)}>
              닫기
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
