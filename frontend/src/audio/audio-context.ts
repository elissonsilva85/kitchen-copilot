/** The one AudioContext of the page, for the chime and for server speech. */
let context: AudioContext | null = null;

/** Call from a user gesture: browsers keep audio suspended until then. */
export function unlockAudio(): void {
  if (typeof AudioContext === 'undefined') return;
  context ??= new AudioContext();
  void context.resume();
}

/** `null` while audio is locked or unsupported. */
export function audioContext(): AudioContext | null {
  return context?.state === 'running' ? context : null;
}
