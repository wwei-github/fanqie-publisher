// pywebview 的 JS 桥封装。
//
// pywebview 把 Python 的 Api 对象挂到 window.pywebview.api 上，方法返回
// Promise。它有一个必须先处理的事实：**window.pywebview.api 在
// window.onload 时不一定就绪**，官方要求监听 window.pywebviewready。
// 所以这里统一等一个 ready Promise，调用方不用各自处理时序。

import type { PollResult } from './types';

type PywebviewApi = Record<string, (...args: unknown[]) => Promise<unknown>>;

declare global {
  interface Window {
    pywebview?: { api: PywebviewApi };
  }
}

let readyPromise: Promise<PywebviewApi> | null = null;

export function whenReady(): Promise<PywebviewApi> {
  if (readyPromise) return readyPromise;
  readyPromise = new Promise((resolve) => {
    const pick = () => {
      if (window.pywebview?.api) return resolve(window.pywebview.api);
      return null;
    };
    if (pick()) return;
    window.addEventListener('pywebviewready', () => {
      pick();
    }, { once: true });
  });
  return readyPromise;
}

async function call<T>(name: string, ...args: unknown[]): Promise<T> {
  const api = await whenReady();
  const fn = api[name];
  if (!fn) throw new Error(`后端没有提供 ${name} 方法`);
  return (await fn(...args)) as T;
}

export const bridge = {
  getState: () => call<import('./types').AppState>('get_state'),
  pollEvents: (cursor: number) => call<PollResult>('poll_events', cursor),

  switchAccount: (name: string) =>
    call<{ ok: boolean; error?: string }>('switch_account', name),
  saveUiState: (patch: Record<string, unknown>) =>
    call<{ ok: boolean }>('save_ui_state', patch),
  saveConfig: (patch: Record<string, unknown>) =>
    call<{ ok: boolean }>('save_config', patch),

  pickDirectory: (initial = '') =>
    call<{ ok: boolean; path: string; error?: string }>('pick_directory', initial),
  exportLog: () =>
    call<{ ok: boolean; path?: string; error?: string }>('export_log'),

  refreshBooks: () =>
    call<{
      ok: boolean;
      error?: string;
      sessionExpired?: boolean;
      diagnostic?: string;
      books?: import('./types').Book[];
    }>('refresh_books'),

  scanChapters: (directory: string, opts: Record<string, unknown>) =>
    call<import('./types').ScanResult>('scan_chapters', directory, opts),

  /** 卷同步预览（只读）：新增 / 待改写 / 未变 / 未比对 / 线上多余 */
  volumeSync: (directory: string, bookId: string, verifyContent = false) =>
    call<import('./types').VolumeSyncResult>(
      'volume_sync', directory, bookId, verifyContent),

  /** 按卷更新：run=false 只预览，run=true 才真的改写（会重新过审） */
  volumeUpdate: (
    directory: string, bookId: string, volume: string,
    run = false, verifyContent = false) =>
    call<import('./types').VolumeUpdateResult>(
      'volume_update', directory, bookId, volume, run, verifyContent),

  previewSchedule: (count: number, start: string, time: string, perDay: number) =>
    call<import('./types').SchedulePreview>(
      'preview_schedule', count, start, time, perDay),

  fetchPlatformChapters: (
    bookId: string, volume: string | null, allVolumes: boolean) =>
    call<{
      ok: boolean; error?: string; sessionExpired?: boolean;
      chapters?: import('./types').PlatformChapter[];
      volumes?: Array<{ text?: string } | string>;
      hasVolumes?: boolean;
    }>('fetch_platform_chapters', bookId, volume, allVolumes),

  runAudit: (
    bookId: string, volume: string | null, allVolumes: boolean,
    schedulePubTime: string, schedulePerDay: number) =>
    call<import('./types').AuditResult>(
      'run_audit', bookId, volume, allVolumes, schedulePubTime, schedulePerDay),

  startRun: (params: Record<string, unknown>) =>
    call<{ ok: boolean; error?: string; jobId?: number }>('start_run', params),
  cancelRun: () => call<{ ok: boolean; error?: string }>('cancel_run'),
  jobStatus: () => call<{ running?: boolean; mode?: string }>('job_status'),

  startLogin: (name: string) =>
    call<{ ok: boolean; error?: string }>('start_login', name),
  finishLogin: () => call<{ ok: boolean; error?: string }>('finish_login'),
  cancelLogin: () => call<{ ok: boolean }>('cancel_login'),

  planFixSchedule: (bookId: string, pubTime: string, perDay: number) =>
    call<{ ok: boolean; error?: string; plan?: unknown }>(
      'plan_fix_schedule', bookId, pubTime, perDay),
  applyFixSchedule: (bookId: string, plan: unknown, volume?: string) =>
    call<{ ok: boolean; error?: string; jobId?: number }>(
      'apply_fix_schedule', bookId, plan, volume ?? ''),

  runRemap: (params: Record<string, unknown>) =>
    call<{ ok: boolean; error?: string; jobId?: number }>('run_remap', params),

  surveyDrafts: (bookId: string) =>
    call<{ ok: boolean; error?: string; drafts?: unknown[]; count?: number }>(
      'survey_drafts', bookId),
  runCleanDrafts: (params: Record<string, unknown>) =>
    call<{ ok: boolean; error?: string; jobId?: number }>(
      'run_clean_drafts', params),

  qidianSaveConfig: (patch: Record<string, unknown>) =>
    call<{ ok: boolean; config?: import('./types').QidianConfig }>(
      'qidian_save_config', patch),
  qidianProbe: (appPath = '', port = 9223) =>
    call<import('./types').QidianProbeReport>('qidian_probe', appPath, port),
  qidianStartLogin: (account = '', driver = 'auto') =>
    call<{ ok: boolean; error?: string }>('qidian_start_login', account, driver),
  qidianFinishLogin: () =>
    call<{ ok: boolean; error?: string }>('qidian_finish_login'),
  qidianCancelLogin: () =>
    call<{ ok: boolean }>('qidian_cancel_login'),
  qidianRefreshBooks: (account = '', driver = 'auto') =>
    call<{
      ok: boolean;
      error?: string;
      sessionExpired?: boolean;
      books?: import('./types').Book[];
    }>('qidian_refresh_books', account, driver),
  qidianClearCheckpoint: () =>
    call<{ ok: boolean }>('qidian_clear_checkpoint'),
  qidianStartRun: (params: Record<string, unknown>) =>
    call<{ ok: boolean; error?: string; jobId?: number }>('qidian_start_run', params),
  qidianPauseRun: () =>
    call<{ ok: boolean; error?: string }>('qidian_pause_run'),
  qidianResumeRun: () =>
    call<{ ok: boolean; error?: string }>('qidian_resume_run'),
  qidianStopRun: () =>
    call<{ ok: boolean; error?: string }>('qidian_stop_run'),
};
