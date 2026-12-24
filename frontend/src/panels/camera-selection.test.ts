import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { buildSelection, DEFAULT_FORM, type CameraForm } from './camera-selection';

const fixture = (name: string) =>
  JSON.parse(
    readFileSync(resolve(__dirname, `../../../contract/fixtures/rest/camera-selection.${name}.json`), 'utf8'),
  );

const cases: [string, Partial<CameraForm>][] = [
  ['browser', { resolution: '960x540' }],
  ['device-index', { mode: 'device', deviceIndex: '0' }],
  ['device-key', { mode: 'device', deviceKey: 'c920-3f2a' }],
  ['url-http', { mode: 'url', url: 'http://192.168.0.12:4747/video' }],
  ['url-rtsp', { mode: 'url', url: 'rtsp://192.168.0.12:8554/live' }],
  ['file', { mode: 'file', path: 'data/recordings/rehearsal.mp4' }],
  ['test', { mode: 'test' }],
];

it.each(cases)('builds exactly the %s fixture body', (name, patch) => {
  expect(buildSelection({ ...DEFAULT_FORM, ...patch })).toEqual(fixture(name));
});

it('explains invalid input', () => {
  expect(buildSelection({ ...DEFAULT_FORM, mode: 'url', url: 'ftp://x' })).toMatch('URL');
  expect(buildSelection({ ...DEFAULT_FORM, mode: 'file', path: 'a.gif' })).toMatch('.mp4');
  expect(buildSelection({ ...DEFAULT_FORM, mode: 'device', deviceIndex: '99' })).toMatch('0 to 63');
});
