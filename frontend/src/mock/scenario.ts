/** A scenario is data: where steaks start and what happens to them, in seconds after Start. */
export type ZoneName = 'prep' | 'sear' | 'baste';

export type ScriptEvent = { at: number } & (
  | { op: 'move'; steak: number; zone: ZoneName }
  | { op: 'add'; zone: ZoneName }
  | { op: 'flip'; steak: number }
  | { op: 'occlude'; steak: number; seconds: number }
  | { op: 'lose'; steak: number; seconds: number }
  | { op: 'new_track'; steak: number }
  | { op: 'camera'; on: boolean }
  | { op: 'degraded'; on: boolean }
  | { op: 'drop'; seconds: number }
);

export interface Scenario {
  id: string;
  title: string;
  /** Initial timer settings (shorter than real cooking, so demos move). */
  params: { sear_per_side_s: number; baste_s: number };
  initial: ZoneName[];
  script: ScriptEvent[];
  /** A virtual cook who performs due actions after this delay. Omit to leave them to you. */
  autoCookAfterS?: number;
  /** How long `events` take to play out, for tests and the DevPanel seek bar. */
  durationS: number;
}
