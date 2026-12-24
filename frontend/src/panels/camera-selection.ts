import type { CameraSelection, CameraSelectionRequest } from '../contract/types.gen';

export interface CameraForm {
  mode: CameraSelectionRequest['mode'];
  resolution: '960x540' | '1280x720' | '1920x1080';
  rotation: 0 | 90 | 180 | 270;
  mirror: boolean;
  deviceKey: string;
  deviceIndex: string;
  url: string;
  path: string;
  loop: boolean;
  realtime: boolean;
}

export const DEFAULT_FORM: CameraForm = {
  mode: 'browser',
  resolution: '1280x720',
  rotation: 0,
  mirror: false,
  deviceKey: '',
  deviceIndex: '0',
  url: '',
  path: '',
  loop: true,
  realtime: true,
};

/** Start the form from what the server is using, so "Apply" does not silently change sources. */
export function formFrom(camera: CameraSelection | undefined): CameraForm {
  if (!camera) return DEFAULT_FORM;
  const size = `${camera.width}x${camera.height}`;
  return {
    mode: camera.mode,
    resolution: size === '960x540' || size === '1920x1080' ? size : '1280x720',
    rotation: camera.rotation,
    mirror: camera.mirror,
    deviceKey: camera.camera_key ?? '',
    deviceIndex: String(camera.device_index ?? 0),
    url: camera.url ?? '',
    path: camera.path ?? '',
    loop: camera.loop,
    realtime: camera.realtime,
  };
}

/** Exactly the contract shape for the chosen mode, or a message explaining what is wrong. */
export function buildSelection(form: CameraForm): CameraSelectionRequest | string {
  const [width, height] = form.resolution.split('x').map(Number) as [number, number];
  const common = { rotation: form.rotation, mirror: form.mirror };
  switch (form.mode) {
    case 'browser':
      return { mode: 'browser', width, height, ...common };
    case 'device': {
      const size = { width, height, fps: 30, ...common };
      if (form.deviceKey) return { mode: 'device', camera_key: form.deviceKey, ...size };
      const index = Number(form.deviceIndex);
      if (!/^\d+$/.test(form.deviceIndex) || index > 63) return 'Enter a device index from 0 to 63.';
      return { mode: 'device', device_index: index, ...size };
    }
    case 'url':
      if (!/^(https?|rtsps?):\/\/\S+$/i.test(form.url) || form.url.length > 2048) {
        return 'Enter an http://, https://, rtsp:// or rtsps:// URL.';
      }
      return { mode: 'url', url: form.url, ...common };
    case 'file':
      if (!/\.(mp4|mov|mkv|webm|avi)$/i.test(form.path))
        return 'Enter a .mp4, .mov, .mkv, .webm or .avi path.';
      return { mode: 'file', path: form.path, loop: form.loop, realtime: form.realtime, ...common };
    case 'test':
      return { mode: 'test' };
  }
}
