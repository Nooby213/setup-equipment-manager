import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

export type State = 'None' | 'Doing' | 'Done';
export type Status = State | 'Issue';

export interface ItemNode {
  id: string;
  name: string;
  /** 하위 항목에서 계산한 작업 상태 */
  state: State;
  /** 미해결 문제까지 반영한 표시 상태 */
  status: Status;
  done: number;
  total: number;
  children: ItemNode[];
}

export interface UnitSummary {
  id: string;
  number: number;
  /** 마감일. 정하지 않았으면 null */
  due_on: string | null;
  status: Status;
  done: number;
  total: number;
  open_issues: number;
  updated_at: string;
}

export interface Equipment {
  id: string;
  name: string;
  /** 이 설비에서 내 권한 */
  role: Role;
  /** 설비를 만든 사람의 이름 */
  owner: string;
  has_template: boolean;
  units: UnitSummary[];
}

export interface Issue {
  id: string;
  version: number;
  item_id: string | null;
  item_name: string;
  occurred_on: string;
  symptom: string;
  cause: string;
  action: string;
  resolved: boolean;
  resolved_on: string | null;
  photos: { id: string; stored: boolean }[];
}

export interface Unit extends UnitSummary {
  equipment_id: string;
  equipment_name: string;
  items: ItemNode[];
  issues: Issue[];
}

export interface Template {
  id: string;
  name: string;
  items: ItemNode[];
  /** 템플릿과 달라서 반영하면 바뀌는 호기 수 */
  outdated: number;
  unit_count: number;
}

/** 템플릿을 반영하면 호기에서 바뀌는 항목 */
export interface UnitChanges {
  id: string;
  number: number;
  added: string[];
  removed: string[];
  /** 템플릿에는 없지만 체크나 문제 기록이 있어 남기는 항목 */
  kept: string[];
  /** 새 하위 항목이 생겨 체크가 풀리는 항목 */
  reset: string[];
}

export interface WorkLog {
  id: string;
  version: number;
  equipment_id: string;
  category: string;
  units: string;
  text: string;
}

export interface Report {
  date: string;
  start: string;
  end: string;
  edited: boolean;
  text: string;
  logs: WorkLog[];
}

export type Role = 'owner' | 'editor' | 'viewer';

export interface User {
  id: string;
  username: string;
  nickname: string;
  /** 관리자는 계정을 관리한다. 설비 권한과는 상관없다. */
  role: 'admin' | null;
}

export interface Member extends Omit<User, 'role'> {
  role: Role;
  /** 지금 이 설비 화면을 보고 있는지 */
  online: boolean;
  /** 보고 있는 호기 */
  unit_ids: string[];
}

/** 관리자가 보는 계정 */
export interface Account extends User {
  /** 만든 설비 수 */
  equipments: number;
}

/** 설비에 초대받았다는 알림 */
export interface Notice {
  equipment_id: string;
  equipment_name: string;
  invited_by: string | null;
  role: Role;
  created_at: string;
  seen: boolean;
}

/** 지금 공유 중인 PC 화면 */
export interface Screen {
  id: string;
  equipment_id: string;
  nickname: string;
  started_at: string;
  /** 이 기기에서 공유하는 화면 */
  mine: boolean;
}

export interface Owner {
  type: 'unit' | 'template';
  id: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

// 화면 밖(fetch)에서 바뀌는 연결/로그인 상태를 App에 알린다.
export const connection = new EventTarget();
const notify = (name: 'online' | 'offline' | 'unauthorized') =>
  connection.dispatchEvent(new Event(name));

function message(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail;
  if (status === 422) return '입력한 내용을 확인하세요.';
  return `처리하지 못했습니다. (${status})`;
}

export async function api<T = void>(method: string, path: string, body?: unknown): Promise<T> {
  const isForm = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
      body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    notify('offline');
    throw new ApiError('서버에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.', 0);
  }
  notify('online');
  if (response.status === 401) notify('unauthorized');
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(message(data?.detail, response.status), response.status);
  return data as T;
}

