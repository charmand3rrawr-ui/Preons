import type { SnapConfig } from '@metamask/snaps-cli';

const config: SnapConfig = {
  input: './src/index.js',
  output: { path: './dist', filename: 'bundle.js' },
  server: { port: 8080 },
  polyfills: { buffer: false },
  stats: { buffer: false },
};

export default config;
