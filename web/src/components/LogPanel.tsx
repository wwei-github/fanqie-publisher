import { useEffect, useRef } from 'react';
import type { BusEvent } from '../types';

interface Props {
  events: BusEvent[];
}

/** 运行日志面板：只追加、自动滚到底。
 *
 * 事件来自 bridge 的轮询，已经按发生顺序排好；这里不重新排序，也不按级别
 * 过滤——Tk 版的日志面板同样全量展示，用户排查时要的是完整时间线。
 */
export function LogPanel({ events }: Props) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // 只有已经在底部附近时才自动滚动：用户往上翻看历史时不该被拽回底部。
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    if (nearBottom) el.scrollTop = el.scrollHeight;
  }, [events]);

  return (
    <div className="log-panel" ref={ref}>
      {events.length === 0 ? (
        <span className="log-line debug">（运行日志会显示在这里）</span>
      ) : (
        events.map((e) => (
          <div key={e.seq} className={`log-line ${e.level ?? ''}`}>
            {e.time && <span className="log-time">{e.time}</span>}
            {e.message}
          </div>
        ))
      )}
    </div>
  );
}
