/**
 * The mock backend: REST routing + message envelopes around the MockEngine. Shared by the in-app
 * mock (level A) and frontend/mock-server (level B).
 */
import type {
  CameraSelection,
  CameraSelectionRequest,
  Hello,
  ServerMessage,
  Settings,
  SteakActionRequest,
  ZoneConfig,
} from '../contract/types.gen';
import settingsFixture from '../../../contract/fixtures/rest/settings.json';
import { validatePolygon } from '../roi/geometry';
import { AREAS } from './geometry';
import { ActionError, MockEngine, RECIPE, SESSION_ID, type EngineOutput } from './engine';
import type { Scenario, ZoneName } from './scenario';

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface Reply {
  status: number;
  body: unknown;
}

export type OutgoingMessage = {
  [T in ServerMessage['type']]: {
    type: T;
    payload: Extract<ServerMessage, { type: T }>['payload'];
  };
}[ServerMessage['type']];

const STORE_KEY = 'kc.mock.v1';
const CONNECT_MS = 500;

export function envelope(message: OutgoingMessage, seq: number, ts: number): ServerMessage {
  return { v: 1, seq, ts, ...message } as ServerMessage;
}

function mergePatch(target: unknown, patch: unknown): unknown {
  if (typeof patch !== 'object' || patch === null || Array.isArray(patch)) return patch;
  const out: Record<string, unknown> = { ...(target as Record<string, unknown>) };
  for (const [key, value] of Object.entries(patch)) {
    if (value === null) delete out[key];
    else out[key] = mergePatch(out[key], value);
  }
  return out;
}

export function defaultZones(cameraKey: string): ZoneConfig {
  return {
    camera_key: cameraKey,
    zones: RECIPE.zones.map((z) => {
      const a = AREAS[z.id as ZoneName];
      const [x2, y2] = [Math.round((a.x + a.w) * 100) / 100, Math.round((a.y + a.h) * 100) / 100];
      return {
        id: z.id,
        label: z.label,
        color: z.color,
        shape: {
          type: 'polygon' as const,
          points: [
            [a.x, a.y],
            [x2, a.y],
            [x2, y2],
            [a.x, y2],
          ] as [number, number][],
        },
      };
    }),
    reference_frame_id: null,
    updated_at: null,
  };
}

interface Persisted {
  settings?: Partial<Settings>;
  zones?: Record<string, ZoneConfig>;
}

export class MockBackend {
  readonly engine: MockEngine;
  private zones: Record<string, ZoneConfig>;
  private settings: Settings;
  private connectingFor = 0;
  private pending: OutgoingMessage[] = [];

  constructor(
    scenario: Scenario,
    private readonly store?: KeyValueStore,
  ) {
    const saved = JSON.parse(store?.getItem(STORE_KEY) ?? '{}') as Persisted;
    const fresh = structuredClone(settingsFixture) as Settings;
    fresh.audio.locale = 'en-US'; // the public demo is in English, whatever the app's default
    fresh.recipe_params[RECIPE.id] = { ...scenario.params };
    this.settings = mergePatch(fresh, saved.settings ?? {}) as Settings;
    this.zones = saved.zones ?? {};
    this.engine = new MockEngine(scenario, this.settings);
    this.engine.zonesCalibrated = this.zonesComplete();
  }

  hello(): OutgoingMessage {
    const payload: Hello = {
      protocol_version: '1.0',
      server_version: '0.1.0-mock',
      session_id: SESSION_ID,
      capabilities: {
        camera_modes: ['browser', 'device', 'url', 'file', 'test'],
        vision: 'sim',
        detector: 'mock',
        tts_engines: ['browser'],
      },
      locale: this.settings.audio.locale,
    };
    return { type: 'hello', payload };
  }

  state(): OutgoingMessage {
    return { type: 'state', payload: this.engine.state() };
  }

