/** Wires transport, API client, store and audio together, and exposes the user actions. */
import type {
  CameraSelectionRequest,
  SessionState,
  Settings,
  SteakActionRequest,
  ZoneConfig,
} from '../contract/types.gen';
import { ApiError, type ApiClient, type DeepPartial } from '../api/client';
import { AudioQueue } from '../audio/audio-queue';
import { chime, unlockChime } from '../audio/chime';
import type { SpeechEngine } from '../audio/speech-engine';
import type { MockDriver } from '../mock/driver';
import { observeServerTs, offsetEstimator, serverNow } from '../state/clock';
import { pendingSteaks } from '../state/selectors';
import { PROTOCOL_MAJOR, useStore } from '../state/store';
import type { RealtimeTransport } from '../transport/types';

export interface ControllerDeps {
  transport: RealtimeTransport;
  api: ApiClient;
  engine: SpeechEngine;
  mock: MockDriver | null;
  validate?: (message: unknown) => string | null;
}

export type Controller = ReturnType<typeof createController>;

export function createController(deps: ControllerDeps) {
  const { transport, api, engine } = deps;
  const store = useStore;
  const queue = new AudioQueue({
    engine,
    now: serverNow,
    chime,
    onCaption: (event) => store.getState().addCaption(event),
    prefs: (locale) => {
      const { voices, rate, volume, muted } = store.getState().prefs;
      return { voiceURI: voices[locale] ?? null, rate, volume, muted };
    },
  });

  const report = (error: unknown) => {
    store.getState().toast(error instanceof ApiError ? error.message : 'Something went wrong.', 'error');
    if (!(error instanceof ApiError)) console.error(error);
  };
  /** Run a request; on failure show it and return null. */
  async function run<T>(request: () => Promise<T>): Promise<T | null> {
    try {
      return await request();
    } catch (error) {
      report(error);
      return null;
    }
  }
  const apply = (session: SessionState | null) => {
    if (session) store.setState({ session });
    return session !== null;
  };
  const sessionRequest = async (request: () => Promise<SessionState>) => apply(await run(request));

  async function loadSetup() {
    const settings = await run(() => api.getSettings());
    if (!settings) return;
    store.setState({ settings });
    // The camera goes last: it starts the browser upload, which reloads the zones for its own key.
    const [recipe, zones, camera] = await Promise.all([
      run(() => api.getRecipe(settings.recipe_id)),
      run(() => api.getZones()),
      run(() => api.getCamera()),
    ]);
    store.setState({ recipe, zones, camera: camera?.selection ?? null });
  }

  async function reloadZones() {
    const zones = await run(() => api.getZones());
    if (zones) store.setState({ zones });
  }

  function start() {
    const offs = [
      deps.mock?.onRestart(() => {
        queue.reset();
        store.setState({ captions: [], transition: null });
      }) ?? (() => {}),
      transport.onStatus((connection) => {
        store.setState({ connection });
        if (connection === 'open') void loadSetup();
        // A new connection restarts the handshake (and possibly the server's clock).
        if (connection === 'reconnecting') {
          store.setState({ hello: null });
          offsetEstimator.reset();
        }
      }),
      transport.onGap(() => void sessionRequest(() => api.getSession())),
      transport.onMessage((message) => {
        const violation = deps.validate?.(message);
        if (violation) {
          console.error('Contract violation', violation, message);
          store.getState().toast(`Contract violation in "${message.type}": ${violation}`);
        }
        observeServerTs(message.ts);
        store.getState().applyMessage(message);
        const major = Number.parseInt(store.getState().hello?.protocol_version ?? '1', 10);
        if (message.type === 'audio' && major === PROTOCOL_MAJOR) queue.push(message.payload);
      }),
    ];
    transport.connect();
    return () => {
      offs.forEach((off) => off());
      transport.close();
      queue.clear();
    };
  }

  function unlockVoice() {
    engine.unlock();
    unlockChime();
    store.setState({ voiceUnlocked: true });
  }

  const steakAction = (id: string, action: SteakActionRequest) =>
    sessionRequest(() => api.steakAction(id, action));

  /** One tap for every steak waiting on the same action, in order. */
  async function markAll(kind: 'flip' | 'move' | 'remove', ids: string[]) {
    for (const id of ids) {
      const steak = store.getState().session?.steaks.find((s) => s.id === id);
      const pending = steak?.pending_action;
      if (pending?.kind !== kind) continue;
      const action: SteakActionRequest =
        kind === 'flip'
          ? { action: 'mark_flipped' }
          : kind === 'remove'
            ? { action: 'skip_step' } // confirms the pending "remove" (contract §2.3 #9)
            : { action: 'mark_moved', to_zone_id: pending.to_zone_id! };
      if (!(await steakAction(id, action))) break;
    }
  }

  return {
    api,
    engine,
    mock: deps.mock,
    queue,
    start,
    loadSetup,
    reloadZones,
    unlockVoice,
    startCooking: () => {
      unlockVoice();
      return sessionRequest(() => api.startSession(null));
    },
    pause: () => sessionRequest(() => api.pauseSession()),
    resume: () => sessionRequest(() => api.resumeSession()),
    stop: () => sessionRequest(() => api.stopSession()),
    reset: async () => {
      const ok = await sessionRequest(() => api.resetSession());
      if (ok) store.setState({ transition: null, captions: [] });
    },
    undo: async () => {
      if (await sessionRequest(() => api.undo())) store.setState({ transition: null });
    },
    steakAction,
    markAll,
    markMostUrgent: (kind: 'flip' | 'move') => {
      const first = pendingSteaks(store.getState().session, kind)[0];
      if (first) void markAll(kind, [first.id]);
    },
    patchSettings: async (patch: DeepPartial<Settings>) => {
      const settings = await run(() => api.patchSettings(patch));
      if (settings) store.setState({ settings });
      return settings !== null;
    },
    saveZones: async (config: ZoneConfig) => {
      try {
        store.setState({ zones: await api.putZones(config) });
        return null;
      } catch (error) {
        if (error instanceof ApiError && error.code === 'session_running') {
          return 'Stop the session to edit zones.';
        }
        return error instanceof Error ? error.message : 'Could not save the zones.';
      }
    },
    applyCamera: async (selection: CameraSelectionRequest) => {
      const camera = await run(() => api.putCamera(selection));
      if (camera) await loadSetup();
      return camera;
    },
    testVoice: async (locale: string) => {
      unlockVoice();
      try {
        await api.audioTest({ locale });
      } catch {
        // Offline: still let the user hear the chosen voice.
        const { voices, rate, volume } = store.getState().prefs;
        const text = locale === 'pt-BR' ? 'Este é um teste de voz.' : 'This is a voice test.';
        await engine.speak(text, { lang: locale, voiceURI: voices[locale] ?? null, rate, volume });
      }
    },
  };
}
