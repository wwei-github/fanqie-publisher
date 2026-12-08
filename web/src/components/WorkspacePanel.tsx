import { Select, Button, Input, Checkbox, Tooltip, DatePicker } from '@arco-design/web-react';
import type { Book, Vocab } from '../types';

interface Props {
  vocab: Vocab;
  books: Book[];
  bookId: string;
  onBookChange: (id: string) => void;
  onRefreshBooks: () => void;
  onOpenManage: () => void;
  booksLoading: boolean;

  dir: string;
  onPickDir: () => void;
  onRescan: () => void;
  onOpenDir: () => void;

  unique: boolean;
  onUniqueChange: (v: boolean) => void;

  filterOn: boolean;
  onFilterToggle: (v: boolean) => void;
  filterOp: '早于' | '晚于';
  filterDate: string;
  onFilterChange: (op: '早于' | '晚于', date: string) => void;

  filterInfo: string;
  disabled: boolean;
}

/** 「作品与章节」面板：选作品、选目录、两个筛选开关。
 *
 * 目录一行是 Tk 版信息架构里最挤的地方，Web 版把长路径放到只读输入框里，
 * 按钮保持图标+文字。路径末尾对齐（用户的章节夹通常在同一父目录下）。
 */
export function WorkspacePanel(p: Props) {
  const { vocab } = p;
  return (
    <div className="card">
      <div className="card-title">
        作品与章节
        <Tooltip content={vocab.sectionHelp['作品与章节']}>
          <a className="section-help">(?)</a>
        </Tooltip>
      </div>

      <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
        <Select
          style={{ flex: 1, minWidth: 0 }}
          placeholder={vocab.bookPlaceholder}
          value={p.bookId || undefined}
          onChange={(v) => p.onBookChange(String(v))}
          options={p.books.map((b) => ({ label: b.name, value: b.bookId }))}
          disabled={p.disabled}
          showSearch
        />
        <Tooltip content="刷新作品列表">
          <Button
            size="small"
            loading={p.booksLoading}
            onClick={p.onRefreshBooks}
            disabled={p.disabled}
          >
            ↻
          </Button>
        </Tooltip>
        <Tooltip content="在浏览器里打开章节管理页">
          <Button size="small" onClick={p.onOpenManage} disabled={p.disabled}>
            📖
          </Button>
        </Tooltip>
      </div>

      <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 8 }}>
        <Input
          value={p.dir}
          readOnly
          size="small"
          placeholder={vocab.pickDirMsg}
          style={{ flex: 1, minWidth: 0 }}
        />
        <Button size="small" onClick={p.onPickDir} disabled={p.disabled}>
          选择文件夹
        </Button>
        <Tooltip content="重新扫描目录">
          <Button size="small" onClick={p.onRescan} disabled={p.disabled}>↻</Button>
        </Tooltip>
        <Tooltip content="在目录选择器中定位">
          <Button size="small" onClick={p.onOpenDir} disabled={p.disabled}>📂</Button>
        </Tooltip>
      </div>

      <div style={{ display: 'flex', gap: 16, marginTop: 10, flexWrap: 'wrap' }}>
        <Checkbox
          checked={p.unique}
          onChange={p.onUniqueChange}
          disabled={p.disabled}
        >
          自动处理重名
        </Checkbox>
        <Checkbox
          checked={p.filterOn}
          onChange={p.onFilterToggle}
          disabled={p.disabled}
        >
          按修改日期筛选
        </Checkbox>
      </div>

      {p.filterOn && (
        <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 8 }}>
          <Select
            size="small"
            value={p.filterOp}
            style={{ width: 90 }}
            onChange={(v) => p.onFilterChange(v as '早于' | '晚于', p.filterDate)}
            options={[{ label: '早于', value: '早于' }, { label: '晚于', value: '晚于' }]}
            disabled={p.disabled}
          />
          <DatePicker
            size="small"
            showTime
            value={p.filterDate || undefined}
            style={{ width: 200 }}
            onChange={(v) => p.onFilterChange(p.filterOp, v ?? '')}
            disabled={p.disabled}
          />
        </div>
      )}

      {p.filterInfo && (
        <div style={{ marginTop: 8, fontSize: 12, color: 'var(--c-ink-soft)' }}>
          {p.filterInfo}
        </div>
      )}
    </div>
  );
}
