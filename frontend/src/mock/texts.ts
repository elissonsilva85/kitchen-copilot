/** Spoken lines of the mock backend. The real strings are rendered by the Python backend. */
type Params = { steaks?: string; steak?: string; zone?: string; step?: string; count?: number };

const EN = {
  session_started: () => 'Session started.',
  zones_missing: () => 'Zones are not calibrated yet.',
  steaks_seen: (p: Params) => `I see ${p.count} ${p.count === 1 ? 'steak' : 'steaks'} ready.`,
  step_started: (p: Params) => `${p.steak}: ${p.step}.`,
  pre_alert: (p: Params) => `Get ready for ${p.steaks}.`,
  flip_now: (p: Params) => `Flip ${p.steaks} now.`,
  flipped: (p: Params) => `${p.steak} flipped.`,
  move_now: (p: Params) => `Move ${p.steaks} to ${p.zone} now.`,
  moved: (p: Params) => `${p.steak} moved.`,
  done: (p: Params) => `${p.steak} is done.`,
  reminder: (p: Params) => `${p.steaks} is still waiting for you.`,
  lost: (p: Params) => `I lost sight of ${p.steak}.`,
  found: (p: Params) => `Found ${p.steak} again.`,
  unexpected_zone: (p: Params) => `${p.steak} is in an unexpected zone.`,
  camera_lost: () => 'Camera signal lost.',
  camera_restored: () => 'Camera is back.',
  scene_degraded: () => 'I cannot see the kitchen clearly.',
  test: () => 'This is a voice test.',
};

export type AudioKey = keyof typeof EN;

const PT: Record<AudioKey, (p: Params) => string> = {
  session_started: () => 'Sessão iniciada.',
  zones_missing: () => 'As zonas ainda não foram calibradas.',
  steaks_seen: (p) => `Vejo ${p.count} ${p.count === 1 ? 'bife pronto' : 'bifes prontos'}.`,
  step_started: (p) => `${p.steak}: ${p.step}.`,
  pre_alert: (p) => `Prepare-se: ${p.steaks}.`,
  flip_now: (p) => `Vire o ${p.steaks} agora.`,
  flipped: (p) => `${p.steak} virado.`,
  move_now: (p) => `Mova o ${p.steaks} para ${p.zone} agora.`,
  moved: (p) => `${p.steak} movido.`,
  done: (p) => `${p.steak} está pronto.`,
  reminder: (p) => `${p.steaks} ainda está esperando.`,
  lost: (p) => `Perdi o ${p.steak} de vista.`,
  found: (p) => `Encontrei o ${p.steak}.`,
  unexpected_zone: (p) => `${p.steak} está numa zona inesperada.`,
  camera_lost: () => 'Sinal da câmera perdido.',
  camera_restored: () => 'A câmera voltou.',
  scene_degraded: () => 'Não consigo ver a cozinha com clareza.',
  test: () => 'Este é um teste de voz.',
};

export function renderText(key: AudioKey, locale: string, params: Params): { text: string; locale: string } {
  const pt = locale === 'pt-BR';
  return { text: (pt ? PT : EN)[key](params), locale: pt ? 'pt-BR' : 'en-US' };
}

export function steakNames(numbers: number[], locale: string): string {
  const noun = locale === 'pt-BR' ? 'Bife' : 'Steak';
  const and = locale === 'pt-BR' ? ' e ' : ' and ';
  const [first, ...rest] = numbers;
  return [`${noun} #${first}`, ...rest.map((n) => `#${n}`)].join(and);
}
