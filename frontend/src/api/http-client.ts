import type { ApiError as ApiErrorEnvelope } from '../contract/types.gen';
import { ApiError, type ApiClient } from './client';

export type FetchLike = (url: string, init?: RequestInit) => Promise<Response>;

export function createHttpClient(fetchImpl: FetchLike = (url, init) => fetch(url, init)): ApiClient {
  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const init: RequestInit = { method };
    if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers = { 'Content-Type': 'application/json' };
    }
    let response: Response;
    try {
      response = await fetchImpl(`/api${path}`, init);
    } catch {
      throw new ApiError(0, 'network_error', 'Cannot reach the server.');
    }
    if (!response.ok) {
      const envelope = (await response.json().catch(() => null)) as ApiErrorEnvelope | null;
      const error = envelope?.error;
      throw new ApiError(
        response.status,
        error?.code ?? 'internal_error',
        error?.message ?? `Request failed (HTTP ${response.status}).`,
        error?.details,
      );
    }
    return (response.status === 204 ? undefined : await response.json()) as T;
  }

  const get = <T>(path: string) => request<T>('GET', path);
  const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body);

  return {
    health: () => get('/health'),
    getSession: () => get('/session'),
    startSession: (recipeId) => post('/session/start', { recipe_id: recipeId }),
    pauseSession: () => post('/session/pause'),
    resumeSession: () => post('/session/resume'),
    stopSession: () => post('/session/stop'),
    resetSession: () => post('/session/reset'),
    undo: () => post('/session/undo'),
    steakAction: (id, action) => post(`/session/steaks/${encodeURIComponent(id)}/actions`, action),
    getRecipes: () => get('/recipes'),
    getRecipe: (id) => get(`/recipes/${encodeURIComponent(id)}`),
    getZones: (key) => get(key ? `/zones?camera_key=${encodeURIComponent(key)}` : '/zones'),
    putZones: (config) => request('PUT', '/zones', config),
    getSettings: () => get('/settings'),
    patchSettings: (patch) => request('PATCH', '/settings', patch),
    getCameras: () => get('/cameras'),
    getCamera: () => get('/camera'),
    putCamera: (selection) => request('PUT', '/camera', selection),
    audioTest: (body) => post('/audio/test', body),
    frameUrl: () => `/api/frame.jpg?t=${Date.now()}`,
    streamUrl: () => `/api/stream.mjpg?t=${Date.now()}`,
  };
}
