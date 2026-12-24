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
  failHintPrefix: string;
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

export type Platform = 'fanqie' | 'qidian';

export type QidianMode = 'draft' | 'publish' | 'schedule';

export interface QidianConfig {
  driver: 'auto' | 'electron' | 'web';
  app_path: string;
  cdp_port: number;
  wpm_min: number;
  wpm_max: number;
  typo_rate: number;
  ime_mode: 'char' | 'word_mix';
  prevent_sleep: boolean;
  headless: boolean;
}

export interface QidianVocab {
  platformFanqie: string;
  platformQidian: string;
  driverElectron: string;
  driverWeb: string;
  driverUnknown: string;
  btnProbe: string;
  btnPause: string;
  btnResume: string;
  btnStopSave: string;
  btnResumeCheckpoint: string;
  btnDiscardCheckpoint: string;
  tipHumanTyping: string;
  tipTypoRate: string;
  tipPreventSleep: string;
  sectionHelp: Record<string, string>;
}

export interface QidianCheckpointInfo {
  book_id: string;
  volume: string;
  file: string;
  chapter_num: string | null;
  title: string;
  draft_id: string;
  typed_chars: number;
  text_sha256: string;
  driver_mode: string;
  updated_at: string;
}

export interface QidianProbeReport {
  platform: string;
  port: number;
  candidates: string[];
  launched_app: string;
  already_listening: boolean;
  cdp_ok: boolean;
  recommended_driver: 'electron' | 'web';
  reason: string;
}

export interface QidianState {
  config: QidianConfig;
  accounts: string[];
  currentAccount: string;
  loggedIn: boolean;
  modeSpec: [QidianMode, [string, string]][];
  vocab: QidianVocab;
  checkpoint: QidianCheckpointInfo | null;
}

export interface TypingStatus {
  done: number;
  total: number;
  liveWpm: number;
  etaSeconds: number;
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
  qidian: QidianState;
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
  /** 卷模式：每卷的名称/章数/章号范围 */
  volumes?: VolumeInfo[];
  /** 卷模式的解析告警（卷首语并入、重复章号、无 `# 第N章` 行…） */
  problems?: string[];
}

export interface VolumeInfo {
  name: string;
  file: string;
  count: number;
  range: [number, number] | null;
}

/** 卷同步预览：每类都只带章号与标题，不带正文（体积大且没意义） */
export interface SyncChapter {
  num: number;
  title: string;
}

export interface SyncVolume {
  name: string;
  file: string;
  skipped: boolean;
  /** 平台上是否有同名卷。null = 没拿到卷列表，无从判断 */
  existsInPlatform: boolean | null;
  range: [number, number] | null;
  new: SyncChapter[];
  changed: SyncChapter[];
  unknown: SyncChapter[];
  sameCount: number;
}

export interface VolumeSyncPlan {
  volumes: SyncVolume[];
  online_only: SyncChapter[];
  /** 平台现有的卷名，用来告诉用户「现在有哪几卷」 */
  platformVolumes: string[];
  totals: {
    new: number;
    changed: number;
    same: number;
    unknown: number;
    online_only: number;
    /** 本地有、平台没有同名卷的卷数（工具不能建卷） */
    missing_volume: number;
  };
}

export interface VolumeSyncResult {
  ok: boolean;
  error?: string;
  sessionExpired?: boolean;
  plan?: VolumeSyncPlan;
  problems?: string[];
}

/** 按卷更新：预览与执行共用同一份返回，dryRun 区分 */
export interface VolumeUpdateResult {
  ok: boolean;
  error?: string;
  sessionExpired?: boolean;
  volume?: string;
  dryRun?: boolean;
  plan?: VolumeSyncPlan;
  problems?: string[];
  changedCount?: number;
  newCount?: number;
  sameCount?: number;
  unknownCount?: number;
  success?: number;
  failed?: number;
  skipped?: number;
  summary?: string;
  failList?: [string, string][];
  failHint?: string;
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
  liveWpm?: number;
  etaSeconds?: number;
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
  /** 平台/草稿箱里已有、上传前被跳过的章数。 */
  skippedExisting?: number;
  /** 「跳过 N 章」那句话（核心 skipped_existing_message）。没跳过时为空串。 */
  skipLine?: string;
}

export type Mode = 'schedule' | 'publish' | 'draft' | 'volume' | 'edit' | 'reschedule';
