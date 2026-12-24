/** Keep the screen on while cooking; re-acquire when the tab becomes visible again. */
export function installWakeLock(): () => void {
  let lock: WakeLockSentinel | null = null;
  let disposed = false;
  const acquire = async () => {
    if (document.hidden || !navigator.wakeLock) return;
    try {
      lock = await navigator.wakeLock.request('screen');
      if (disposed) await lock.release();
    } catch {
      // Denied (battery saver): nothing to do.
    }
  };
  const onVisibility = () => void acquire();
  document.addEventListener('visibilitychange', onVisibility);
  void acquire();
  return () => {
    disposed = true;
    document.removeEventListener('visibilitychange', onVisibility);
    void lock?.release();
  };
}
