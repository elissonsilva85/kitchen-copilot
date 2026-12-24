import { create } from 'zustand';
import type {
  AudioEvent,
  CameraSelection,
  DomainEvent,
  Hello,
  Recipe,
  ServerMessage,
  SessionState,
  Settings,
  SystemStatus,
  TtsStatus,
  ZoneConfig,
} from '../contract/types.gen';
import type { ConnectionStatus } from '../transport/types';
import { loadPrefs, savePrefs, type Prefs } from './prefs';

export const PROTOCOL_MAJOR = 1;
const CAPTION_LIMIT = 20;
const TRANSITIONS = new Set([
  'step_completed',
  'flip_detected',
  'steak_dismissed',
  'steak_removed',
  'labels_swapped',
]);

export interface Toast {
  id: number;
  text: string;
  tone: 'error' | 'info';
}

export interface Caption {
  id: string;
  text: string;
  locale: string;
  at: number;
}

export interface Store {
  connection: ConnectionStatus;
  hello: Hello | null;
  session: SessionState | null;
  status: SystemStatus | null;
  /** The backend's speech engine; `null` before it answered, and always in Mock Mode. */
  tts: TtsStatus | null;
  settings: Settings | null;
  /** The source in use. `settings.camera` is only the saved one (the simulator uses its own). */
  camera: CameraSelection | null;
  recipe: Recipe | null;
  zones: ZoneConfig | null;
  captions: Caption[];
  events: DomainEvent[];
  /** The latest undoable transition (`at` is client time). */
  transition: { text: string; at: number } | null;
  toasts: Toast[];
  prefs: Prefs;
  selectedSteak: string | null;
  calibrating: boolean;
  voiceUnlocked: boolean;
  applyMessage: (message: ServerMessage) => void;
  addCaption: (event: AudioEvent) => void;
  toast: (text: string, tone?: Toast['tone']) => void;
  dismissToast: (id: number) => void;
  setPrefs: (patch: Partial<Prefs>) => void;
}

let toastId = 0;
/** A state that beat `hello` is held until hello arrives. */
let early: SessionState | null = null;

export const useStore = create<Store>()((set, get) => ({
  connection: 'connecting',
  hello: null,
  session: null,
  status: null,
  tts: null,
  settings: null,
  camera: null,
  recipe: null,
  zones: null,
  captions: [],
  events: [],
  transition: null,
  toasts: [],
  prefs: loadPrefs(),
  selectedSteak: null,
  calibrating: false,
  voiceUnlocked: false,

  applyMessage: (message) => {
    switch (message.type) {
      case 'hello':
        set({ hello: message.payload, ...(early ? { session: early } : {}) });
        early = null;
        break;
      case 'state':
        if (get().hello) set({ session: message.payload });
        else early = message.payload;
        break;
      case 'status':
        set({ status: message.payload });
        break;
      case 'event': {
        const event = message.payload;
        set((s) => ({
          events: [event, ...s.events].slice(0, 50),
          transition: TRANSITIONS.has(event.kind)
            ? { text: event.text, at: Date.now() }
            : event.kind === 'undo'
              ? null
              : s.transition,
        }));
        break;
      }
      case 'error':
        get().toast(message.payload.message, 'error');
        break;
    }
  },
  addCaption: (event) =>
    set((s) => ({
      captions: [
        { id: event.id, text: event.text, locale: event.locale, at: event.created_at },
        ...s.captions,
      ].slice(0, CAPTION_LIMIT),
    })),
  toast: (text, tone = 'error') => {
    if (get().toasts.some((t) => t.text === text)) return;
    const id = ++toastId;
    set((s) => ({ toasts: [...s.toasts, { id, text, tone }].slice(-3) }));
    setTimeout(() => get().dismissToast(id), 6000);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  setPrefs: (patch) =>
    set((s) => {
      const prefs = { ...s.prefs, ...patch };
      savePrefs(prefs);
      return { prefs };
    }),
}));
