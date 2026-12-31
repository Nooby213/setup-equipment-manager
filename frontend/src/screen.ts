import { useSyncExternalStore } from 'react';
import { api, ApiError, connection } from './api';

interface Ice {
  ice_servers: RTCIceServer[];
  /** Cloudflare 중계를 쓸 수 있는지 */
  relay: boolean;
}
interface Signal {
  id: string;
  nickname: string;
  /** 아직 답하지 않은 연결 요청 */
  offer: string | null;
}

const MAX_BITRATE = 2_500_000;
const CONNECT_TIMEOUT = 30_000;

export const canShare = 'mediaDevices' in navigator && 'getDisplayMedia' in navigator.mediaDevices;

/** 연결 경로를 다 찾은 뒤 한 번에 보낸다. 경로를 하나씩 주고받지 않아도 되어 서버가 단순해진다. */
async function gathered(pc: RTCPeerConnection): Promise<string> {
  if (pc.iceGatheringState !== 'complete')
    await new Promise<void>((done) => {
      // 막힌 망에서는 끝까지 기다리면 너무 오래 걸린다.
      const timer = setTimeout(done, 5000);
      pc.addEventListener('icegatheringstatechange', () => {
        if (pc.iceGatheringState !== 'complete') return;
        clearTimeout(timer);
        done();
      });
    });
  return pc.localDescription!.sdp;
}

// ───────── 공유하는 쪽 ─────────

export interface Sharing {
  id: string;
  equipmentId: string;
  stream: MediaStream;
  viewers: { id: string; nickname: string }[];
}

let sharing: Sharing | null = null;
let ticker: Worker | null = null;
let onEnded: ((message: string) => void) | null = null;
const peers = new Map<string, RTCPeerConnection>();
const listeners = new Set<() => void>();

function update(next: Sharing | null) {
  sharing = next;
  for (const run of listeners) run();
}
/** 메뉴를 옮겨 다녀도 공유가 이어지도록 화면 밖에 둔다. */
export const useSharing = () =>
  useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => sharing,
  );

function drop(id: string) {
  peers.get(id)?.close();
  peers.delete(id);
}

export function stopSharing(message = '') {
  if (!sharing) return;
  const { id, stream } = sharing;
  ticker?.terminate();
  for (const key of [...peers.keys()]) drop(key);
  for (const track of stream.getTracks()) track.stop();
  update(null);
  // 창을 닫는 중에도 보내지도록 keepalive로 부른다. 못 보내도 서버가 20초 뒤 정리한다.
  void fetch(`/api/screens/${id}`, { method: 'DELETE', keepalive: true }).catch(() => {});
  if (message) onEnded?.(message);
}
addEventListener('pagehide', () => stopSharing());
connection.addEventListener('unauthorized', () => stopSharing());

async function answer(share: Sharing, viewer: Signal) {
  const { ice_servers } = await api<Ice>('GET', '/screens/ice');
  if (sharing?.id !== share.id) return;
  const pc = new RTCPeerConnection({ iceServers: ice_servers });
  peers.set(viewer.id, pc);
  await pc.setRemoteDescription({ type: 'offer', sdp: viewer.offer! });
  const sender = pc.addTrack(share.stream.getVideoTracks()[0]!, share.stream);
  await pc.setLocalDescription();
  const sdp = await gathered(pc);
  const params = sender.getParameters();
  for (const e of params.encodings) e.maxBitrate = MAX_BITRATE;
  await sender.setParameters(params);
  await api('PUT', `/screens/${share.id}/viewers/${viewer.id}`, { sdp });
}

export async function startSharing(equipmentId: string, ended: (message: string) => void) {
  const stream = await navigator.mediaDevices.getDisplayMedia({
    video: { frameRate: { max: 15 } },
    audio: false,
  });
  const track = stream.getVideoTracks()[0]!;
  track.contentHint = 'detail'; // 움직임보다 글자가 잘 보이게
  let id: string;
  try {
    ({ id } = await api<{ id: string }>('POST', `/equipments/${equipmentId}/screens`));
  } catch (e) {
    track.stop();
    throw e;
  }
  stopSharing();
  onEnded = ended;
  update({ id, equipmentId, stream, viewers: [] });
  // 브라우저의 '공유 중지' 버튼이나 공유하던 창을 닫은 경우
  track.addEventListener('ended', () => sharing?.id === id && stopSharing('화면 공유를 멈췄습니다.'));

  const answering = new Set<string>();
  let busy = false;
  const tick = async () => {
    if (busy || sharing?.id !== id) return;
    busy = true;
    try {
      const viewers = await api<Signal[]>('POST', `/screens/${id}/signal`);
      if (sharing?.id !== id) return;
      // 나갔거나 초대가 취소된 사람에게는 영상을 끊는다.
      for (const key of [...peers.keys()]) if (!viewers.some((v) => v.id === key)) drop(key);
      const names = (list: { id: string }[]) => list.map((v) => v.id).join();
      if (names(viewers) !== names(sharing.viewers)) update({ ...sharing, viewers });
      for (const v of viewers) {
        if (!v.offer || answering.has(v.id)) continue;
        answering.add(v.id);
        answer(sharing, v).catch(() => {
          drop(v.id);
          answering.delete(v.id); // 다음 신호 때 다시 시도한다
        });
      }
    } catch (e) {
      if (sharing?.id === id && e instanceof ApiError && e.status >= 400 && e.status < 500)
        stopSharing('화면 공유가 끝났습니다. 다시 공유해 주세요.');
    } finally {
      busy = false;
    }
  };
  ticker = new Worker(new URL('./ticker.ts', import.meta.url), { type: 'module' });
  ticker.onmessage = () => void tick();
  void tick();
}