  status(): OutgoingMessage {
    const camera = this.settings.camera;
    return {
      type: 'status',
      payload: this.engine.systemStatus({
        mode: camera.mode,
        camera_key: camera.camera_key,
        source_label: this.sourceLabel(camera),
        ...(this.connectingFor > 0 ? { state: 'connecting' } : {}),
      }),
    };
  }

  /** Advance by virtual `ms`; returns audio/event messages and any scripted connection drop. */
  advance(ms: number): { messages: OutgoingMessage[]; dropSeconds: number | null } {
    this.connectingFor = Math.max(0, this.connectingFor - ms);
    return this.collect(this.engine.advance(ms));
  }

  /** Messages produced by REST calls since the last flush. */
  flush(): OutgoingMessage[] {
    return [...this.pending.splice(0), ...this.collect(this.engine.drain()).messages];
  }

  private collect(outputs: EngineOutput[]): { messages: OutgoingMessage[]; dropSeconds: number | null } {
    let dropSeconds: number | null = null;
    const messages: OutgoingMessage[] = [];
    for (const output of outputs) {
      if (output.type === 'drop') dropSeconds = output.seconds;
      else messages.push(output as OutgoingMessage);
    }
    return { messages, dropSeconds };
  }

  handle(method: string, url: string, body?: unknown): Reply {
    const { pathname, searchParams } = new URL(url, 'http://mock');
    const path = pathname.replace(/^\/api/, '');
    try {
      return this.route(method, path, searchParams, body);
    } catch (error) {
      if (error instanceof ActionError) return fail(error.status, error.code, error.message);
      throw error;
    }
  }

  private route(method: string, path: string, query: URLSearchParams, body: unknown): Reply {
    const session = () => ok(this.engine.state());
    const route = `${method} ${path}`;
    const action = /^POST \/session\/steaks\/([^/]+)\/actions$/.exec(route);
    if (action) {
      this.engine.act(decodeURIComponent(action[1]!), body as SteakActionRequest);
      return session();
    }
    if (method === 'GET' && path.startsWith('/recipes/')) {
      return path === `/recipes/${RECIPE.id}` ? ok(RECIPE) : fail(404, 'recipe_not_found', 'No such recipe.');
    }
    switch (route) {
      case 'GET /health':
        return ok({ status: 'ok', version: '0.1.0-mock', protocol_version: '1.0', vision: 'sim' });
      case 'GET /session':
        return session();
      case 'POST /session/start':
        this.engine.start();
        return session();
      case 'POST /session/pause':
        this.engine.pause();
        return session();
      case 'POST /session/resume':
        this.engine.resume();
        return session();
      case 'POST /session/stop':
        this.engine.stop();
        return session();
      case 'POST /session/reset':
        this.engine.reset();
        return session();
      case 'POST /session/undo':
        this.engine.undo();
        return session();
      case 'GET /recipes':
        return ok({
          recipes: [
            {
              id: RECIPE.id,
              version: RECIPE.version,
              name: RECIPE.name,
              description: RECIPE.description,
              zone_ids: RECIPE.zones.map((z) => z.id),
              step_count: RECIPE.steps.length,
              locales: RECIPE.locales,
            },
          ],
        });
      case 'GET /zones': {
        const key = query.get('camera_key') ?? this.zoneKey();
        return ok(this.zones[key] ?? defaultZones(key));
      }
      case 'PUT /zones':
        return this.putZones(body as ZoneConfig);
      case 'GET /settings':
        return ok(this.settings);
      case 'PATCH /settings':
        return this.patchSettings(body as Partial<Settings>);
      case 'GET /cameras':
        return ok({
          cameras: [],
          hint: 'No cameras visible to the server (WSL2?). Use Browser camera or a Stream URL.',
        });
      case 'GET /camera':
        return ok(this.cameraState());
      case 'PUT /camera':
        return this.putCamera(body as CameraSelectionRequest);
      case 'POST /audio/test':
        this.engine.testAudio((body as { locale: string | null }).locale);
        return { status: 204, body: null };
      default:
        return fail(404, 'not_found', `No route for ${route}.`);
    }
  }

