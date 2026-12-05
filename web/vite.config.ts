import { defineConfig } from 'vite';
import { resolve } from 'node:path';

export default defineConfig({
  root: resolve('web'),
  publicDir: resolve('demo-docs'),
  build: { outDir: resolve('dist/web'), emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8080' } },
});