// ───────── 보는 쪽 ─────────

export type Watch =
  | { state: 'connecting' }
  | { state: 'playing'; stream: MediaStream; route: '' | 'direct' | 'relay' }
  /** lost: 보다가 끊겼으니 다시 연결해 볼 만하다 */
  | { state: 'failed'; message: string; lost: boolean };

async function routeOf(pc: RTCPeerConnection): Promise<'' | 'direct' | 'relay'> {
  const stats = await pc.getStats();
  let route: '' | 'direct' | 'relay' = '';
  stats.forEach((s) => {
    if (s.type !== 'candidate-pair' || !s.nominated || s.state !== 'succeeded') return;
    const kinds = [stats.get(s.localCandidateId), stats.get(s.remoteCandidateId)];
    route = kinds.some((c) => c?.candidateType === 'relay') ? 'relay' : 'direct';
  });
  return route;
}

/** 공유 화면에 연결한다. 돌려받은 함수를 부르면 그만 본다. */
export function watchScreen(shareId: string, report: (w: Watch) => void): () => void {
  let closed = false;
  let relay = false;
  let playing = false;
  let viewerId = '';
  let pc: RTCPeerConnection | null = null;
  let poll = 0;
  let timeout = 0;

  const close = () => {
    closed = true;
    clearTimeout(poll);
    clearTimeout(timeout);
    pc?.close();
    if (viewerId)
      void fetch(`/api/screens/${shareId}/viewers/${viewerId}`, {
        method: 'DELETE',
        keepalive: true,
      }).catch(() => {});
  };
  const fail = (message: string) => {
    if (closed) return;
    close();
    report({ state: 'failed', message, lost: playing });
  };
  const noRoute = () =>
    fail(
      relay
        ? '연결하지 못했습니다. 네트워크가 화면 공유를 막고 있을 수 있습니다.'
        : '직접 연결하지 못했습니다. 다른 네트워크에서 다시 시도하거나 Cloudflare 중계를 설정하세요.',
    );

  const run = async () => {
    const ice = await api<Ice>('GET', '/screens/ice');
    if (closed) return;
    relay = ice.relay;
    const peer = new RTCPeerConnection({ iceServers: ice.ice_servers });
    pc = peer;
    peer.addTransceiver('video', { direction: 'recvonly' });
    let stream: MediaStream | undefined;
    peer.addEventListener('track', (e) => {
      stream = e.streams[0] ?? new MediaStream([e.track]);
    });
    peer.addEventListener('connectionstatechange', () => {
      if (peer.connectionState === 'failed') noRoute();
      if (peer.connectionState !== 'connected' || !stream || closed) return;
      clearTimeout(timeout);
      playing = true;
      const shown = stream;
      report({ state: 'playing', stream: shown, route: '' });
      void routeOf(peer).then(
        (route) => !closed && report({ state: 'playing', stream: shown, route }),
      );
    });
    await peer.setLocalDescription();
    const sdp = await gathered(peer);
    if (closed) return;
    const { id } = await api<{ id: string }>('POST', `/screens/${shareId}/viewers`, { sdp });
    viewerId = id;
    if (closed) return close(); // 기다리는 사이에 화면을 떠났다
    timeout = window.setTimeout(noRoute, CONNECT_TIMEOUT);

    const check = async () => {
      try {
        const { answer: got } = await api<{ answer: string | null }>(
          'GET',
          `/screens/${shareId}/viewers/${id}`,
        );
        if (closed) return;
        if (got && !peer.remoteDescription)
          await peer.setRemoteDescription({ type: 'answer', sdp: got });
      } catch (e) {
        // 서버와 잠깐 끊긴 것은 영상과 상관없으므로 계속 본다.
        if (!(e instanceof ApiError) || (e.status >= 400 && e.status < 500))
          return fail((e as Error).message);
      }
      if (!closed) poll = window.setTimeout(check, peer.remoteDescription ? 5000 : 1000);
    };
    await check();
  };
  run().catch((e: unknown) => fail(e instanceof Error ? e.message : '연결하지 못했습니다.'));
  return close;
}
