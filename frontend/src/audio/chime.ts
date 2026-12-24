let context: AudioContext | null = null;

export function unlockChime(): void {
  if (typeof AudioContext === 'undefined') return;
  context ??= new AudioContext();
  void context.resume();
}

/** Two-tone beep before urgent lines. */
export function chime(volume: number): void {
  if (!context || context.state !== 'running') return;
  [880, 1320].forEach((frequency, i) => {
    const start = context!.currentTime + i * 0.14;
    const oscillator = context!.createOscillator();
    const gain = context!.createGain();
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(0.25 * volume, start);
    gain.gain.exponentialRampToValueAtTime(0.001, start + 0.13);
    oscillator.connect(gain).connect(context!.destination);
    oscillator.start(start);
    oscillator.stop(start + 0.14);
  });
}
