interface PublicDeploymentConfig {
  readonly apiBaseUrl?: string;
  readonly websocketBaseUrl?: string;
}

declare global {
  interface Window { __KVARTALNO_CONFIG__?: PublicDeploymentConfig; }
}

function trimSlash(value: string): string { return value.replace(/\/$/, ''); }

export function apiUrl(path: string): string {
  const base = window.__KVARTALNO_CONFIG__?.apiBaseUrl;
  return base ? `${trimSlash(base)}${path}` : path;
}

export function websocketUrl(path: string): string {
  const base = window.__KVARTALNO_CONFIG__?.websocketBaseUrl;
  if (base) return `${trimSlash(base)}${path}`;
  return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${path}`;
}

export {};
