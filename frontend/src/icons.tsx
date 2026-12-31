const PATHS = {
  board: 'M9 4h6v3H9zM9 5H6v15h12V5h-3M9 13l2 2 4-4',
  report: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6',
  layers: 'M12 3l9 5-9 5-9-5zM3 12.5l9 5 9-5',
  sliders: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  logout: 'M10 4H5v16h5M15 8l4 4-4 4M19 12H9',
  user: 'M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c0-4 3.5-6 8-6s8 2 8 6',
  users:
    'M9 12a4 4 0 100-8 4 4 0 000 8zM2 20c0-3.5 3-5 7-5s7 1.5 7 5M16 4.5a4 4 0 010 7M18 15.5c2.5.6 4 2 4 4.5',
  lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 017 0v3',
  upload: 'M12 16V4M7 9l5-5 5 5M4 16v4h16v-4',
  clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2',
  tool: 'M4 8h16v11H4zM9 8V5h6v3M4 13h16',
  alert: 'M12 4l9 16H3zM12 10v4M12 17v.5',
  grip: 'M9 6v.01M15 6v.01M9 12v.01M15 12v.01M9 18v.01M15 18v.01',
  bell: 'M6 16v-5a6 6 0 0112 0v5l1.5 2h-15zM10 21h4',
  screen: 'M3 5h18v12H3zM9 21h6M12 17v4',
  check: 'M5 12.5l4.5 4.5L19 7.5',
} as const;

export type IconName = keyof typeof PATHS;

export const Icon = ({ name }: { name: IconName }) => (
  <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
    <path d={PATHS[name]} />
  </svg>
);
