// 与 bridge/api.py 的返回值一一对应的类型。
// 注意：界面上的**所有中文**都从 backend 的 vocab 里取，不在这里硬编码——
// 那是「同一句话只写一份」在 Web 端的落点。

export interface Vocab {
  ghUrl: string;
  stepNames: string[];
  stepHints: Record<string, string>;
  btnAudit: string;
  btnFixSched: string;
  btnRemap: string;
  btnClean: string;
  tipAudit: string;
  tipFixSched: string;
  tipRemap: string;
  tipClean: string;
  bookPlaceholder: string;
  loginFirstMsg: string;
  pickBookMsg: string;
  pickDirMsg: string;
  bookEmptyHint: string;
  sectionHelp: Record<string, string>;
  auditCleanLine: string;
}

export interface AppConfig {
  delay_between_chapters: number;
  headless: boolean;
  max_retries: number;
  default_mode: string;
  default_per_day: number;
  default_time: string;
  browser_timeout: number;
  auto_unique: boolean;
  use_ai: boolean;
  resched_filter_on: boolean;
  resched_filter_op: string;
  resched_filter_num: string;
  chapters_dir?: string;
  auto_continue?: boolean;
  days_ahead?: number | null;
  timer_time?: string;
}

export interface GuiState {
  current_account?: string;
  last_book_id?: string;
  onboarded?: boolean;
  guidance_collapsed?: boolean;
  [key: string]: unknown;
}

export interface AppState {
  config: AppConfig;
  guiState: GuiState;
  accounts: string[];
  currentAccount: string;
  loggedIn: boolean;
  scriptDir: string;
  vocab: Vocab;
  modeSpec: [string, [string, string]][];
  modeLabels: Record<string, string>;
  perDayMin: number;
  perDayMax: number;
}

export interface Book {
  bookId: string;
  name: string;
  chapters?: string | number;
  words?: string | number;
  status?: string;
}

export interface ChapterRow {
  index: number;
  chapterNum: number | string | null;
  title: string;
  words: number;
  file: string;
}

export interface ScanResult {
  ok: boolean;
  error?: string;
  files: number;
  total: number;
  words: number;
  rows: ChapterRow[];
  duplicateTitles: string[];
}

export interface SchedulePreview {
  ok: boolean;
  error?: string;
  start: string;
  end: string;
  slots: [string, string][];
  inPast: boolean;
}

export interface AuditResult {
  ok: boolean;
  error?: string;
  sessionExpired?: boolean;
  counts: Record<string, number>;
  cleanLine: string;
  lines: string[];
  reviewBlock: {
    headline: string;
    where: string;
    neverPasses: string;
  } | null;
  scheduleLines: string[];
  chapters: PlatformChapter[];
}

export interface PlatformChapter {
  pos?: number;
  chapterNum?: number | string | null;
  title?: string;
  status?: string;
  [key: string]: unknown;
}

export type LogLevel = 'info' | 'warning' | 'error' | 'debug';

export interface BusEvent {
  seq: number;
  kind: 'log' | 'progress' | 'result' | 'error' | 'alert' | 'state';
  level?: LogLevel;
  message?: string;
  time?: string;
  scope?: string;
  done?: number;
  total?: number;
  count?: number;
  title?: string;
  [key: string]: unknown;
}

export interface PollResult {
  cursor: number;
  latest: number;
  dropped: number;
  events: BusEvent[];
}

export interface RunResult {
  ok: boolean;
  error?: string;
  success?: number;
  failed?: number;
  skipped?: number;
  total?: number;
  summary?: string;
  failList?: [string, string][];
  failHint?: string;
}

export type Mode = 'schedule' | 'publish' | 'draft' | 'edit' | 'reschedule';
