import { useStore } from '../state/store';
import type { Controller } from './controller';

export const SHORTCUTS: [string, string][] = [
  ['F', 'Mark the most urgent flip done'],
  ['M', 'Mark the most urgent move done'],
  ['U', 'Undo the last action'],
  ['Space', 'Mute / unmute'],
  ['C', 'Calibrate zones'],
  ['?', 'This help'],
  ['Esc', 'Close panels'],
];

const INTERACTIVE = 'input, select, textarea, button, summary, a, [role="button"]';

export function installShortcuts(controller: Controller, toggleHelp: () => void, closeAll: () => void) {
  const onKey = (event: KeyboardEvent) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    const target = event.target instanceof Element ? event.target : null;
    // Space activates a focused control, and typing in a field is not a shortcut.
    if (event.key === ' ' && target?.closest(INTERACTIVE)) return;
    if (target?.closest('input:not([type=radio]):not([type=checkbox]), select, textarea')) return;
    const { prefs, setPrefs } = useStore.getState();
    const key = event.key.toLowerCase();
    if (key === 'f') controller.markMostUrgent('flip');
    else if (key === 'm') controller.markMostUrgent('move');
    else if (key === 'u') void controller.undo();
    else if (key === 'c') useStore.setState({ calibrating: true });
    else if (key === ' ') {
      event.preventDefault();
      setPrefs({ muted: !prefs.muted });
    } else if (key === '?') toggleHelp();
    else if (key === 'escape') closeAll();
  };
  window.addEventListener('keydown', onKey);
  return () => window.removeEventListener('keydown', onKey);
}
