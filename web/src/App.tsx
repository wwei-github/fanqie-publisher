import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button, Progress, Radio, Tabs, Tooltip, Message, Modal, Alert, Select,
} from '@arco-design/web-react';
import { bridge } from './api';
import { AccountBar } from './components/AccountBar';
import { GuideBar } from './components/GuideBar';
import { LoginPrompt } from './components/LoginPrompt';
import { LogPanel } from './components/LogPanel';
import { ModePanel } from './components/ModePanel';
import { QidianPanel } from './components/QidianPanel';
import { WorkspacePanel } from './components/WorkspacePanel';
import type {
  AppState, AuditResult, Book, BusEvent, Mode, Platform, PlatformChapter,
  QidianCheckpointInfo, QidianConfig, QidianMode, QidianProbeReport,
  RunResult, ScanResult, SchedulePreview, TypingStatus, Vocab, VolumeSyncPlan,
} from './types';

const EMPTY_VOCAB: Vocab = {
  ghUrl: '', stepNames: [], stepHints: {}, btnAudit: '', btnFixSched: '',
  btnRemap: '', btnClean: '', tipAudit: '', tipFixSched: '', tipRemap: '',
  tipClean: '', bookPlaceholder: '', loginFirstMsg: '', pickBookMsg: '',
  pickDirMsg: '', bookEmptyHint: '', sectionHelp: {}, auditCleanLine: '',
  failHintPrefix: '',
};

