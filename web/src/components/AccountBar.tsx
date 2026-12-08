import { Select, Button, Tooltip } from '@arco-design/web-react';
import type { Vocab } from '../types';

interface Props {
  vocab: Vocab;
  accounts: string[];
  current: string;
  loggedIn: boolean;
  onSwitch: (name: string) => void;
  onLogin: () => void;
  disabled: boolean;
}

/** 顶部账号条：账号下拉 + 登录状态。
 *
 * 「已登录」判据是 .auth_state.json 存在（与 Tk 版 _refresh_auth_status
 * 同口径）。账号文件被删/改名时 bridge 已经把 current 置空，这里不猜。
 */
export function AccountBar({
  vocab, accounts, current, loggedIn, onSwitch, onLogin, disabled,
}: Props) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
      <span style={{ color: 'var(--c-ink-soft)', fontSize: 13 }}>账号</span>
      <Select
        style={{ width: 180 }}
        size="small"
        value={current || undefined}
        placeholder="（未选择）"
        disabled={disabled}
        onChange={(v) => onSwitch(String(v))}
        options={accounts.map((a) => ({ label: a, value: a }))}
      />
      <Button size="small" onClick={onLogin} disabled={disabled}>
        登录 / 新建
      </Button>
      <span
        style={{
          fontSize: 13,
          color: loggedIn ? 'var(--c-ok)' : 'var(--c-warn)',
        }}
      >
        {loggedIn ? '● 已登录' : '○ 未登录'}
      </span>
      <Tooltip content={vocab.sectionHelp['账号']}>
        <a className="section-help">(?)</a>
      </Tooltip>
    </div>
  );
}
