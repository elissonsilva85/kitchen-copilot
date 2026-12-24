/** Relative WS URL: proxied to the backend by Vite in dev, same-origin in production. */
export function wsUrl(path = '/ws'): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}${path}`;
}