function todayPlus(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

export function App() {
  // ---- 状态 ----
  const [state, setState] = useState<AppState | null>(null);
  const [vocab, setVocab] = useState<Vocab>(EMPTY_VOCAB);
  const [events, setEvents] = useState<BusEvent[]>([]);

  const [books, setBooks] = useState<Book[]>([]);
  const [bookId, setBookId] = useState('');
  const [booksLoading, setBooksLoading] = useState(false);

  const [dir, setDir] = useState('');
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [unique, setUnique] = useState(true);

  const [filterOn, setFilterOn] = useState(false);
  const [filterOp, setFilterOp] = useState<'早于' | '晚于'>('早于');
  const [filterDate, setFilterDate] = useState('');

  const [mode, setMode] = useState<Mode>('schedule');
  const [useAi, setUseAi] = useState(false);
  const [headless, setHeadless] = useState(false);
  const [autoContinue, setAutoContinue] = useState(false);
  const [daysAhead, setDaysAhead] = useState('');

  const [startDate, setStartDate] = useState(todayPlus(1));
  const [perDay, setPerDay] = useState(2);
  const [times, setTimes] = useState('08:00');
  const [schedulePreview, setSchedulePreview] = useState<SchedulePreview | null>(null);

  const [volumes, setVolumes] = useState<string[]>([]);
  const [allVolumes, setAllVolumes] = useState(false);
  const [volume, setVolume] = useState('');
  // 卷模式下「这一批发哪一卷」。与上面的 volume（修改类模式的平台卷筛选）
  // 分开：那个是从平台拉的卷名（带「第N卷：」前缀），这个来自本地卷文件
  // 解析出的规范卷名，两边语义不同，混用会又一次对不上名字。
  const [selectedVolume, setSelectedVolume] = useState('');

  const [reschedFilterOn, setReschedFilterOn] = useState(false);
  const [reschedFilterOp, setReschedFilterOp] = useState('≥');
  const [reschedFilterNum, setReschedFilterNum] = useState('1');

  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [audit, setAudit] = useState<AuditResult | null>(null);
  const [syncPlan, setSyncPlan] = useState<VolumeSyncPlan | null>(null);
  const [platformChapters, setPlatformChapters] = useState<PlatformChapter[]>([]);
  const [collapsed, setCollapsed] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [loginWaiting, setLoginWaiting] = useState(false);
  const [loginPlatform, setLoginPlatform] = useState<Platform>('fanqie');

  const [platform, setPlatform] = useState<Platform>('fanqie');
  const [qidianConfig, setQidianConfig] = useState<QidianConfig>({
    driver: 'auto', app_path: '', cdp_port: 9223, wpm_min: 60, wpm_max: 150,
    typo_rate: 0.01, ime_mode: 'char', prevent_sleep: true, headless: false,
  });
  const [qidianLoggedIn, setQidianLoggedIn] = useState(false);
  const [qidianBooks, setQidianBooks] = useState<Book[]>([]);
  const [qidianBookId, setQidianBookId] = useState('');
  const [qidianVolume, setQidianVolume] = useState('');
  const [qidianMode, setQidianMode] = useState<QidianMode>('draft');
  const [qidianBooksLoading, setQidianBooksLoading] = useState(false);
  const [qidianProbing, setQidianProbing] = useState(false);
  const [qidianProbeReport, setQidianProbeReport] = useState<QidianProbeReport | null>(null);
  const [qidianCheckpoint, setQidianCheckpoint] = useState<QidianCheckpointInfo | null>(null);
  const [qidianResumePolicy, setQidianResumePolicy] = useState<'ask' | 'discard' | 'skip'>('ask');
  const [qidianPaused, setQidianPaused] = useState(false);
  const [typingStatus, setTypingStatus] = useState<TypingStatus | null>(null);

  const cursorRef = useRef(0);
  // 已汇报过的事件序号。events 只追加不清空，靠这两个游标保证「一条 result
  // 只弹一次弹窗、一条 alert/error 只打扰一次」（见下面的去重 effect）。
  const lastResultSeqRef = useRef(0);
  const lastNoticeSeqRef = useRef(0);
  // 当前这批干的是什么活。结果弹窗的标题要用它——过去写死「未能开始上传」，
  // 于是「章节重排失败」也弹「未能开始上传」，用户以为点错了按钮。
  const jobLabelRef = useRef('上传');

  // ---- 初始化 ----
  useEffect(() => {
    void (async () => {
      try {
        const s = await bridge.getState();
        setState(s);
        setVocab({ ...EMPTY_VOCAB, ...s.vocab });
        setBookId(s.guiState.last_book_id ?? '');
        setDir(s.config.chapters_dir ?? '');
        setMode((s.config.default_mode as Mode) ?? 'schedule');
        setUseAi(Boolean(s.config.use_ai));
        setHeadless(Boolean(s.config.headless));
        setUnique(s.config.auto_unique !== false);
        setPerDay(s.config.default_per_day || 2);
        setTimes(s.config.default_time || '08:00');
        setAutoContinue(Boolean(s.config.auto_continue));
        setCollapsed(Boolean(s.guiState.guidance_collapsed));
        if (s.guiState.active_platform === 'qidian') setPlatform('qidian');
        if (s.qidian) {
          setQidianConfig(s.qidian.config);
          setQidianLoggedIn(Boolean(s.qidian.loggedIn));
          setQidianCheckpoint(s.qidian.checkpoint);
        }
        if (typeof s.guiState.last_qidian_book_id === 'string') {
          setQidianBookId(s.guiState.last_qidian_book_id);
        }
      } catch (e) {
        Message.error(`初始化失败：${String(e)}`);
      }
    })();
  }, []);

  // ---- 事件轮询 ----
  // pywebview 的 api 方法在独立线程执行，Python 侧不主动 push；前端定时拉。
  // 150ms 是「进度条看起来是连续的」与「不把桥打满」之间的折中。
  //
  // ⚠ 这个 effect 只负责「收事件」。**不要在这里直接弹窗**：事件是历史，
  // 一批跑完后后端还会继续推日志（保存登录态、重拉队尾……），而这里每拍
  // 都会重新执行。曾经把 result/alert/error 的弹窗写在这，结果是——第二个
  // 批次一开始，第一条日志就把第一个批次的「任务结束」框又弹一遍，54 章
  // 弹 55 次、每个各带一层遮罩，用户得一个个点掉。现在除了 progress（纯
  // 状态，重复设置无害），其余一律交给下面的去重 effect。
  useEffect(() => {
    const timer = window.setInterval(async () => {
      try {
        const r = await bridge.pollEvents(cursorRef.current);
        if (r.events.length) {
          cursorRef.current = r.cursor;
          setEvents((prev) => [...prev, ...r.events].slice(-3000));
          for (const e of r.events) {
            if (e.kind === 'progress' && e.scope === 'batch') {
              setProgress({ done: e.done ?? 0, total: e.total ?? 0 });
            } else if (e.kind === 'progress' && e.scope === 'typing') {
              setTypingStatus({
                done: e.done ?? 0,
                total: e.total ?? 0,
                liveWpm: Number(e.liveWpm ?? 0),
                etaSeconds: Number(e.etaSeconds ?? 0),
              });
            }
          }
        }
      } catch {
        // 轮询失败不该打断界面；下一拍会重试
      }
    }, 150);
    return () => window.clearInterval(timer);
  }, []);

  // ---- 派生：引导步骤 ----
  const step = useMemo(() => {
    if (!state?.loggedIn) return 1;
    if (!bookId) return 2;
    if (mode !== 'reschedule' && scan?.rows.length !== 1 && !dir) return 3;
    return 4;
  }, [state?.loggedIn, bookId, dir, mode, scan]);

  const cta = useMemo(() => {
    switch (step) {
      case 1: return { label: '登录 / 新建', disabled: false, act: 'login' as const };
      case 2: return { label: '刷新作品列表', disabled: booksLoading, act: 'books' as const };
      case 3: return { label: '选择文件夹', disabled: false, act: 'dir' as const };
      default: return {
        label: running ? '停止' : mode === 'edit' || mode === 'reschedule' ? '开始修改' : '开始上传',
        disabled: busy && !running,
        act: 'run' as const,
      };
    }
  }, [step, booksLoading, running, busy, mode]);

  const hint = useMemo(() => {
    if (running) return '进行中：随时可以点「停止」，会在当前这一章结束后停下。';
    return vocab.stepHints[String(step)] ?? '';
  }, [running, vocab, step]);

  // ---- 动作 ----
  const refreshBooks = useCallback(async () => {
    setBooksLoading(true);
    try {
      const r = await bridge.refreshBooks();
      if (!r.ok) {
        if (r.sessionExpired) Message.warning(r.error ?? '登录状态已失效');
        else Message.error(r.error ?? '读取作品失败');
        if (r.diagnostic) setEvents((p) => [...p, {
          seq: -Date.now(), kind: 'log', level: 'error',
          message: r.diagnostic, time: '',
        }]);
        return;
      }
      setBooks(r.books ?? []);
      Message.success(`找到 ${r.books?.length ?? 0} 部作品`);
    } finally {
      setBooksLoading(false);
    }
  }, []);

  const pickDir = useCallback(async () => {
    const r = await bridge.pickDirectory(dir);
    if (!r.ok || !r.path) return;
    setDir(r.path);
    await bridge.saveConfig({ chapters_dir: r.path });
    await scanDir(r.path);
  }, [unique]);

  const scanDir = useCallback(async (path?: string) => {
    const target = path ?? dir;
    if (!target) return;
    const r = await bridge.scanChapters(target, {
      unique_titles: unique,
      // 卷模式：每个文件是一整卷，文件内按 `# 第N章 标题` 拆章。
      // 由后端复用同一份 parse_volume_files，前端不重复实现解析。
      volume_files: mode === 'volume',
      before: filterOn && filterOp === '早于' ? filterDate : undefined,
      after: filterOn && filterOp === '晚于' ? filterDate : undefined,
    });
    if (!r.ok) {
      Message.error(r.error ?? '扫描失败');
      return;
    }
    setScan(r);
  }, [dir, unique, filterOn, filterOp, filterDate, mode]);

  // 卷同步预览：**只读**。不动平台、不动台账。
  // 默认只比标题——章节列表接口没有正文字段，逐字比要一章一章打开编辑页。
  const doVolumeSync = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (!dir) { Message.warning(vocab.pickDirMsg); return; }
    if (running) { Message.warning('有任务正在运行，等它结束再核对'); return; }
    setBusy(true);
    Message.info('正在核对卷文件与平台的差异（只读）…');
    try {
      const r = await bridge.volumeSync(dir, bookId, false);
      if (!r.ok) {
        Message.error(r.error ?? '核对失败');
        return;
      }
      setSyncPlan(r.plan ?? null);
    } finally {
      setBusy(false);
    }
  }, [bookId, dir, running, vocab.pickBookMsg, vocab.pickDirMsg]);

  // 按卷更新：先只读预览 → 二次确认 → 真改写。
  // 「先预览」不是可选项：改写已发布章会重新过审、读者可能收到更新，
  // 而且没有撤销按钮。所以绝不直接 run=true。
  const doVolumeUpdate = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (!dir) { Message.warning(vocab.pickDirMsg); return; }
    if (!selectedVolume) { Message.warning('请先选择要更新的卷'); return; }
    if (running) { Message.warning('有任务正在运行'); return; }

    setBusy(true);
    Message.info('正在生成更新预览（只读，不会改任何东西）…');
    try {
      const preview = await bridge.volumeUpdate(dir, bookId, selectedVolume, false);
      if (!preview.ok) { Message.error(preview.error ?? '生成预览失败'); return; }

      const changed = preview.changedCount ?? 0;
      if (changed === 0) {
        Message.success(`卷「${selectedVolume}」没有需要改写的章。`);
        return;
      }

      const ok = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: '确认按卷更新',
          content: (
            <div>
              <div>卷「{selectedVolume}」将有 <b>{changed}</b> 章被改写。</div>
              {(preview.newCount ?? 0) > 0 && (
                <div style={{ marginTop: 6, color: 'var(--c-ink-soft)' }}>
                  另有 {preview.newCount} 章本地有、平台上没有——这些不会被新增
                  （新增章走「按卷发布」，且必须先在平台建好这一卷）。
                </div>
              )}
              <div style={{ marginTop: 8, color: 'var(--c-sched-text)' }}>
                已发布的章改写后要重新过审，读者可能收到更新。此操作不可撤销。
              </div>
            </div>
          ),
          okText: '确认改写',
          cancelText: '先不改',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!ok) return;

      const res = await bridge.volumeUpdate(dir, bookId, selectedVolume, true);
      if (!res.ok) { Message.error(res.error ?? '更新失败'); return; }
      if ((res.failed ?? 0) > 0) {
        Modal.warning({
          title: '更新结束',
          content: (
            <div>
              <div>{res.summary}</div>
              {res.failHint && (
                <div style={{ marginTop: 8 }}>
                  {vocab.failHintPrefix}<code>{res.failHint}</code>
                </div>
              )}
            </div>
          ),
        });
      } else {
        Message.success(res.summary ?? '更新完成');
      }
    } finally {
      setBusy(false);
    }
  }, [bookId, dir, selectedVolume, running, vocab.pickBookMsg, vocab.pickDirMsg]);

  const doAudit = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (running) { Message.warning('有任务正在运行，等它结束再体检'); return; }
    setBusy(true);
    Message.info('正在抓取平台章节状态…');
    try {
      const r = await bridge.runAudit(
        bookId, volume || null, allVolumes, times, perDay);
      if (!r.ok) {
        Message.error(r.error ?? '体检失败');
        return;
      }
      setAudit(r);
      setPlatformChapters(r.chapters ?? []);
    } finally {
      setBusy(false);
    }
  }, [bookId, volume, allVolumes, times, perDay, running, vocab.pickBookMsg]);

  const startRun = useCallback(async () => {
    if (running) {
      await bridge.cancelRun();
      return;
    }
    if (!state?.loggedIn) { Message.warning(vocab.loginFirstMsg); return; }
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (mode !== 'reschedule' && !(scan && scan.rows.length)) {
      Message.warning(vocab.pickDirMsg);
      return;
    }
    // 只有一卷时不用选：那不是"两个卷里挑一个"，而是唯一选项（后端
    // resolve_batch_volume 也认这条）。强制选会把单卷作品的按卷发布堵死。
    if (mode === 'volume' && !selectedVolume
        && (scan?.volumes?.length ?? 0) > 1) {
      Message.warning('请先在「这一批发哪一卷」里选择要上传的卷——'
        + '不选的话卷归属不可控，会全部落进平台的默认卷。');
      return;
    }

    const count = scan?.rows.length ?? 0;
    const modeLabel = state.modeLabels[mode] ?? mode;
    const confirmText = mode === 'schedule'
      ? `即将上传 ${count} 章到当前作品，模式：${modeLabel}，排期 ${schedulePreview?.start ?? startDate} ~ ${schedulePreview?.end ?? '?'}。`
      : mode === 'edit'
        ? `即将用本地文件替换平台上 ${count} 章的正文。已公开的章改完要重新过审，读者可能收到更新。`
        : `即将上传 ${count} 章到当前作品，模式：${modeLabel}。`;

    // 不可逆动作先确认。文案本身来自核心词汇，不在这里另写一份中文。
    const ok = await new Promise<boolean>((resolve) => {
      Modal.confirm({
        title: mode === 'edit' ? '确认修改' : '确认上传',
        content: confirmText,
        okText: mode === 'edit' ? '确认修改' : '确认上传',
        cancelText: '再想想',
        onOk: () => resolve(true),
        onCancel: () => resolve(false),
      });
    });
    if (!ok) return;

    setBusy(true);
    setProgress({ done: 0, total: count });

    // 传目录与筛选参数，不传正文：后端执行时重新读盘（预览之后改了文件，
    // 发出去的应该是新内容，不是这份快照）。正文经 JS 桥传几百章也是浪费。
    const filter = {
      directory: dir,
      unique_titles: unique,
      // 卷模式必须一起传下去：执行时后端会**重新读盘**解析，不传的话它会
      // 按「一文件一章」把整卷当成一章发出去——预览显示 100 章，实际只发
      // 1 章，而且正文是整卷混在一起的。这是最不能出错的一处。
      volume_files: mode === 'volume',
      before: filterOn && filterOp === '早于' ? filterDate : undefined,
      after: filterOn && filterOp === '晚于' ? filterDate : undefined,
      chapters: reschedFilterOn ? reschedFilterNum : undefined,
      reschedFilter: reschedFilterOn ? reschedFilterNum : '',
    };

    const params: Record<string, unknown> = {
      mode, bookId, headless, useAi, ...filter,
    };
    // 卷模式：告诉后端「这批章进哪一卷」。新建页左上角虽能选卷，但页面上次
    // 选的是哪卷不可预知——后端会在建章之前切到这一卷并回读确认。
    // 只有一卷时传空即可：后端用 resolve_batch_volume 自动取那唯一一卷
    // （强制选卷会把单卷作品整个堵死——它的平台卷下拉根本不显示）。
    if (mode === 'volume') {
      params.targetVolume = selectedVolume
        || (scan?.volumes?.length === 1 ? scan.volumes[0].name : '');
    }
    if (mode === 'schedule') params.schedule = schedulePreview?.slots ?? [];
    if (mode === 'edit' || mode === 'reschedule') {
      params.platformChapters = platformChapters;
    }

    jobLabelRef.current = mode === 'edit' ? '修改' : '上传';
    setRunning(true);
    try {
      const r = await bridge.startRun(params);
      if (!r.ok) {
        Message.error(r.error ?? '无法启动任务');
        setRunning(false);
        setBusy(false);
      }
    } catch (e) {
      Message.error(String(e));
      setRunning(false);
      setBusy(false);
    }
  }, [
    running, state, bookId, mode, scan, dir, schedulePreview, startDate,
    headless, useAi, vocab, unique, filterOn, filterOp, filterDate,
    reschedFilterOn, reschedFilterNum, platformChapters,
  ]);

  // 修改内容/修改排期需要平台章节列表。与 Tk 版一样：这类模式在点主按钮前
  // 必须先拿到平台侧数据，否则匹配不出要改哪些章。
  const ensurePlatformChapters = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return false; }
    if (platformChapters.length) return true;
    setBusy(true);
    Message.info('正在获取平台章节列表…');
    try {
      const r = await bridge.fetchPlatformChapters(bookId, volume || null, allVolumes);
      if (!r.ok) {
        Message.error(r.error ?? '获取章节列表失败');
        return false;
      }
      setPlatformChapters(r.chapters ?? []);
      const vols = (r.volumes ?? [])
        .map((v) => (typeof v === 'string' ? v : v.text ?? ''))
        .filter(Boolean);
      setVolumes(vols);
      return true;
    } finally {
      setBusy(false);
    }
  }, [bookId, platformChapters.length, volume, allVolumes, vocab.pickBookMsg]);

  useEffect(() => {
    if (mode === 'edit' || mode === 'reschedule') {
      void ensurePlatformChapters();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, bookId]);

  // 任务结束后汇报结果。**按事件序号去重**：同一条 result 只处理一次。
  //
  // 为什么必须去重（2026-12 实测）：这个 effect 依赖 events，而 events 只追加
  // 从不清空。若只取「最后一条 result」而不记「处理过哪几条」，那么第二个批次
  // 一开始推的第一条日志就会让 effect 重跑，把**第一个批次的完成框再弹一遍**
  // ——54 章弹 55 次，每个 Modal 各带一层遮罩，用户得一个个点掉；而且末尾
  // 每次都会 setRunning(false)，第二个批次跑到一半界面就以为任务结束了。
  useEffect(() => {
    const pending = events.filter(
      (e) => e.kind === 'result' && typeof e.seq === 'number' && e.seq > lastResultSeqRef.current,
    );
    if (!pending.length) return;
    // 一次轮询可能带回多条（极端情况下），只汇报最新那条：中间那条的结论
    // 已被后面的覆盖，再弹一次只是噪音。
    for (const e of pending) {
      lastResultSeqRef.current = Math.max(lastResultSeqRef.current, e.seq);
    }
    const res = pending[pending.length - 1] as unknown as RunResult;
    const hasCounts = typeof res.success === 'number';
    const hardError = res.ok === false && Boolean(res.error);
    // 一开始就失败（切卷失败、卷名不符等）时，后端会同时给出 success:0 和
    // error。**必须优先显示 error**：只报「成功 0，失败 123」等于什么都没说，
    // 用户只会觉得「工具直接退出了」（2026-12 实测）。
    if (hasCounts && hardError && (res.success ?? 0) === 0) {
      Modal.error({
        title: `未能开始${jobLabelRef.current}`,
        content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.error}</div>,
      });
    } else if (hasCounts) {
      const failed = res.failed ?? 0;
      // 摘要措辞来自核心（upload_done_message）——后端每条 result 都带
      // summary，这里只是兜底；**别在 TS 里重写一份中文**，那就会漂成第三个
      // 版本。真拿不到就报数，不判断「是不是好消息」。
      const summary = res.summary
        ?? `成功 ${res.success} 章${failed ? `，失败 ${failed} 章` : ''}`;
      // 平台已有而跳过的章：确认框说 N 章、实际发 M 章，差额必须说清，
      // 否则用户会以为工具漏发了。措辞来自后端（核心 skipped_existing_message），
      // 这里只负责显示。
      const skipLine = res.skipLine || '';
      if (failed > 0) {
        Modal.warning({
          title: '任务结束',
          content: (
            <div>
              <div>{summary}</div>
              {skipLine && (
                <div style={{ marginTop: 8, color: 'var(--c-ink-soft)' }}>
                  {skipLine}
                </div>
              )}
              {hardError && (
                <div style={{ marginTop: 8, whiteSpace: 'pre-wrap' }}>
                  {res.error}
                </div>
              )}
              {res.failHint && (
                <div style={{ marginTop: 8 }}>
                  {vocab.failHintPrefix}<code>{res.failHint}</code>
                </div>
              )}
            </div>
          ),
        });
      } else if (skipLine) {
        Modal.success({
          title: '任务结束',
          content: (
            <div>
              <div>{summary}</div>
              <div style={{ marginTop: 8, color: 'var(--c-ink-soft)' }}>
                {skipLine}
              </div>
            </div>
          ),
        });
      } else {
        Message.success(summary);
      }
    } else if (hardError) {
      // 上传前的校验失败（例如「平台上缺少这些卷」）会以 ok:false 返回，
      // 没有 success 字段。必须显式弹出来：这类拦截是**防止章节落到错误的卷**，
      // 悄悄吞掉的话用户只会看到任务闪一下就没了，然后以为发完了。
      Modal.error({
        title: `未能开始${jobLabelRef.current}`,
        content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.error}</div>,
      });
    }
    setRunning(false);
    setBusy(false);
    setQidianPaused(false);
    setTypingStatus(null);
    void bridge.getState().then((s) => {
      setState(s);
      if (s.qidian) {
        setQidianLoggedIn(Boolean(s.qidian.loggedIn));
        setQidianCheckpoint(s.qidian.checkpoint);
      }
    }).catch(() => {});
  }, [events]);

  // alert / error 事件同样按序号去重：它们是「后端希望用户知道」的一次性
  // 通知，重复弹就是重复打扰。error 优先走 Message（3 秒自动消失）而不是
  // Modal —— 一次失败通常还会紧跟一条带完整理由的 result，两者叠起来
  // 就是「一个 toast + 一个模态框」两窗，用户会以为出了两件事。
  useEffect(() => {
    const pending = events.filter(
      (e) => (e.kind === 'alert' || e.kind === 'error')
        && typeof e.seq === 'number' && e.seq > lastNoticeSeqRef.current,
    );
    if (!pending.length) return;
    for (const e of pending) {
      lastNoticeSeqRef.current = Math.max(lastNoticeSeqRef.current, e.seq);
      if (e.kind === 'alert' && e.title) {
        Modal.warning({ title: String(e.title), content: String(e.message ?? '') });
      } else if (e.kind === 'error' && e.message) {
        Message.error(String(e.message));
      }
    }
  }, [events]);

  // 排期预览
  useEffect(() => {
    if (!scan?.rows.length) { setSchedulePreview(null); return; }
    const activeSched = platform === 'qidian'
      ? qidianMode === 'schedule'
      : (mode === 'schedule' || mode === 'reschedule');
    if (!activeSched) { setSchedulePreview(null); return; }
    void (async () => {
      const r = await bridge.previewSchedule(
        scan.rows.length, startDate, times, perDay);
      setSchedulePreview(r.ok ? r : null);
    })();
  }, [scan?.rows.length, startDate, times, perDay, mode, platform, qidianMode]);

  const handleCta = useCallback(async () => {
    if (cta.act === 'login') { setLoginPlatform('fanqie'); setLoginOpen(true); return; }
    if (cta.act === 'books') { await refreshBooks(); return; }
    if (cta.act === 'dir') { await pickDir(); return; }
    await startRun();
  }, [cta.act, refreshBooks, pickDir, startRun]);

  const startLogin = useCallback(async (name: string) => {
    const r = loginPlatform === 'qidian'
      ? await bridge.qidianStartLogin(name, qidianConfig.driver)
      : await bridge.startLogin(name);
    if (!r.ok) { Message.error(r.error ?? '无法开始登录'); return; }
    setLoginWaiting(true);
  }, [loginPlatform, qidianConfig.driver]);

  // ---- 三个维护工具 ----
  // 每个都遵循同一条约定：**先预览，确认后才写平台**。修复排期只改时刻；
  // 章节重排默认不碰已公开章；清草稿有本地文件对账，对不上就整批拒绝。

  const doFixSchedule = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (running) { Message.warning('有任务正在运行'); return; }
    setBusy(true);
    try {
      const r = await bridge.planFixSchedule(bookId, times, perDay);
      if (!r.ok || !r.plan) {
        Message.info(r.error ?? '没有需要修复的排期');
        return;
      }
      const plan = r.plan as unknown[];
      if (!Array.isArray(plan) || plan.length === 0) {
        Message.success('排期顺序没问题，没有需要修的章');
        return;
      }
      const ok = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: '确认修复排期',
          content: `将把 ${plan.length} 章排到队列末尾之后。只改发布时间，位置、章号、正文都不动，读者收不到内容更新。`,
          okText: '确认修复',
          cancelText: '先不改',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!ok) return;
      const a = await bridge.applyFixSchedule(bookId, plan, volume);
      if (!a.ok) { Message.error(a.error ?? '修复失败'); return; }
      jobLabelRef.current = '修复排期';
      setRunning(true);
    } finally {
      setBusy(false);
    }
  }, [bookId, times, perDay, running, volume, vocab.pickBookMsg]);

  const doRemap = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (!dir) { Message.warning(vocab.pickDirMsg); return; }
    if (running) { Message.warning('有任务正在运行'); return; }

    // 先跑只读预览（run=false），让用户看到要改写哪些章、为什么。
    setBusy(true);
    Message.info('正在生成改写计划（只读，不会动平台）…');
    try {
      const preview = await bridge.runRemap({
        bookId, directory: dir, run: false, includePublished: false,
      });
      if (!preview.ok) { Message.error(preview.error ?? '生成计划失败'); return; }
      const ok = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: '确认章节重排',
          content: '计划已输出到下方「运行日志」。确认后才会真正改写；默认只动待发布的章，排期不变。',
          okText: '确认改写',
          cancelText: '只看计划',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!ok) return;
      const r = await bridge.runRemap({
        bookId, directory: dir, run: true, includePublished: false,
      });
      if (!r.ok) { Message.error(r.error ?? '重排失败'); return; }
      jobLabelRef.current = '章节重排';
      setRunning(true);
    } finally {
      setBusy(false);
    }
  }, [bookId, dir, running, vocab.pickBookMsg, vocab.pickDirMsg]);

  const doCleanDrafts = useCallback(async () => {
    if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
    if (!dir) { Message.warning(vocab.pickDirMsg); return; }
    if (running) { Message.warning('有任务正在运行'); return; }
    setBusy(true);
    try {
      const survey = await bridge.surveyDrafts(bookId);
      if (!survey.ok) { Message.error(survey.error ?? '读取草稿箱失败'); return; }
      if (!survey.count) { Message.info('草稿箱是空的'); return; }
      const ok = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: '确认清空草稿箱',
          content: `将删除 ${survey.count} 条草稿。删除不可恢复。删前会核对每条草稿的章号在本地都有对应文件，有一条对不上就整批拒绝。`,
          okText: '确认删除',
          cancelText: '取消',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!ok) return;
      const r = await bridge.runCleanDrafts({ bookId, directory: dir });
      if (!r.ok) { Message.error(r.error ?? '清理失败'); return; }
      jobLabelRef.current = '清空草稿箱';
      setRunning(true);
    } finally {
      setBusy(false);
    }
  }, [bookId, dir, running, vocab.pickBookMsg, vocab.pickDirMsg]);

  const finishLogin = useCallback(async () => {
    const r = loginPlatform === 'qidian'
      ? await bridge.qidianFinishLogin()
      : await bridge.finishLogin();
    if (!r.ok) { Message.error(r.error ?? '保存失败'); return; }
    setLoginWaiting(false);
    setLoginOpen(false);
    // 等后端把会话文件写完再刷新状态
    window.setTimeout(async () => {
      const s = await bridge.getState();
      setState(s);
      if (s.qidian) {
        setQidianLoggedIn(Boolean(s.qidian.loggedIn));
        setQidianCheckpoint(s.qidian.checkpoint);
      }
      Message.success('登录已保存');
    }, 600);
  }, [loginPlatform]);

  const probeQidian = useCallback(async () => {
    setQidianProbing(true);
    try {
      const rep = await bridge.qidianProbe(qidianConfig.app_path, qidianConfig.cdp_port);
      setQidianProbeReport(rep);
      Message.info(rep.reason);
    } catch (e) {
      Message.error(String(e));
    } finally {
      setQidianProbing(false);
    }
  }, [qidianConfig.app_path, qidianConfig.cdp_port]);

  const refreshQidianBooks = useCallback(async () => {
    setQidianBooksLoading(true);
    try {
      const r = await bridge.qidianRefreshBooks(state?.qidian?.currentAccount ?? '', qidianConfig.driver);
      if (!r.ok) {
        Message.warning(r.error ?? '读取起点作品失败');
        return;
      }
      setQidianBooks(r.books ?? []);
      Message.success(`找到 ${r.books?.length ?? 0} 部起点作品`);
    } finally {
      setQidianBooksLoading(false);
    }
  }, [state?.qidian?.currentAccount, qidianConfig.driver]);

  const startQidianRun = useCallback(async () => {
    if (running) {
      await bridge.qidianStopRun();
      return;
    }
    if (!qidianBookId.trim()) { Message.warning('请先选择或填写起点作品 Book ID'); return; }
    if (!(scan && scan.rows.length)) { Message.warning(vocab.pickDirMsg); return; }

    const count = scan.rows.length;
    if (qidianMode !== 'draft') {
      const ok = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: '确认起点拟人投稿',
          content: `即将向起点作品 ${qidianBookId} 逐字输入并${qidianMode === 'schedule' ? '定时发布' : '立即发布'} ${count} 章（按 ${qidianConfig.wpm_min}～${qidianConfig.wpm_max} 字/分）。`,
          okText: '确认开始',
          cancelText: '再想想',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!ok) return;
    }

    setBusy(true);
    setQidianPaused(false);
    setTypingStatus(null);
    setProgress({ done: 0, total: count });
    jobLabelRef.current = '起点投稿';
    setRunning(true);
    try {
      const r = await bridge.qidianStartRun({
        bookId: qidianBookId.trim(),
        volume: qidianVolume.trim(),
        directory: dir,
        mode: qidianMode,
        startDate,
        perDay,
        times,
        unique_titles: unique,
        before: filterOn && filterOp === '早于' ? filterDate : undefined,
        after: filterOn && filterOp === '晚于' ? filterDate : undefined,
        resumePolicy: qidianResumePolicy,
        account: state?.qidian?.currentAccount ?? '',
        qidianConfig,
      });
      if (!r.ok) {
        Message.error(r.error ?? '无法启动起点任务');
        setRunning(false);
        setBusy(false);
      }
    } catch (e) {
      Message.error(String(e));
      setRunning(false);
      setBusy(false);
    }
  }, [
    running, qidianBookId, qidianVolume, scan, dir, qidianMode, startDate, perDay,
    times, unique, filterOn, filterOp, filterDate, qidianResumePolicy,
    state?.qidian?.currentAccount, qidianConfig, vocab.pickDirMsg,
  ]);

  if (!state) {
    return <div style={{ padding: 40, color: 'var(--c-ink-soft)' }}>正在加载…</div>;
  }

  const rows = scan?.rows ?? [];

  return (
    <div className="app-shell">
      <div className="brand">
        <div className="brand-name">
          {platform === 'qidian' ? state.qidian.vocab.platformQidian : state.qidian.vocab.platformFanqie}
          {' '}<span className="dot">·</span> 连载发布工作台
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Radio.Group
            type="button"
            size="small"
            value={platform}
            disabled={busy || running}
            onChange={(v) => {
              const next = v as Platform;
              setPlatform(next);
              void bridge.saveUiState({ active_platform: next });
            }}
          >
            <Radio value="fanqie">{state.qidian.vocab.platformFanqie}</Radio>
            <Radio value="qidian">{state.qidian.vocab.platformQidian}</Radio>
          </Radio.Group>
          <div className="brand-links">
            <a onClick={() => window.open(vocab.ghUrl, '_blank')}>GitHub ↗</a>
          </div>
        </div>
      </div>

      {platform === 'fanqie' && (
        <>
          <div style={{ marginBottom: 12 }}>
            <AccountBar
              vocab={vocab}
              accounts={state.accounts}
              current={state.currentAccount}
              loggedIn={state.loggedIn}
              onSwitch={async (name) => {
                const r = await bridge.switchAccount(name);
                if (!r.ok) Message.error(r.error ?? '切换失败');
                const s = await bridge.getState();
                setState(s);
                setBooks([]);
                setBookId(s.guiState.last_book_id ?? '');
              }}
              onLogin={() => { setLoginPlatform('fanqie'); setLoginOpen(true); }}
              disabled={busy}
            />
          </div>

          <GuideBar
            vocab={vocab}
            step={step}
            hint={hint}
            ctaLabel={cta.label}
            ctaDisabled={cta.disabled}
            onCta={() => void handleCta()}
            collapsed={collapsed}
            onToggleCollapse={() => {
              const next = !collapsed;
              setCollapsed(next);
              void bridge.saveUiState({ guidance_collapsed: next });
            }}
          />
        </>
      )}

      <div className="main-grid">
        <div>
          {platform === 'qidian' && (
            <QidianPanel
              vocab={state.qidian.vocab}
              config={qidianConfig}
              onConfigPatch={(patch) => {
                const next = { ...qidianConfig, ...patch };
                setQidianConfig(next);
                void bridge.qidianSaveConfig(patch).then((res) => {
                  if (res.config) setQidianConfig(res.config);
                });
              }}
              modeSpec={state.qidian.modeSpec}
              mode={qidianMode}
              onModeChange={setQidianMode}
              loggedIn={qidianLoggedIn}
              onLogin={() => { setLoginPlatform('qidian'); setLoginOpen(true); }}
              probeReport={qidianProbeReport}
              probing={qidianProbing}
              onProbe={() => void probeQidian()}
              books={qidianBooks}
              bookId={qidianBookId}
              onBookChange={(id) => {
                setQidianBookId(id);
                void bridge.saveUiState({ last_qidian_book_id: id });
              }}
              onRefreshBooks={() => void refreshQidianBooks()}
              booksLoading={qidianBooksLoading}
              volume={qidianVolume}
              onVolumeChange={setQidianVolume}
              startDate={startDate}
              onStartDate={setStartDate}
              perDay={perDay}
              perDayMin={state.perDayMin}
              perDayMax={state.perDayMax}
              onPerDay={setPerDay}
              times={times}
              onTimes={setTimes}
              checkpoint={qidianCheckpoint}
              resumePolicy={qidianResumePolicy}
              onResumePolicyChange={setQidianResumePolicy}
              onClearCheckpoint={() => {
                void bridge.qidianClearCheckpoint().then(() => {
                  setQidianCheckpoint(null);
                  Message.info('已清空断点，将从头敲入');
                });
              }}
              running={running}
              paused={qidianPaused}
              typingStatus={typingStatus}
              onPause={() => {
                void bridge.qidianPauseRun().then((r) => {
                  if (r.ok) setQidianPaused(true);
                });
              }}
              onResume={() => {
                void bridge.qidianResumeRun().then((r) => {
                  if (r.ok) setQidianPaused(false);
                });
              }}
              onStopSave={() => void bridge.qidianStopRun()}
              disabled={busy}
            />
          )}

          <WorkspacePanel
            hideBookPicker={platform === 'qidian'}
            vocab={vocab}
            books={books}
            bookId={bookId}
            onBookChange={async (id) => {
              setBookId(id);
              await bridge.saveUiState({ last_book_id: id });
            }}
            onRefreshBooks={() => void refreshBooks()}
            onOpenManage={() => {
              if (!bookId) { Message.warning(vocab.pickBookMsg); return; }
              window.open(
                `https://fanqienovel.com/main/writer/chapter-manage/${bookId}`,
                '_blank');
            }}
            booksLoading={booksLoading}
            dir={dir}
            onDirChange={setDir}
            isCloudPath={/\/Library\/CloudStorage\/|\/Google Drive\//.test(dir)}
            onPickDir={() => void pickDir()}
            onRescan={() => void scanDir()}
            onOpenDir={() => Message.info('请在「选择文件夹」对话框里定位目录。')}
            unique={unique}
            onUniqueChange={(v) => { setUnique(v); void bridge.saveConfig({ auto_unique: v }); }}
            filterOn={filterOn}
            onFilterToggle={setFilterOn}
            filterOp={filterOp}
            filterDate={filterDate}
            onFilterChange={(op, date) => { setFilterOp(op); setFilterDate(date); }}
            filterInfo={scan ? `筛选: ${scan.files}/${scan.total} 个文件` : ''}
            disabled={busy}
          />

          {platform === 'fanqie' && (
            <ModePanel
            vocab={vocab}
            modeSpec={state.modeSpec}
            mode={mode}
            onModeChange={(m) => {
              // 卷模式与其它模式的解析方式不同（一个文件拆成多章），
              // 切进/切出这条线必须重扫；否则预览里还是上一模式的旧数据，
              // 用户会以为卷文件只解析出了一章。其它模式之间解析方式相同，
              // 不必重扫。
              const crossesVolumeLine = m === 'volume' || mode === 'volume';
              setMode(m);
              if (crossesVolumeLine && dir) void scanDir(dir);
            }}
            useAi={useAi}
            onUseAi={(v) => { setUseAi(v); void bridge.saveConfig({ use_ai: v }); }}
            headless={headless}
            onHeadless={(v) => { setHeadless(v); void bridge.saveConfig({ headless: v }); }}
            autoContinue={autoContinue}
            onAutoContinue={setAutoContinue}
            daysAhead={daysAhead}
            onDaysAhead={setDaysAhead}
            startDate={startDate}
            onStartDate={setStartDate}
            perDay={perDay}
            perDayMin={state.perDayMin}
            perDayMax={state.perDayMax}
            onPerDay={setPerDay}
            times={times}
            onTimes={setTimes}
            volumes={volumes}
            allVolumes={allVolumes}
            onAllVolumes={setAllVolumes}
            volume={volume}
            onVolume={setVolume}
            reschedFilterOn={reschedFilterOn}
            onReschedFilterOn={setReschedFilterOn}
            reschedFilterOp={reschedFilterOp}
            reschedFilterNum={reschedFilterNum}
            onReschedFilter={(op, num) => { setReschedFilterOp(op); setReschedFilterNum(num); }}
            disabled={busy}
          />
          )}
        </div>

        <div>
          <Tabs defaultActiveTab="preview">
            <Tabs.TabPane key="preview" title="章节预览">
              <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                {rows.length === 0 ? (
                  <div className="empty-hint">{vocab.pickDirMsg}</div>
                ) : (
                  <table style={{ width: '100%', fontSize: 13, borderCollapse: 'collapse' }}>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.index} style={{ borderBottom: '1px solid var(--c-hairline)' }}>
                          <td style={{ padding: '4px 6px', color: 'var(--c-ink-soft)', width: 48 }}>
                            {r.chapterNum ?? '?'}
                          </td>
                          <td style={{ padding: '4px 6px' }}>{r.title}</td>
                          <td style={{ padding: '4px 6px', textAlign: 'right', width: 70, color: 'var(--c-ink-soft)' }}>
                            {r.words} 字
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </Tabs.TabPane>
            <Tabs.TabPane key="log" title="运行日志">
              <LogPanel events={events.filter((e) => e.kind === 'log')} />
            </Tabs.TabPane>
          </Tabs>

          {/* 卷模式：每卷的名称/章数/章号范围。卷名是同步时区分「这一卷
              线上有没有」的唯一依据，只给总章数看不出归属。 */}
          {scan?.volumes && scan.volumes.length > 0 && (
            <div className="card" style={{ marginTop: 12 }}>
              <div style={{ fontSize: 13, marginBottom: 6 }}>
                共 {scan.volumes.length} 卷 {scan.rows.length} 章
              </div>
              {scan.volumes.map((v) => (
                <div key={v.file} style={{ fontSize: 13, color: 'var(--c-ink-soft)' }}>
                  卷「{v.name}」 {v.count} 章
                  {v.range ? `（第 ${v.range[0]}–${v.range[1]} 章）` : '（无章号）'}
                </div>
              ))}
              {scan.problems?.map((p, i) => (
                <Alert key={i} style={{ marginTop: 6 }} type="warning" content={p} />
              ))}
            </div>
          )}

          {mode === 'volume' && (
            <div className="card" style={{ marginTop: 12 }}>
              <div className="card-title">这一批发哪一卷</div>
              <Select
                style={{ width: '100%' }}
                placeholder={(scan?.volumes?.length ?? 0) > 1
                  ? '请选择要上传的卷（必选）'
                  : '只有一卷，自动就用它'}
                value={selectedVolume || undefined}
                onChange={(v) => setSelectedVolume(String(v))}
                disabled={busy || running}
                options={(scan?.volumes ?? []).map((v) => ({
                  label: `卷「${v.name}」 ${v.count} 章`,
                  value: v.name,
                }))}
              />
              <div style={{ marginTop: 8, fontSize: 12, color: 'var(--c-ink-soft)' }}>
                番茄的新建章节页左上角能选卷，新章进的是<b>当前选中的那一卷</b>。
                所以工具会先切到这一卷、回读确认，再开始建章。卷名必须与平台上完全一致，
                否则会在开始前就拦下。
              </div>
              {!selectedVolume && (scan?.volumes?.length ?? 0) > 1 && (
                <Alert
                  style={{ marginTop: 8 }}
                  type="warning"
                  content="未选择卷：不选的话整批会按「全体章节」发出去，卷归属不可控。请先选一卷。"
                />
              )}
            </div>
          )}

          {scan && scan.duplicateTitles.length > 0 && (
            <Alert
              style={{ marginTop: 8 }}
              type="warning"
              content={`检测到重复标题：${scan.duplicateTitles.join('、')}（番茄不允许同名章节）`}
            />
          )}

          {schedulePreview && (
            <div className="card" style={{ marginTop: 12 }}>
              <div style={{ fontSize: 13 }}>
                排期：{schedulePreview.start} ~ {schedulePreview.end}
                （共 {schedulePreview.slots.length} 章）
              </div>
              {schedulePreview.inPast && (
                <Alert style={{ marginTop: 8 }} type="warning"
                       content="起始日期已过去，平台可能拒绝定时发布到过去的日期。" />
              )}
            </div>
          )}

          {syncPlan && <VolumeSyncView plan={syncPlan} />}
          {audit && <AuditView audit={audit} vocab={vocab} />}
        </div>
      </div>

      <div className="action-bar" style={{ display: platform === 'fanqie' ? undefined : 'none' }}>
        <Button
          type="primary"
          onClick={() => void startRun()}
          disabled={!running && cta.disabled && !busy}
        >
          {running ? '停止' : mode === 'edit' || mode === 'reschedule' ? '开始修改' : '开始上传'}
        </Button>
        <span style={{ width: 1, height: 20, background: 'var(--c-hairline)' }} />
        {mode === 'volume' && (
          <>
            <Tooltip content="核对卷文件与平台上已有章节的差异：新增 / 待改写 / 未变 / 线上多余。只读，不改任何东西。">
              <Button size="small" disabled={busy} onClick={() => void doVolumeSync()}>
                核对卷同步
              </Button>
            </Tooltip>
            <Tooltip content="把本地这一卷里有改动的章节改写回平台。先给预览，确认后才改；已发布章改写会重新过审，读者可能收到更新。">
              <Button
                size="small"
                disabled={busy || !selectedVolume}
                onClick={() => void doVolumeUpdate()}
              >
                按卷更新…
              </Button>
            </Tooltip>
          </>
        )}
        <Tooltip content={vocab.tipAudit}>
          <Button size="small" onClick={() => void doAudit()} disabled={busy}>
            {vocab.btnAudit}
          </Button>
        </Tooltip>
        <Tooltip content={vocab.tipFixSched}>
          <Button size="small" disabled={busy} onClick={() => void doFixSchedule()}>
            {vocab.btnFixSched}
          </Button>
        </Tooltip>
        <Tooltip content={vocab.tipRemap}>
          <Button size="small" disabled={busy} onClick={() => void doRemap()}>
            {vocab.btnRemap}
          </Button>
        </Tooltip>
        <Tooltip content={vocab.tipClean}>
          <Button size="small" disabled={busy} onClick={() => void doCleanDrafts()}>
            {vocab.btnClean}
          </Button>
        </Tooltip>
        <div className="progress-wrap">
          <Progress
            percent={progress.total ? (progress.done / progress.total) * 100 : 0}
            showText={false}
          />
        </div>
        <span style={{ fontSize: 12, color: 'var(--c-ink-soft)', minWidth: 52, textAlign: 'right' }}>
          {progress.total ? `${progress.done}/${progress.total}` : ''}
        </span>
      </div>

      {platform === 'qidian' && (
        <div className="action-bar">
          <Button
            type="primary"
            status={running ? 'danger' : undefined}
            onClick={() => void startQidianRun()}
            disabled={!running && busy}
          >
            {running ? state.qidian.vocab.btnStopSave : '开始起点投稿'}
          </Button>
          <div className="progress-wrap">
            <Progress
              percent={progress.total ? (progress.done / progress.total) * 100 : 0}
              showText={false}
            />
          </div>
          <span style={{ fontSize: 12, color: 'var(--c-ink-soft)', minWidth: 52, textAlign: 'right' }}>
            {progress.total ? `${progress.done}/${progress.total}` : ''}
          </span>
        </div>
      )}

      <LoginPrompt
        open={loginOpen}
        waiting={loginWaiting}
        onClose={async () => {
          if (loginWaiting) {
            if (loginPlatform === 'qidian') await bridge.qidianCancelLogin();
            else await bridge.cancelLogin();
          }
          setLoginOpen(false);
          setLoginWaiting(false);
        }}
        onStart={(name) => void startLogin(name)}
        onFinish={() => void finishLogin()}
      />
    </div>
  );
}

/** 卷同步预览。
 *
 * 报告里不摆零值（AGENTS.md）：某类没有就整行不出现，而不是写「待改写：0 章」。
 * 「线上多余」只报告、不提供删除——工具没有删除已发布章节的能力，做成看起来
 * 能删的样子只会误导。
 */
function VolumeSyncView({ plan }: { plan: VolumeSyncPlan }) {
  const t = plan.totals;
  const none = t.new === 0 && t.changed === 0 && t.online_only === 0;
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <div className="card-title">卷同步核对（只读）</div>
      {plan.volumes.map((v) => (
        <div key={v.file} style={{ marginBottom: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 500 }}>
            卷「{v.name}」
            {v.range ? `  第 ${v.range[0]}–${v.range[1]} 章` : ''}
            {v.skipped ? (
              <span style={{ color: 'var(--c-ok)', fontWeight: 400 }}>
                {'  '}—— 文件与上次同步时一致，整卷跳过
              </span>
            ) : null}
          </div>
          {v.existsInPlatform === false && (
            <Alert
              style={{ marginTop: 6 }}
              type="error"
              content={`平台上没有叫「${v.name}」的卷（平台现有：${plan.platformVolumes.join('、') || '无'}）。工具不能建卷——请先在网页端建好这一卷，否则发布时会被拦下（新章只能进平台上已有的卷）。`}
            />
          )}
          {!v.skipped && (
            <div style={{ fontSize: 13, color: 'var(--c-ink-soft)', paddingLeft: 12 }}>
              {v.new.length > 0 && (
                <div>新增 {v.new.length} 章：{v.new.slice(0, 10).map((c) => `第${c.num}章`).join('、')}{v.new.length > 10 ? ' …' : ''}</div>
              )}
              {v.changed.length > 0 && (
                <div style={{ color: 'var(--c-sched-text)' }}>
                  待改写 {v.changed.length} 章：{v.changed.slice(0, 10).map((c) => `第${c.num}章`).join('、')}{v.changed.length > 10 ? ' …' : ''}
                </div>
              )}
              {v.unknown.length > 0 && (
                <div>未比对 {v.unknown.length} 章（标题相同，正文未逐字核对）</div>
              )}
              {v.sameCount > 0 && <div>未变 {v.sameCount} 章</div>}
            </div>
          )}
        </div>
      ))}
      {plan.online_only.length > 0 && (
        <Alert
          style={{ marginTop: 8 }}
          type="warning"
          content={`线上有 ${plan.online_only.length} 章本地没有：${plan.online_only.slice(0, 10).map((c) => `第${c.num}章`).join('、')}${plan.online_only.length > 10 ? ' …' : ''}。这些章不会被动——工具没有删除已发布章节的能力。`}
        />
      )}
      {t.new > 0 && (
        <div style={{ marginTop: 8, fontSize: 12, color: 'var(--c-ink-soft)' }}>
          新增章要用「按卷发布」发，一次选定一卷：新章进的是平台当前选中的那一卷。卷 1/2/3 依次发时逐次选卷，归属才正确。
        </div>
      )}
      {none && <div style={{ color: 'var(--c-ok)' }}>✓ 本地与平台一致，没有需要处理的内容。</div>}
    </div>
  );
}

function AuditView({ audit, vocab }: { audit: AuditResult; vocab: Vocab }) {
  const hasFindings = audit.lines.length > 0 || audit.reviewBlock;
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <div className="card-title">缺口体检</div>
      {!hasFindings && <div style={{ color: 'var(--c-ok)' }}>{vocab.auditCleanLine}</div>}
      {audit.lines.map((l, i) => (
        <div key={i} style={{ fontSize: 13, marginBottom: 4 }}>{l}</div>
      ))}
      {audit.reviewBlock && (
        <div style={{ marginTop: 8, fontSize: 13, color: 'var(--c-warn)' }}>
          <div>{audit.reviewBlock.headline}</div>
          <div>{audit.reviewBlock.where}</div>
          <div>{audit.reviewBlock.neverPasses}</div>
        </div>
      )}
      {audit.scheduleLines.length > 0 && (
        <div style={{ marginTop: 8, fontSize: 13 }}>
          {audit.scheduleLines.map((l, i) => <div key={i}>{l}</div>)}
        </div>
      )}
    </div>
  );
}
