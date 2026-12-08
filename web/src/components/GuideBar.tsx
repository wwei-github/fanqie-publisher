import { Button } from '@arco-design/web-react';
import type { Vocab } from '../types';

interface Props {
  vocab: Vocab;
  step: number;              // 1..4
  hint: string;
  ctaLabel: string;
  ctaDisabled: boolean;
  onCta: () => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
}

/** 新手引导栏。
 *
 * 行为与 Tk 版对齐的关键是**「下一步」是那颗真按钮的镜像**：文字和能不能点
 * 都由调用方从目标动作本身取出，这里不另判一套。两套判据对不上，用户就会
 * 看到「引导栏说能点、点了却报错」。
 */
export function GuideBar({
  vocab, step, hint, ctaLabel, ctaDisabled, onCta, collapsed, onToggleCollapse,
}: Props) {
  if (collapsed) {
    return (
      <div className="guide-bar" style={{ padding: '6px 14px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <a style={{ fontSize: 13, color: 'var(--c-tomato-dark)', cursor: 'pointer' }}
             onClick={onToggleCollapse}>
            ▸ 新手引导
          </a>
          <span style={{ flex: 1 }} />
          <Button size="mini" type="outline" disabled={ctaDisabled} onClick={onCta}>
            {ctaLabel}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="guide-bar">
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <div className="guide-steps">
          {vocab.stepNames.map((name, i) => {
            const idx = i + 1;
            return (
              <span key={name} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span className={`guide-step ${idx === step ? 'active' : ''}`}>
                  {['①', '②', '③', '④'][i]} {name}
                </span>
                {i < vocab.stepNames.length - 1 && <span className="guide-arrow">→</span>}
              </span>
            );
          })}
        </div>
        <a className="section-help" style={{ marginLeft: 'auto' }} onClick={onToggleCollapse}>
          收起 ✕
        </a>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 8 }}>
        <span className="guide-hint" style={{ flex: 1, fontSize: 13, color: 'var(--c-ink-soft)' }}>
          {hint}
        </span>
        <Button type="primary" size="small" disabled={ctaDisabled} onClick={onCta}>
          {ctaLabel}
        </Button>
      </div>
    </div>
  );
}
