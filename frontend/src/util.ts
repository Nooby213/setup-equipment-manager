import { useSyncExternalStore } from 'react';
import type { ItemNode, Status } from './api';

export const STATUS_TEXT: Record<Status, string> = {
  None: '미진행',
  Doing: '진행 중',
  Done: '완료',
  Issue: '문제 발생',
};

export const percent = (x: { done: number; total: number }) =>
  x.total ? Math.floor((x.done * 100) / x.total) : 0;

export function toDateText(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
export const today = () => toDateText(new Date());
export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00`);
  d.setDate(d.getDate() + days);
  return toDateText(d);
}

/** 마감일까지 남은 날. 지났으면 음수 */
export const daysLeft = (date: string) =>
  Math.round((Date.parse(date) - Date.parse(today())) / 86_400_000);

/** "프린터 > 얼라인"처럼 상위 항목을 포함한 이름 목록 */
export function flatten(nodes: ItemNode[], prefix = ''): { id: string; path: string }[] {
  return nodes.flatMap((n) => [
    { id: n.id, path: prefix + n.name },
    ...flatten(n.children, `${prefix}${n.name} > `),
  ]);
}

/** crypto.randomUUID는 https에서만 되므로 http 개발 환경에서도 되는 방식으로 만든다. */
export function newId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6]! & 0x0f) | 0x40;
  b[8] = (b[8]! & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5');
}

/** 사진을 긴 변 2000px JPG로 줄인다 (아이폰 HEIC 변환, 업로드 시간 단축) */
export async function shrinkPhoto(file: Blob): Promise<Blob> {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const scale = Math.min(1, 2000 / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(img.naturalWidth * scale);
    canvas.height = Math.round(img.naturalHeight * scale);
    canvas.getContext('2d')!.drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise((ok, fail) =>
      canvas.toBlob((b) => (b ? ok(b) : fail(new Error('toBlob'))), 'image/jpeg', 0.85),
    );
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement('textarea');
    area.value = text;
    area.style.cssText = 'position:fixed;top:0;opacity:0';
    document.body.append(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  }
}

const wide = window.matchMedia('(min-width: 1000px)');
const subscribe = (cb: () => void) => {
  wide.addEventListener('change', cb);
  return () => wide.removeEventListener('change', cb);
};
/** PC 3단 화면인지. styles.css의 1000px 기준과 같아야 한다. */
export const useWide = () => useSyncExternalStore(subscribe, () => wide.matches);

const EQUIPMENT_KEY = 'checkboard.equipment';
export const lastEquipment = {
  get: () => localStorage.getItem(EQUIPMENT_KEY),
  set: (id: string) => localStorage.setItem(EQUIPMENT_KEY, id),
};
