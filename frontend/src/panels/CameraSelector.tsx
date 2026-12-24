import { useEffect, useState } from 'react';
import type { CameraList } from '../contract/types.gen';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import { buildSelection, formFrom, type CameraForm } from './camera-selection';

const MODES = {
  browser: 'Browser camera',
  device: 'Device (server)',
  url: 'Stream URL',
  file: 'Video file',
  test: 'Test pattern',
};

export function CameraSelector({ onApplied }: { onApplied: () => void }) {
  const { api, applyCamera } = useController();
  const cameraStatus = useStore((s) => s.status?.camera);
  const deviceId = useStore((s) => s.prefs.cameraDeviceId);
  const setPrefs = useStore((s) => s.setPrefs);
  const [form, setForm] = useState<CameraForm>(() => formFrom(useStore.getState().camera ?? undefined));
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [server, setServer] = useState<CameraList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<CameraForm>) => {
    setError(null);
    setForm((f) => ({ ...f, ...patch }));
  };

  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!media?.enumerateDevices) return;
    const list = () =>
      void media.enumerateDevices().then((all) => setDevices(all.filter((d) => d.kind === 'videoinput')));
    list();
    media.addEventListener?.('devicechange', list);
    return () => media.removeEventListener?.('devicechange', list);
  }, []);
  useEffect(() => {
    if (form.mode === 'device') void api.getCameras().then(setServer, () => setServer(null));
  }, [form.mode, api]);

  const apply = async () => {
    const selection = buildSelection(form);
    if (typeof selection === 'string') return setError(selection);
    if (await applyCamera(selection)) onApplied();
  };

  return (
    <section aria-label="Camera" className="flex flex-col gap-3">
      <fieldset className="flex flex-wrap gap-2">
        <legend className="font-bold">Source</legend>
        {(Object.keys(MODES) as CameraForm['mode'][]).map((mode) => (
          <label key={mode} className="btn">
            <input
              type="radio"
              name="camera-mode"
              checked={form.mode === mode}
              onChange={() => set({ mode })}
            />
            {MODES[mode]}
          </label>
        ))}
      </fieldset>

      {form.mode === 'browser' && (
        <label className="field">
          Camera
          <select
            value={deviceId ?? ''}
            onChange={(e) => setPrefs({ cameraDeviceId: e.target.value || null })}
          >
            <option value="">Default camera</option>
            {devices.map((d, i) => (
              <option key={d.deviceId || i} value={d.deviceId}>
                {d.label || `Camera ${i + 1} (allow access to see its name)`}
              </option>
            ))}
          </select>
        </label>
      )}
      {form.mode === 'device' && (
        <>
          <label className="field">
            Server camera
            <select value={form.deviceKey} onChange={(e) => set({ deviceKey: e.target.value })}>
              <option value="">By index</option>
              {server?.cameras.map((c) => (
                <option key={c.camera_key} value={c.camera_key}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          {!form.deviceKey && (
            <label className="field">
              Device index
              <input
                inputMode="numeric"
                value={form.deviceIndex}
                onChange={(e) => set({ deviceIndex: e.target.value })}
              />
            </label>
          )}
          {server?.hint && <p className="text-warn">{server.hint}</p>}
        </>
      )}
      {form.mode === 'url' && (
        <>
          <label className="field">
            Stream URL
            <input
              type="url"
              value={form.url}
              placeholder="http://<phone-ip>:4747/video"
              onChange={(e) => set({ url: e.target.value })}
            />
          </label>
          <p className="text-muted">
            DroidCam: http://&lt;phone-ip&gt;:4747/video · IP Webcam: http://&lt;phone-ip&gt;:8080/video
          </p>
        </>
      )}
      {form.mode === 'file' && (
        <>
          <label className="field">
            File path
            <input
              value={form.path}
              placeholder="data/recordings/rehearsal.mp4"
              onChange={(e) => set({ path: e.target.value })}
            />
          </label>
          <label className="btn">
            <input type="checkbox" checked={form.loop} onChange={(e) => set({ loop: e.target.checked })} />{' '}
            Loop
          </label>
          <label className="btn">
            <input
              type="checkbox"
              checked={form.realtime}
              onChange={(e) => set({ realtime: e.target.checked })}
            />{' '}
            Realtime
          </label>
        </>
      )}
      {(form.mode === 'browser' || form.mode === 'device') && (
        <label className="field">
          Resolution
          <select
            value={form.resolution}
            onChange={(e) => set({ resolution: e.target.value as CameraForm['resolution'] })}
          >
            <option value="960x540">540p</option>
            <option value="1280x720">720p</option>
            <option value="1920x1080">1080p</option>
          </select>
        </label>
      )}
      {form.mode !== 'test' && (
        <>
          <label className="field">
            Rotation
            <select
              value={form.rotation}
              onChange={(e) => set({ rotation: Number(e.target.value) as CameraForm['rotation'] })}
            >
              {[0, 90, 180, 270].map((r) => (
                <option key={r} value={r}>
                  {r}°
                </option>
              ))}
            </select>
          </label>
          <label className="btn">
            <input
              type="checkbox"
              checked={form.mirror}
              onChange={(e) => set({ mirror: e.target.checked })}
            />{' '}
            Mirror
          </label>
        </>
      )}
      <button className="btn btn-primary" onClick={() => void apply()}>
        Apply camera
      </button>
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      {cameraStatus && (
        <p role="status">
          {cameraStatus.state === 'live' ? '● ' : ''}
          {cameraStatus.state.replace('_', ' ')} {cameraStatus.error}
        </p>
      )}
    </section>
  );
}
