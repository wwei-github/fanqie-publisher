import {
  Alert, Button, Checkbox, DatePicker, Input, InputNumber, Progress,
  Radio, Select, Tooltip,
} from '@arco-design/web-react';
import type {
  Book, QidianCheckpointInfo, QidianConfig, QidianMode,
  QidianProbeReport, QidianVocab, TypingStatus,
} from '../types';

interface Props {
  vocab: QidianVocab;
  config: QidianConfig;
  onConfigPatch: (patch: Partial<QidianConfig>) => void;
  modeSpec: [QidianMode, [string, string]][];
  mode: QidianMode;
  onModeChange: (m: QidianMode) => void;

  loggedIn: boolean;
  onLogin: () => void;
  probeReport: QidianProbeReport | null;
  probing: boolean;
  onProbe: () => void;

  books: Book[];
  bookId: string;
  onBookChange: (id: string) => void;
  onRefreshBooks: () => void;
  booksLoading: boolean;
  volume: string;
  onVolumeChange: (v: string) => void;

  startDate: string;
  onStartDate: (v: string) => void;
  perDay: number;
  perDayMin: number;
  perDayMax: number;
  onPerDay: (v: number) => void;
  times: string;
  onTimes: (v: string) => void;

  checkpoint: QidianCheckpointInfo | null;
  resumePolicy: 'ask' | 'discard' | 'skip';
  onResumePolicyChange: (v: 'ask' | 'discard' | 'skip') => void;
  onClearCheckpoint: () => void;

  running: boolean;
  paused: boolean;
  typingStatus: TypingStatus | null;
  onPause: () => void;
  onResume: () => void;
  onStopSave: () => void;
  disabled: boolean;
}