export function fileForm(file: Blob, name: string): FormData {
  const form = new FormData();
  form.append('file', file, name);
  return form;
}

// PC와 폰에서 같이 열어 두어도 맞춰지도록 주기적으로, 그리고 화면으로 돌아올 때 다시 읽는다.
// 더 자주 읽으면 Neon 무료 사용량(전송량)을 빨리 쓴다.
const LIVE = { refetchInterval: 30_000 };
/** 같이 보고 있는 호기 화면은 내용이 작아 더 자주 읽는다. */
const LIVE_UNIT = { refetchInterval: 10_000 };

export const meQuery = queryOptions({
  queryKey: ['me'],
  queryFn: () => api<User>('GET', '/me'),
  ...LIVE,
});
export const accountsQuery = queryOptions({
  queryKey: ['accounts'],
  queryFn: () => api<Account[]>('GET', '/users'),
});
export const noticesQuery = queryOptions({
  queryKey: ['notices'],
  queryFn: () => api<Notice[]>('GET', '/notifications'),
  refetchInterval: 15_000,
});
/** 이 설비를 보고 있다고 서버에 알리면서 함께 보는 사람을 받는다. 화면을 닫으면 15초 안에 빠진다. */
export const presenceQuery = (equipmentId: string, unitId: string) =>
  queryOptions({
    queryKey: ['presence', equipmentId, unitId],
    queryFn: () =>
      api<Member[]>('POST', `/equipments/${equipmentId}/presence`, { unit_id: unitId }),
    refetchInterval: 5_000,
    staleTime: 0,
  });

export const screensQuery = queryOptions({
  queryKey: ['screens'],
  queryFn: () => api<Screen[]>('GET', '/screens'),
  refetchInterval: 5_000,
});
export const equipmentsQuery = queryOptions({
  queryKey: ['equipments'],
  queryFn: () => api<Equipment[]>('GET', '/equipments'),
  ...LIVE,
});
/** 목록에 보이는 설비 이름. 초대받은 설비는 이름이 겹칠 수 있어 만든 사람을 같이 적는다. */
export const equipmentLabel = (e: Equipment) =>
  e.role === 'owner' ? e.name : `${e.name} (${e.owner}님)`;
/** 이 설비를 바꿀 수 있는지. 서버도 같은 기준으로 막는다. */
export function useCanEdit(equipmentId: string | undefined): boolean {
  const role = useQuery(equipmentsQuery).data?.find((e) => e.id === equipmentId)?.role;
  return role === 'owner' || role === 'editor';
}
export const unitQuery = (id: string) =>
  queryOptions({
    queryKey: ['unit', id],
    queryFn: () => api<Unit>('GET', `/units/${id}`),
    ...LIVE_UNIT,
  });
export const templateQuery = (id: string) =>
  queryOptions({
    queryKey: ['template', id],
    queryFn: () => api<Template>('GET', `/equipments/${id}/template`),
  });
export const reportQuery = (date: string) =>
  queryOptions({
    queryKey: ['report', date],
    queryFn: () => api<Report>('GET', `/reports/${date}`),
  });

/** 저장한 뒤 모든 화면 데이터를 다시 읽는 일반 변경 */
export function useAction<V, R = unknown>(run: (v: V) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: run, onSettled: () => client.invalidateQueries() });
}

/** 항목 변경. 응답으로 온 전체 내용을 바로 반영하고, 순서가 뒤바뀌지 않게 하나씩 보낸다. */
export function useOwnerAction(owner: Owner) {
  const client = useQueryClient();
  const key = [owner.type, owner.id];
  return useMutation({
    scope: { id: key.join('-') },
    mutationFn: async (v: { method: string; path: string; body?: unknown }) => {
      await client.cancelQueries({ queryKey: key });
      return api<Unit | Template>(v.method, v.path, v.body);
    },
    onSuccess: (data) => client.setQueryData(key, data),
    onError: () => client.invalidateQueries({ queryKey: key }),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ['equipments'] });
      void client.invalidateQueries({ queryKey: ['report'] });
    },
  });
}
