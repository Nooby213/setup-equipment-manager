import {
  createContext,
  type ReactNode,
  use,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { Status } from './api';
import { Icon, type IconName } from './icons';
import { percent, STATUS_TEXT } from './util';

export const Badge = ({ status }: { status: Status }) => (
  <span className={`badge s-${status}`}>{STATUS_TEXT[status]}</span>
);

export const Bar = ({ x }: { x: { done: number; total: number; status: Status } }) => (
  <div className={`bar s-${x.status}`}>
    <i style={{ width: `${percent(x)}%` }} />
  </div>
);

/** 아이콘과 제목이 있는 카드 */
export const Panel = (props: {
  icon: IconName;
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) => (
  <section className="card panel">
    <header className="panel-head">
      <span className="tile">
        <Icon name={props.icon} />
      </span>
      <h2 className="grow">{props.title}</h2>
      {props.action}
    </header>
    {props.children}
  </section>
);

export const PageHead = (props: { title: string; sub: string; children?: ReactNode }) => (
  <header className="page-head">
    <div className="grow">
      <h1>{props.title}</h1>
      <p className="muted">{props.sub}</p>
    </div>
    {props.children}
  </header>
);

export function Modal(props: {
  children: ReactNode;
  onClose: () => void;
  className?: string;
  anchor?: DOMRect;
  label?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const { anchor } = props;
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    if (anchor) {
      // PC에서는 누른 버튼 옆에 띄운다. 폰에서는 CSS가 화면 아래쪽에 고정한다.
      const { offsetWidth: w, offsetHeight: h } = dialog;
      const x = Math.max(8, Math.min(anchor.right - w, innerWidth - w - 8));
      const y = Math.max(8, Math.min(anchor.bottom + 4, innerHeight - h - 8));
      dialog.style.setProperty('--x', `${x}px`);
      dialog.style.setProperty('--y', `${y}px`);
    }
    return () => dialog.close();
  }, [anchor]);
  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- Esc는 dialog가 처리한다
    <dialog
      ref={ref}
      className={props.className}
      aria-label={props.label}
      onCancel={(e) => {
        e.preventDefault();
        props.onClose();
      }}
      onClick={(e) => e.target === ref.current && props.onClose()}
    >
      <div className="dialog-body">{props.children}</div>
    </dialog>
  );
}

export interface MenuItem {
  text: string;
  run: () => void;
  danger?: boolean;
}

interface Ask {
  title: string;
  message?: string;
  ok?: string;
  cancel?: string;
  danger?: boolean;
  /** 있으면 글자를 입력받는 창이 된다 */
  input?: { value: string; hint?: string; label?: string };
}

interface Ui {
  toast: (text: string) => void;
  /** 실패를 알림으로 보여 준다 */
  fail: (e: unknown) => void;
  confirm: (ask: Ask) => Promise<boolean>;
  prompt: (ask: Ask) => Promise<string | null>;
  menu: (title: string, items: MenuItem[], anchor: DOMRect) => void;
}

const UiContext = createContext<Ui | null>(null);
export const useUi = () => use(UiContext)!;

type Open =
  | { kind: 'ask'; ask: Ask; done: (value: string | null) => void }
  | { kind: 'menu'; title: string; items: MenuItem[]; anchor: DOMRect };

export function UiProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<Open | null>(null);
  const [toastText, setToast] = useState('');
  const timer = useRef(0);

  const toast = useCallback((text: string) => {
    setToast(text);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(''), 3000);
  }, []);

  const ui = useMemo<Ui>(() => {
    const ask = (a: Ask) =>
      new Promise<string | null>((done) => setOpen({ kind: 'ask', ask: a, done }));
    return {
      toast,
      fail: (e) => toast(e instanceof Error ? e.message : '처리하지 못했습니다.'),
      confirm: async (a) => (await ask(a)) !== null,
      prompt: ask,
      menu: (title, items, anchor) => setOpen({ kind: 'menu', title, items, anchor }),
    };
  }, [toast]);

  const answer = (value: string | null) => {
    if (open?.kind === 'ask') open.done(value);
    setOpen(null);
  };

  return (
    <UiContext value={ui}>
      {children}
      {open?.kind === 'ask' && (
        <Modal onClose={() => answer(null)} label={open.ask.title}>
          <AskForm ask={open.ask} answer={answer} />
        </Modal>
      )}
      {open?.kind === 'menu' && (
        <Modal
          className="menu"
          anchor={open.anchor}
          onClose={() => setOpen(null)}
          label={open.title}
        >
          <b>{open.title}</b>
          {open.items.map((item) => (
            <button
              key={item.text}
              type="button"
              className={item.danger ? 'danger-text' : ''}
              onClick={() => {
                setOpen(null);
                item.run();
              }}
            >
              {item.text}
            </button>
          ))}
        </Modal>
      )}
      <div className="toast" role="status" hidden={!toastText}>
        {toastText}
      </div>
    </UiContext>
  );
}

function AskForm({ ask, answer }: { ask: Ask; answer: (v: string | null) => void }) {
  const [value, setValue] = useState(ask.input?.value ?? '');
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        answer(value.trim());
      }}
    >
      <h2>{ask.title}</h2>
      {ask.message && <p className="pre-line">{ask.message}</p>}
      {ask.input && (
        <>
          <input
            // oxlint-disable-next-line jsx-a11y/no-autofocus -- 방금 연 입력 창
            autoFocus
            aria-label={ask.input.label ?? ask.title}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onFocus={(e) => e.target.select()}
          />
          {ask.input.hint && <p className="muted">{ask.input.hint}</p>}
        </>
      )}
      <div className="actions">
        <button type="button" className="btn" onClick={() => answer(null)}>
          {ask.cancel ?? '취소'}
        </button>
        <button
          className={`btn ${ask.danger ? 'danger' : 'primary'}`}
          disabled={!!ask.input && !value.trim()}
        >
          {ask.ok ?? '확인'}
        </button>
      </div>
    </form>
  );
}
