import type { Scenario } from '../scenario';

const base = { params: { sear_per_side_s: 40, baste_s: 20 }, durationS: 150 };

export const SCENARIOS: Record<string, Scenario> = {
  'two-steaks': {
    ...base,
    id: 'two-steaks',
    title: 'Two steaks, start to finish',
    initial: ['prep', 'prep'],
    script: [
      { at: 3, op: 'move', steak: 1, zone: 'sear' },
      { at: 15, op: 'move', steak: 2, zone: 'sear' },
    ],
    autoCookAfterS: 4,
  },
  'occlusion-flip': {
    ...base,
    id: 'occlusion-flip',
    title: 'Hand covers a steak, then flips it',
    initial: ['sear', 'sear'],
    script: [
      { at: 8, op: 'occlude', steak: 1, seconds: 12 },
      { at: 44, op: 'flip', steak: 1 },
      { at: 50, op: 'flip', steak: 2 },
    ],
  },
  'id-switch': {
    ...base,
    id: 'id-switch',
    title: 'Tracker changes IDs',
    initial: ['sear', 'sear'],
    script: [
      { at: 5, op: 'lose', steak: 1, seconds: 8 },
      { at: 13, op: 'new_track', steak: 1 },
      { at: 20, op: 'new_track', steak: 2 },
    ],
    autoCookAfterS: 4,
  },
  'flip-due-overdue': {
    ...base,
    id: 'flip-due-overdue',
    title: 'Flip is due and nobody flips',
    params: { sear_per_side_s: 30, baste_s: 20 },
    initial: ['sear'],
    script: [],
    durationS: 90,
  },
  'three-steaks': {
    ...base,
    id: 'three-steaks',
    title: 'Three steaks, one added late',
    initial: ['prep', 'prep'],
    script: [
      { at: 2, op: 'move', steak: 1, zone: 'sear' },
      { at: 10, op: 'move', steak: 2, zone: 'sear' },
      { at: 18, op: 'add', zone: 'prep' },
      { at: 24, op: 'move', steak: 3, zone: 'sear' },
    ],
    autoCookAfterS: 4,
    durationS: 180,
  },
  'camera-loss': {
    ...base,
    id: 'camera-loss',
    title: 'Camera drops out and returns',
    initial: ['sear', 'sear'],
    script: [
      { at: 10, op: 'camera', on: false },
      { at: 22, op: 'camera', on: true },
    ],
    autoCookAfterS: 4,
  },
  reconnect: {
    ...base,
    id: 'reconnect',
    title: 'WebSocket drops and reconnects',
    initial: ['sear'],
    script: [{ at: 20, op: 'drop', seconds: 3 }],
    autoCookAfterS: 4,
  },
  'degraded-scene': {
    ...base,
    id: 'degraded-scene',
    title: 'Blurry, dark scene',
    initial: ['sear', 'prep'],
    script: [
      { at: 8, op: 'degraded', on: true },
      { at: 20, op: 'degraded', on: false },
    ],
    autoCookAfterS: 4,
  },
};
