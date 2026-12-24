/** Server speech (`/api/tts*`). Only the real backend has it: Mock and Demo mode never build one. */
import type { ApiError as ApiErrorEnvelope, TtsRequest, TtsStatus } from '../contract/types.gen';
import { ApiError } from './client';
import type { FetchLike } from './http-client';

export interface TtsClient {
  status(): Promise<TtsStatus>;
  /** A WAV file. Rejects on any failure, including an abort. */
  synthesize(request: TtsRequest, signal: AbortSignal): Promise<ArrayBuffer>;
}

export function createTtsClient(fetchImpl: FetchLike = (url, init) => fetch(url, init)): TtsClient {
  async function request(path: string, init?: RequestInit): Promise<Response> {
    const response = await fetchImpl(`/api/tts${path}`, init);
    if (!response.ok) {
      const error = ((await response.json().catch(() => null)) as ApiErrorEnvelope | null)?.error;
      throw new ApiError(
        response.status,
        error?.code ?? 'internal_error',
        error?.message ?? `Speech failed (HTTP ${response.status}).`,
      );
    }
    return response;
  }
  return {
    status: async () => (await (await request('/status')).json()) as TtsStatus,
    synthesize: async (body, signal) => {
      const response = await request('', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal,
      });
      return response.arrayBuffer();
    },
  };
}
