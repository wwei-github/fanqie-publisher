import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base: './' 是必须的：构建产物由 pywebview 的内置服务器托管，
// 资源用相对路径引用才能在 /dist/ 下正常加载，换成绝对的 '/' 会 404。
export default defineConfig({
  plugins: [react()],
  base: './',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // 单文件体积不是这里的目标（桌面应用，本地加载），但别产出离谱的大包。
    chunkSizeWarningLimit: 1500,
  },
  server: {
    port: 5173,
    strictPort: true,
  },
});
