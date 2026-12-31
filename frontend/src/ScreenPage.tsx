import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { equipmentLabel, equipmentsQuery, screensQuery } from './api';
import { Icon } from './icons';
import { canShare, startSharing, stopSharing, useSharing, type Watch, watchScreen } from './screen';
import { PageHead, Panel, useUi } from './ui';
import { lastEquipment } from './util';

/** 공유하는 동안 어느 메뉴에서나 보이는 표시 */
export function SharingBar() {
  const sharing = useSharing();
  if (!sharing) return null;
  return (
    <div className="sharing-bar" role="status">
      <span className="grow">내 화면을 공유하고 있습니다.</span>
      <button type="button" className="btn small" onClick={() => stopSharing()}>
        공유 중지
      </button>
    </div>
  );
}

export function ScreenPage() {
  const screens = useQuery(screensQuery);
  const equipments = useQuery(equipmentsQuery).data;
  const [watching, setWatching] = useState<{ id: string; title: string } | null>(null);
  const others = screens.data?.filter((s) => !s.mine);
  const nameOf = (id: string) => {
    const e = equipments?.find((x) => x.id === id);
    return e ? equipmentLabel(e) : '';
  };
  return (
    <main className="page">
      <PageHead
        title="화면 공유"
        sub="같은 설비에 초대된 사람끼리 PC 화면을 봅니다. 보기 전용이고 영상은 저장되지 않습니다."
      />
      {watching && (
        <Player
          key={watching.id}
          id={watching.id}
          title={watching.title}
          onClose={() => setWatching(null)}
        />
      )}
      <div className="cols">
        <Panel icon="screen" title="공유 중인 화면">
          {others?.length === 0 && <p className="muted">지금 공유 중인 화면이 없습니다.</p>}
          <ul className="lines">
            {others?.map((s) => (
              <li key={s.id} className="row">
                <span className="avatar" aria-hidden="true">
                  {s.nickname.slice(0, 1)}
                </span>
                <div className="grow">
                  <b>{s.nickname}</b>
                  <div className="muted">
                    {nameOf(s.equipment_id)} · {s.started_at.slice(11, 16)}부터
                  </div>
                </div>
                {watching?.id === s.id ? (
                  <span className="badge s-Doing">보는 중</span>
                ) : (
                  <button
                    type="button"
                    className="btn small primary"
                    onClick={() => setWatching({ id: s.id, title: `${s.nickname}님의 화면` })}
                  >
                    보기
                  </button>
                )}
              </li>
            ))}
          </ul>
          {screens.error && <p className="error">{screens.error.message}</p>}
        </Panel>
        <SharePanel />
      </div>
    </main>
  );
}

function SharePanel() {
  const ui = useUi();
  const sharing = useSharing();
  const equipments = useQuery(equipmentsQuery).data;
  const [picked, setPicked] = useState(lastEquipment.get());
  const [busy, setBusy] = useState(false);
  const mine = equipments?.filter((e) => e.role !== 'viewer') ?? [];
  const equipment = mine.find((e) => e.id === picked) ?? mine[0];

  const start = async () => {
    setBusy(true);
    try {
      await startSharing(equipment!.id, ui.toast);
    } catch (e) {
      // 화면 고르는 창에서 취소하면 NotAllowedError가 온다.
      if (!(e instanceof DOMException)) ui.fail(e);
      else if (e.name !== 'NotAllowedError') ui.toast('이 화면을 가져오지 못했습니다. 다른 창을 골라 보세요.');
    } finally {
      setBusy(false);
    }
  };

  if (sharing) {
    const target = equipments?.find((e) => e.id === sharing.equipmentId);
    return (
      <Panel icon="users" title="내 화면 공유 중">
        <Preview stream={sharing.stream} />
        <p className="muted">
          {target && `${equipmentLabel(target)}에 초대된 사람이 볼 수 있습니다. `}
          {sharing.viewers.length
            ? `보는 사람: ${sharing.viewers.map((v) => v.nickname).join(', ')}`
            : '아직 보는 사람이 없습니다.'}
        </p>
        <button type="button" className="btn danger wide" onClick={() => stopSharing()}>
          공유 중지
        </button>
      </Panel>
    );
  }
  return (
    <Panel icon="upload" title="내 화면 공유">
      {!canShare ? (
        <p className="muted">폰에서는 보기만 할 수 있습니다. 공유는 PC 브라우저에서 시작하세요.</p>
      ) : !equipment ? (
        <p className="muted">
          공유할 설비가 없습니다. 설비를 만들거나 수정 권한으로 초대받아야 합니다.
        </p>
      ) : (
        <>
          <label>
            볼 수 있는 사람
            <select value={equipment.id} onChange={(e) => setPicked(e.target.value)}>
              {mine.map((e) => (
                <option key={e.id} value={e.id}>
                  {equipmentLabel(e)}에 초대된 사람
                </option>
              ))}
            </select>
          </label>
          <p className="muted">
            버튼을 누르면 브라우저가 공유할 화면이나 창을 묻습니다. 필요한 창만 고르면 다른 내용은
            보이지 않습니다.
          </p>
          <button type="button" className="btn primary wide" disabled={busy} onClick={start}>
            내 화면 공유
          </button>
        </>
      )}
    </Panel>
  );
}

function Preview({ stream }: { stream: MediaStream }) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    ref.current!.srcObject = stream;
  }, [stream]);
  return <video ref={ref} className="screen" autoPlay muted playsInline />;
}

function Player({ id, title, onClose }: { id: string; title: string; onClose: () => void }) {
  const [attempt, setAttempt] = useState(0);
  const [watch, setWatch] = useState<Watch>({ state: 'connecting' });
  const box = useRef<HTMLDivElement>(null);
  const retry = () => {
    setWatch({ state: 'connecting' });
    setAttempt((n) => n + 1);
  };
  useEffect(
    () =>
      watchScreen(id, (w) => {
        // 폰 화면이 꺼졌다 켜지는 등 보다가 끊기면 다시 연결한다.
        if (w.state === 'failed' && w.lost) retry();
        else setWatch(w);
      }),
    [id, attempt],
  );

  const fullscreen = () => {
    const video = box.current!.querySelector('video')!;
    // 아이폰은 video 전용 전체 화면만 된다.
    if (video.requestFullscreen) void video.requestFullscreen();
    else (video as { webkitEnterFullscreen?: () => void }).webkitEnterFullscreen?.();
  };

  return (
    <section className="card panel" ref={box}>
      <header className="panel-head">
        <h2 className="grow">{title}</h2>
        {watch.state === 'playing' && (
          <button type="button" className="btn small" onClick={fullscreen}>
            전체 화면
          </button>
        )}
        <button type="button" className="btn small" onClick={onClose}>
          닫기
        </button>
      </header>
      {watch.state === 'playing' ? (
        <>
          <Preview stream={watch.stream} />
          <p className="muted">
            {watch.route === 'relay' && 'Cloudflare 중계로 보고 있습니다.'}
            {watch.route === 'direct' && '직접 연결로 보고 있습니다.'}
          </p>
        </>
      ) : (
        <div className="screen waiting">
          {watch.state === 'connecting' ? (
            <p>
              <Icon name="clock" /> 연결하는 중...
            </p>
          ) : (
            <>
              <p role="alert">{watch.message}</p>
              <button type="button" className="btn" onClick={retry}>
                다시 연결
              </button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
