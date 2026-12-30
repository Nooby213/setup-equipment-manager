import type { PointerEvent } from 'react';

const EDGE = 90;

/**
 * 손잡이를 끌어 같은 목록(ul) 안에서 li의 순서를 바꾼다. 마우스와 터치에서 똑같이 동작한다.
 * 놓은 자리가 바뀌었으면 onDrop에 새 순서(0부터)를 알려 준다.
 */
export function startDrag(e: PointerEvent<HTMLElement>, onDrop: (index: number) => void) {
  const li = e.currentTarget.closest('li');
  if (!li?.parentElement || e.button !== 0 || !e.isPrimary) return;
  e.preventDefault();
  const handle = e.currentTarget;
  handle.setPointerCapture(e.pointerId);

  // PC는 main이, 폰은 문서 전체가 스크롤된다.
  const main = li.closest('main');
  const scroller =
    main && getComputedStyle(main).overflowY === 'auto' ? main : document.scrollingElement!;
  const startScroll = scroller.scrollTop;
  const startY = e.clientY;
  let y = startY;
  let frame = 0;

  const list = [...li.parentElement.children] as HTMLElement[];
  const rects = list.map((x) => x.getBoundingClientRect());
  const from = list.indexOf(li);
  const own = rects[from]!;
  let to = from;
  li.classList.add('dragging');

  const step = () => {
    if (!li.isConnected) return end(false);
    const over = y < EDGE ? y - EDGE : y > innerHeight - EDGE ? y - innerHeight + EDGE : 0;
    // 누르기만 했을 때 화면이 움직이지 않도록, 끌기 시작한 뒤에만 스크롤한다.
    if (over && Math.abs(y - startY) > 8) scroller.scrollTop += over / 6;
    const wanted = y - startY + scroller.scrollTop - startScroll;
    const dy = Math.max(
      rects[0]!.top - own.top,
      Math.min(wanted, rects.at(-1)!.bottom - own.bottom),
    );
    to = from;
    rects.forEach((r, i) => {
      const middle = r.top + r.height / 2;
      const up = i < from && own.top + dy < middle;
      const down = i > from && own.bottom + dy > middle;
      if (up) to = Math.min(to, i);
      if (down) to = Math.max(to, i);
      if (i !== from)
        list[i]!.style.transform =
          up || down ? `translateY(${up ? own.height : -own.height}px)` : '';
    });
    li.style.transform = `translateY(${dy}px)`;
    frame = requestAnimationFrame(step);
  };
  const end = (drop: boolean) => {
    cancelAnimationFrame(frame);
    events.abort();
    if (drop && to !== from) onDrop(to);
    li.classList.remove('dragging');
    for (const x of list) x.style.transform = '';
  };
  const events = new AbortController();
  const { signal } = events;
  const mine = (run: (p: globalThis.PointerEvent) => void) => (p: globalThis.PointerEvent) => {
    if (p.pointerId === e.pointerId) run(p);
  };
  addEventListener(
    'pointermove',
    mine((p) => (y = p.clientY)),
    { signal },
  );
  addEventListener(
    'pointerup',
    mine(() => end(true)),
    { signal },
  );
  addEventListener(
    'pointercancel',
    mine(() => end(false)),
    { signal },
  );
  addEventListener('keydown', (k) => k.key === 'Escape' && end(false), { signal });
  frame = requestAnimationFrame(step);
}
