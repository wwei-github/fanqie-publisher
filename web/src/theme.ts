// 视觉规范：稿纸与番茄（Manuscript & Tomato）
//
// 颜色取自 Tk 版 fanqie_gui.py 的 CLR_* 常量，一个字面量都别在组件里重写。
// 番茄红 = 品牌与主行动；排期橙 = 一切与「时间/连载节奏」有关的元素。
// 单一暖白底 + 发丝描边卡片，靠描边分区而不是色块。

export const C = {
  base: '#FCFBF9',       // 全局暖白底
  field: '#FFFFFF',      // 输入框 / 文本面板
  ink: '#241F1A',        // 主文字
  inkSoft: '#6E675D',    // 次要文字 / 说明
  hairline: '#E2DBCF',   // 发丝分隔线 / 卡片描边
  tomato: '#D8402B',     // 番茄红
  tomatoDark: '#B02E1D', // 按下 / 链接
  sched: '#E5822A',      // 排期橙
  schedText: '#C44E00',  // 排期橙正文变体（经 WCAG AA 校验）
  btnBg: '#F0ECE4',
  ok: '#2E7D46',
  warn: '#C0392B',
};

export const FONT_STACK =
  '"PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", '
  + '"Source Han Sans SC", system-ui, -apple-system, sans-serif';

export const MONO_STACK =
  '"SF Mono", "Cascadia Mono", Consolas, "Liberation Mono", monospace';