/** 起点「作家助手」专属配置、客户端探测、断点提示与实时码字仪表盘。 */
export function QidianPanel(p: Props) {
  const { vocab, config } = p;
  const driverBadge = p.probeReport
    ? (p.probeReport.cdp_ok ? vocab.driverElectron : vocab.driverWeb)
    : (config.driver === 'electron'
      ? vocab.driverElectron
      : config.driver === 'web'
        ? vocab.driverWeb
        : vocab.driverUnknown);
  const driverColor = p.probeReport || config.driver !== 'auto'
    ? 'var(--c-ok)'
    : 'var(--c-ink-soft)';

  const etaMin = p.typingStatus ? (p.typingStatus.etaSeconds / 60).toFixed(1) : '0.0';
  const pct = p.typingStatus && p.typingStatus.total > 0
    ? Math.min(100, (p.typingStatus.done / p.typingStatus.total) * 100)
    : 0;

  return (
    <>
      <div className="card">
        <div className="card-title">
          {vocab.platformQidian}
          <Tooltip content={vocab.sectionHelp['客户端驱动']}>
            <a className="section-help">(?)</a>
          </Tooltip>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13, color: driverColor }}>{driverBadge}</span>
          <Button size="small" loading={p.probing} onClick={p.onProbe} disabled={p.disabled}>
            {vocab.btnProbe}
          </Button>
          <Button size="small" onClick={p.onLogin} disabled={p.disabled}>
            {p.loggedIn ? '● 已登录（重登）' : '○ 登录起点'}
          </Button>
          <Select
            size="small"
            style={{ width: 135 }}
            value={config.driver}
            disabled={p.disabled}
            onChange={(v) => p.onConfigPatch({ driver: v as QidianConfig['driver'] })}
            options={[
              { label: '自动探测', value: 'auto' },
              { label: '桌面端 (CDP)', value: 'electron' },
              { label: '网页版兜底', value: 'web' },
            ]}
          />
        </div>

        {p.probeReport && (
          <div style={{ marginTop: 8, fontSize: 12, color: 'var(--c-ink-soft)' }}>
            {p.probeReport.reason}
          </div>
        )}

        <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 10 }}>
          <Select
            style={{ flex: 1, minWidth: 0 }}
            size="small"
            placeholder="选择起点作品（或下方手填作品 ID）"
            value={p.bookId || undefined}
            onChange={(v) => p.onBookChange(String(v))}
            options={p.books.map((b) => ({ label: `${b.name} (${b.bookId})`, value: b.bookId }))}
            disabled={p.disabled}
            allowClear
            showSearch
          />
          <Button
            size="small"
            loading={p.booksLoading}
            onClick={p.onRefreshBooks}
            disabled={p.disabled}
          >
            ↻
          </Button>
        </div>

        <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
          <Input
            size="small"
            placeholder="作品 Book ID"
            value={p.bookId}
            onChange={p.onBookChange}
            disabled={p.disabled}
          />
          <Input
            size="small"
            placeholder="目标分卷名（可选）"
            value={p.volume}
            onChange={p.onVolumeChange}
            disabled={p.disabled}
          />
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          发布与拟人手速
          <Tooltip content={vocab.sectionHelp['拟人手速']}>
            <a className="section-help">(?)</a>
          </Tooltip>
        </div>

        <Radio.Group
          value={p.mode}
          onChange={(v) => p.onModeChange(v as QidianMode)}
          disabled={p.disabled}
          style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}
        >
          {p.modeSpec.map(([key, [label]]) => (
            <Radio key={key} value={key}>{label}</Radio>
          ))}
        </Radio.Group>

        {p.mode === 'schedule' && (
          <div style={{ display: 'flex', gap: 10, marginTop: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <span style={{ fontSize: 13 }}>起始日期:</span>
            <DatePicker
              size="small"
              style={{ width: 145 }}
              value={p.startDate || undefined}
              onChange={(v) => p.onStartDate(v ?? '')}
              disabled={p.disabled}
            />
            <span style={{ fontSize: 13 }}>每天:</span>
            <InputNumber
              size="small"
              style={{ width: 72 }}
              min={p.perDayMin}
              max={p.perDayMax}
              value={p.perDay}
              onChange={(v) => p.onPerDay(Number(v) || p.perDayMin)}
              disabled={p.disabled}
            />
            <span style={{ fontSize: 13 }}>时间:</span>
            <Input
              size="small"
              style={{ width: 150 }}
              value={p.times}
              onChange={p.onTimes}
              placeholder="08:00,20:00"
              disabled={p.disabled}
            />
          </div>
        )}

        <div style={{ display: 'flex', gap: 10, marginTop: 12, flexWrap: 'wrap', alignItems: 'center' }}>
          <Tooltip content={vocab.tipHumanTyping}>
            <span style={{ fontSize: 13 }}>手速 (字/分):</span>
          </Tooltip>
          <InputNumber
            size="small"
            style={{ width: 78 }}
            min={20}
            max={600}
            value={config.wpm_min}
            onChange={(v) => p.onConfigPatch({ wpm_min: Number(v) || 60 })}
            disabled={p.disabled}
          />
          <span>~</span>
          <InputNumber
            size="small"
            style={{ width: 78 }}
            min={20}
            max={600}
            value={config.wpm_max}
            onChange={(v) => p.onConfigPatch({ wpm_max: Number(v) || 150 })}
            disabled={p.disabled}
          />
          <Tooltip content={vocab.tipTypoRate}>
            <span style={{ fontSize: 13 }}>错字率 (%):</span>
          </Tooltip>
          <InputNumber
            size="small"
            style={{ width: 78 }}
            min={0}
            max={8}
            step={0.5}
            value={Number((config.typo_rate * 100).toFixed(1))}
            onChange={(v) => p.onConfigPatch({ typo_rate: (Number(v) || 0) / 100 })}
            disabled={p.disabled}
          />
        </div>

        <div style={{ display: 'flex', gap: 16, marginTop: 10, flexWrap: 'wrap' }}>
          <Tooltip content={vocab.tipPreventSleep}>
            <Checkbox
              checked={config.prevent_sleep}
              onChange={(v) => p.onConfigPatch({ prevent_sleep: v })}
              disabled={p.disabled}
            >
              防系统休眠
            </Checkbox>
          </Tooltip>
          <Checkbox
            checked={config.headless}
            onChange={(v) => p.onConfigPatch({ headless: v })}
            disabled={p.disabled}
          >
            后台静默运行
          </Checkbox>
        </div>
      </div>

      {p.checkpoint && (
        <Alert
          type="info"
          style={{ marginTop: 12 }}
          content={(
            <div>
              <div style={{ fontSize: 13 }}>
                检测到未完成断点：《{p.checkpoint.title}》（已校验写入 {p.checkpoint.typed_chars} 字）
              </div>
              <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                <Button
                  size="mini"
                  type={p.resumePolicy === 'ask' ? 'primary' : 'secondary'}
                  disabled={p.disabled}
                  onClick={() => p.onResumePolicyChange('ask')}
                >
                  {vocab.btnResumeCheckpoint}
                </Button>
                <Button
                  size="mini"
                  disabled={p.disabled}
                  onClick={p.onClearCheckpoint}
                >
                  {vocab.btnDiscardCheckpoint}
                </Button>
              </div>
            </div>
          )}
        />
      )}

      {p.running && (
        <div className="card" style={{ marginTop: 12 }}>
          <div className="card-title">实时码字仪表盘</div>
          <Progress percent={pct} showText={false} />
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6, fontSize: 12, color: 'var(--c-ink-soft)' }}>
            <span>
              {p.typingStatus
                ? `${p.typingStatus.done} / ${p.typingStatus.total} 字`
                : '正在初始化编辑器…'}
            </span>
            <span>
              {p.typingStatus
                ? `${p.typingStatus.liveWpm.toFixed(0)} 字/分 · 约剩 ${etaMin} 分钟`
                : ''}
            </span>
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <Button
              size="small"
              onClick={p.paused ? p.onResume : p.onPause}
            >
              {p.paused ? vocab.btnResume : vocab.btnPause}
            </Button>
            <Button
              size="small"
              status="danger"
              onClick={p.onStopSave}
            >
              {vocab.btnStopSave}
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