  private putZones(config: ZoneConfig): Reply {
    if (this.engine.status === 'running' || this.engine.status === 'paused') {
      return fail(409, 'session_running', 'Stop the session before editing zones.');
    }
    const expected = RECIPE.zones.map((z) => z.id).sort();
    const got = (config?.zones ?? []).map((z) => z.id).sort();
    const bad = config?.zones?.some((z) => z.shape && validatePolygon(z.shape.points));
    if (JSON.stringify(expected) !== JSON.stringify(got) || bad) {
      return fail(422, 'zones_invalid', 'Zones do not match the recipe or a polygon is invalid.');
    }
    const saved: ZoneConfig = {
      ...config,
      updated_at: this.engine.now(),
      reference_frame_id: this.engine.state().frame?.frame_id ?? null,
    };
    this.zones[config.camera_key] = saved;
    this.engine.zonesCalibrated = this.zonesComplete();
    this.persist();
    return ok(saved);
  }

  private patchSettings(patch: Partial<Settings>): Reply {
    const unknown = Object.keys(patch ?? {}).filter((k) => !(k in this.settings) || k === 'camera');
    if (unknown.length) return fail(422, 'validation_error', `Cannot patch: ${unknown.join(', ')}.`);
    for (const [id, value] of Object.entries(patch.recipe_params?.[RECIPE.id] ?? {})) {
      const param = RECIPE.params.find((p) => p.id === id);
      if (!param || value! < param.min || value! > param.max) {
        return fail(422, 'validation_error', `${id} is out of range.`);
      }
    }
    Object.assign(this.settings, mergePatch(this.settings, patch));
    this.persist();
    return ok(this.settings);
  }

  private putCamera(request: CameraSelectionRequest): Reply {
    if (request.mode === 'url' && !/^(https?|rtsps?):\/\/./.test(request.url)) {
      return fail(422, 'source_invalid', 'Use an http(s) or rtsp(s) URL.');
    }
    if (request.mode === 'file' && !/\.(mp4|mov|mkv|webm|avi)$/i.test(request.path)) {
      return fail(422, 'source_invalid', 'Unsupported video file type.');
    }
    const defaults = structuredClone(settingsFixture.camera) as CameraSelection;
    this.settings.camera = { ...defaults, ...request } as CameraSelection;
    this.connectingFor = CONNECT_MS;
    return ok(this.cameraState());
  }

  private cameraState() {
    const status = (this.status() as Extract<OutgoingMessage, { type: 'status' }>).payload.camera;
    return { selection: this.settings.camera, zone_key: this.zoneKey(), status };
  }

  private zoneKey(): string {
    const { mode, camera_key, device_index } = this.settings.camera;
    if (mode === 'device') return camera_key ?? `device-${device_index}`;
    return mode === 'test' ? 'test' : `${mode}-mock`;
  }

  private sourceLabel(camera: CameraSelection): string {
    if (camera.url) return camera.url.replace(/\/\/[^/@]*@/, '//***@');
    return camera.path ?? (camera.mode === 'browser' ? 'Mock kitchen' : camera.mode);
  }

  private zonesComplete(): boolean {
    const config = this.zones[this.settings?.camera.mode === 'test' ? 'test' : 'browser-mock'];
    return !config || config.zones.every((z) => z.shape);
  }

  private persist(): void {
    const { audio, recipe_params } = this.settings;
    this.store?.setItem(STORE_KEY, JSON.stringify({ settings: { audio, recipe_params }, zones: this.zones }));
  }
}

const ok = (body: unknown): Reply => ({ status: 200, body });
const fail = (status: number, code: string, message: string): Reply => ({
  status,
  body: { error: { code, message, details: {} } },
});
