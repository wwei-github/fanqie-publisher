import {
  Radio, Checkbox, InputNumber, Input, DatePicker, Select, Tooltip,
} from '@arco-design/web-react';
import type { Mode, Vocab } from '../types';

interface Props {
  vocab: Vocab;
  modeSpec: [string, [string, string]][];
  mode: Mode;
  onModeChange: (m: Mode) => void;

  useAi: boolean;
  onUseAi: (v: boolean) => void;
  headless: boolean;
  onHeadless: (v: boolean) => void;

  autoContinue: boolean;
  onAutoContinue: (v: boolean) => void;
  daysAhead: string;
  onDaysAhead: (v: string) => void;

  startDate: string;
  onStartDate: (v: string) => void;
  perDay: number;
  perDayMin: number;
  perDayMax: number;
  onPerDay: (v: number) => void;
  times: string;
  onTimes: (v: string) => void;

  volumes: string[];
  allVolumes: boolean;
  onAllVolumes: (v: boolean) => void;
  volume: string;
  onVolume: (v: string) => void;

  reschedFilterOn: boolean;
  onReschedFilterOn: (v: boolean) => void;
  reschedFilterOp: string;
  reschedFilterNum: string;
  onReschedFilter: (op: string, num: string) => void;

  disabled: boolean;
}

/** 「操作模式」面板。五种模式的可用选项由模式决定——与 Tk 版 _on_mode_change
 * 的显隐规则一致：定时发布还要起始日期/每天章数/时间点，修改排期也要这三项，
 * 其余模式只留 AI 与后台静默。
 */
export function ModePanel(p: Props) {
  const { vocab } = p;
  const isPublishRow = p.modeSpec.filter(([, v]) => v[1] === 'pub');
  const isModifyRow = p.modeSpec.filter(([, v]) => v[1] === 'mod');
  const needsSchedule = p.mode === 'schedule' || p.mode === 'reschedule';
  const needsVolume = p.volumes.length > 1;

  const renderRadio = ([key, [label]]: [string, [string, string]]) => (
    <Radio key={key} value={key}>{label}</Radio>
  );

  return (
    <div className="card">
      <div className="card-title">
        操作模式
        <Tooltip content={vocab.sectionHelp['操作模式']}>
          <a className="section-help">(?)</a>
        </Tooltip>
      </div>

      <Radio.Group
        value={p.mode}
        onChange={(v) => p.onModeChange(v as Mode)}
        disabled={p.disabled}
        style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}
      >
        {isPublishRow.map(renderRadio)}
      </Radio.Group>
      <div style={{ height: 8 }} />
      <Radio.Group
        value={p.mode}
        onChange={(v) => p.onModeChange(v as Mode)}
        disabled={p.disabled}
        style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}
      >
        {isModifyRow.map(renderRadio)}
      </Radio.Group>

      <div style={{ display: 'flex', gap: 16, marginTop: 12, flexWrap: 'wrap' }}>
        {p.mode !== 'reschedule' && p.mode !== 'edit' && (
          <Checkbox
            checked={p.useAi}
            onChange={p.onUseAi}
            disabled={p.disabled}
          >
            稿件使用了 AI 创作
          </Checkbox>
        )}
        <Checkbox
          checked={p.headless}
          onChange={p.onHeadless}
          disabled={p.disabled}
        >
          后台静默运行
        </Checkbox>
      </div>

      {p.mode === 'schedule' && (
        <div style={{ display: 'flex', gap: 16, marginTop: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <Tooltip content="自动接在平台队列末尾之后排：先填满队尾那天剩下的时间点，再逐日往后，且只发平台上还没有的章。">
            <Checkbox
              checked={p.autoContinue}
              onChange={p.onAutoContinue}
              disabled={p.disabled}
            >
              接着上次往后排
            </Checkbox>
          </Tooltip>
          <span style={{ fontSize: 13, color: 'var(--c-ink-soft)' }}>排到:</span>
          <Input
            size="small"
            style={{ width: 70 }}
            value={p.daysAhead}
            onChange={p.onDaysAhead}
            disabled={p.disabled || p.autoContinue}
            placeholder="全部"
          />
          <span style={{ fontSize: 13, color: 'var(--c-ink-soft)' }}>天后</span>
        </div>
      )}

      {needsSchedule && (
        <div style={{ display: 'flex', gap: 10, marginTop: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 13 }}>起始日期:</span>
          <DatePicker
            size="small"
            style={{ width: 150 }}
            value={p.startDate || undefined}
            onChange={(v) => p.onStartDate(v ?? '')}
            disabled={p.disabled || (p.mode === 'schedule' && p.autoContinue)}
          />
          <span style={{ fontSize: 13 }}>每天章数:</span>
          <InputNumber
            size="small"
            style={{ width: 80 }}
            min={p.perDayMin}
            max={p.perDayMax}
            value={p.perDay}
            onChange={(v) => p.onPerDay(Number(v) || p.perDayMin)}
            disabled={p.disabled}
          />
          <span style={{ fontSize: 13 }}>发布时间:</span>
          <Input
            size="small"
            style={{ width: 180 }}
            value={p.times}
            onChange={p.onTimes}
            placeholder="08:00,12:00,20:00"
            disabled={p.disabled}
          />
        </div>
      )}

      {needsVolume && (
        <div style={{ display: 'flex', gap: 10, marginTop: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <Checkbox
            checked={p.allVolumes}
            onChange={p.onAllVolumes}
            disabled={p.disabled}
          >
            合并所有卷
          </Checkbox>
          <span style={{ fontSize: 13 }}>选择分卷:</span>
          <Select
            size="small"
            style={{ width: 180 }}
            value={p.volume || undefined}
            onChange={(v) => p.onVolume(String(v))}
            options={p.volumes.map((v) => ({ label: v, value: v }))}
            disabled={p.disabled || p.allVolumes}
          />
        </div>
      )}

      {(p.mode === 'edit' || p.mode === 'reschedule') && (
        <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <Checkbox
            checked={p.reschedFilterOn}
            onChange={p.onReschedFilterOn}
            disabled={p.disabled}
          >
            按章节号筛选
          </Checkbox>
          <Select
            size="small"
            style={{ width: 70 }}
            value={p.reschedFilterOp}
            onChange={(v) => p.onReschedFilter(String(v), p.reschedFilterNum)}
            options={[{ label: '≤', value: '≤' }, { label: '≥', value: '≥' }]}
            disabled={p.disabled || !p.reschedFilterOn}
          />
          <Input
            size="small"
            style={{ width: 140 }}
            value={p.reschedFilterNum}
            onChange={(v) => p.onReschedFilter(p.reschedFilterOp, v)}
            placeholder="1,3,5-10"
            disabled={p.disabled || !p.reschedFilterOn}
          />
        </div>
      )}
    </div>
  );
}
