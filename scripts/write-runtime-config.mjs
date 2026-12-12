import { mkdirSync, writeFileSync } from 'node:fs';

const apiBaseUrl = process.env.PUBLIC_API_URL ?? '';
const websocketBaseUrl = process.env.PUBLIC_WEBSOCKET_URL ?? '';
if ((apiBaseUrl && !apiBaseUrl.startsWith('https://')) ||
    (websocketBaseUrl && !websocketBaseUrl.startsWith('wss://'))) {
  throw new Error('Production public endpoints must use HTTPS and WSS');
}
mkdirSync('apps/web/public', { recursive: true });
writeFileSync(
  'apps/web/public/runtime-config.js',
  `window.__KVARTALNO_CONFIG__ = ${JSON.stringify({ apiBaseUrl, websocketBaseUrl })};\n`,
  'utf8',
);
