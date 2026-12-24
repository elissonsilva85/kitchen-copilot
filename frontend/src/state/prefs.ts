/** Client-only preferences (contract §2.3): kept in localStorage. */
export interface Prefs {
  /** Chosen voice URI per locale. */
  voices: Record<string, string>;
  /** `kokoro`: the backend's neural voice when it has one. */
  ttsEngine: 'kokoro' | 'browser';
  /** Chosen backend voice per locale. */
  localVoices: Record<string, string>;
  rate: number;
  volume: number;
  muted: boolean;
  theme: 'dark' | 'light';
  cameraDeviceId: string | null;
  showOccluders: boolean;
}

const KEY = 'kc.prefs.v1';
export const DEFAULT_PREFS: Prefs = {
  voices: {},
  ttsEngine: 'kokoro',
  localVoices: { 'pt-BR': 'pf_dora' },
  rate: 1.3,
  volume: 1,
  muted: false,
  theme: 'dark',
  cameraDeviceId: null,
  showOccluders: false,
};

export function loadPrefs(): Prefs {
  try {
    return { ...DEFAULT_PREFS, ...(JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Prefs>) };
  } catch {
    return DEFAULT_PREFS;
  }
}

export function savePrefs(prefs: Prefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    // Private browsing: preferences last for this tab only.
  }
}
