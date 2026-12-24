import type {
  ApiErrorBody,
  AudioTestRequest,
  CameraList,
  CameraSelectionRequest,
  CameraState,
  Health,
  Recipe,
  RecipeList,
  SessionState,
  Settings,
  SteakActionRequest,
  ZoneConfig,
} from '../contract/types.gen';

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: ApiErrorBody['details'] = {},
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/** RFC 7386 merge patch of Settings. */
export type DeepPartial<T> = {
  [K in keyof T]?: T[K] extends unknown[] ? T[K] : T[K] extends object ? DeepPartial<T[K]> : T[K];
};

export interface ApiClient {
  health(): Promise<Health>;
  getSession(): Promise<SessionState>;
  startSession(recipeId: string | null): Promise<SessionState>;
  pauseSession(): Promise<SessionState>;
  resumeSession(): Promise<SessionState>;
  stopSession(): Promise<SessionState>;
  resetSession(): Promise<SessionState>;
  undo(): Promise<SessionState>;
  steakAction(steakId: string, action: SteakActionRequest): Promise<SessionState>;
  getRecipes(): Promise<RecipeList>;
  getRecipe(id: string): Promise<Recipe>;
  getZones(cameraKey?: string): Promise<ZoneConfig>;
  putZones(config: ZoneConfig): Promise<ZoneConfig>;
  getSettings(): Promise<Settings>;
  patchSettings(patch: DeepPartial<Settings>): Promise<Settings>;
  getCameras(): Promise<CameraList>;
  getCamera(): Promise<CameraState>;
  putCamera(selection: CameraSelectionRequest): Promise<CameraState>;
  audioTest(request: AudioTestRequest): Promise<void>;
  frameUrl(): string;
  streamUrl(): string;
}
