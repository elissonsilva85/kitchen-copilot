import { useCallback, useRef, useState } from 'react';
import { useController } from '../app/context';
import { OverlayCanvas } from '../overlay/OverlayCanvas';
import { RoiEditor } from '../roi/RoiEditor';
import { useStore } from '../state/store';
import { BrowserCameraView } from './BrowserCameraView';
import { MjpegView } from './MjpegView';
import { MockVideoView } from './MockVideoView';
import { useContentRect, type Size } from './useContentRect';

export function VideoStage({ cameraApplied }: { cameraApplied: boolean }) {
  const { mock } = useController();
  const container = useRef<HTMLDivElement>(null);
  const mode = useStore((s) => s.settings?.camera.mode);
  const calibrating = useStore((s) => s.calibrating);
  // The in-app mock draws its own kitchen until you explicitly pick a browser camera.
  const source = mock
    ? mode === 'browser' && cameraApplied
      ? 'browser'
      : 'mock'
    : mode === undefined
      ? null
      : mode === 'browser'
        ? 'browser'
        : 'mjpeg';
  const [measured, setMeasured] = useState<{ source: string; size: Size } | null>(null);
  const onSize = useCallback((size: Size) => setMeasured({ source: source ?? '', size }), [source]);
  const rect = useContentRect(container, measured?.source === source ? measured.size : null);

  return (
    <div ref={container} className="relative h-full min-h-[280px] w-full overflow-hidden bg-black">
      {source === 'mock' && <MockVideoView onSize={onSize} />}
      {source === 'browser' && <BrowserCameraView upload={!mock} onSize={onSize} />}
      {source === 'mjpeg' && <MjpegView onSize={onSize} />}
      {rect && <OverlayCanvas rect={rect} />}
      {calibrating && <RoiEditor rect={rect} />}
    </div>
  );
}
