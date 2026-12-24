import { useCallback, useEffect, useRef, useState } from 'react';
import { useController } from '../app/context';
import { useStore } from '../state/store';
import { deviceHash, FrameUploader, scaledSize, type CapturedFrame } from './frame-uploader';
import { orientedSize, orientedStyle } from './orientation';
import type { Size } from './useContentRect';

function cameraProblem(error: unknown): string {
  const name = error instanceof DOMException ? error.name : '';
  if (name === 'NotAllowedError') return 'Allow camera access in the browser, then press Retry.';
  if (name === 'NotFoundError') return 'No camera found. Plug one in or pick a Stream URL.';
  return 'Could not open the camera.';
}

async function grab(video: HTMLVideoElement): Promise<CapturedFrame | null> {
  if (!video.videoWidth || video.paused) return null;
  const { width, height } = scaledSize(video.videoWidth, video.videoHeight);
  const canvas = new OffscreenCanvas(width, height);
  canvas.getContext('2d')!.drawImage(video, 0, 0, width, height);
  const blob = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.8 });
  return { jpeg: await blob.arrayBuffer(), width, height };
}

interface Props {
  /** Send frames to /ws/ingest (not in the in-app mock). */
  upload: boolean;
  onSize: (size: Size) => void;
}

export function BrowserCameraView({ upload, onSize }: Props) {
  const { reloadZones } = useController();
  const videoRef = useRef<HTMLVideoElement>(null);
  const deviceId = useStore((s) => s.prefs.cameraDeviceId);
  // The server rotates and mirrors the uploaded frames, and boxes and zones refer to the result:
  // show the local picture the same way.
  const rotation = useStore((s) => s.camera?.rotation ?? 0);
  const mirror = useStore((s) => s.camera?.mirror ?? false);
  const [problem, setProblem] = useState<string | null>(null);
  const [uploadProblem, setUploadProblem] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let disposed = false;
    let stream: MediaStream | null = null;
    let uploader: FrameUploader | null = null;
    async function open() {
      if (!navigator.mediaDevices?.getUserMedia) {
        setProblem('Camera requires HTTPS or localhost.');
        return;
      }
      try {
        const opened = await navigator.mediaDevices.getUserMedia({
          video: {
            ...(deviceId ? { deviceId: { ideal: deviceId } } : {}),
            width: { ideal: 1280 },
            height: { ideal: 720 },
            frameRate: { ideal: 30 },
          },
          audio: false,
        });
        if (disposed) {
          opened.getTracks().forEach((t) => t.stop());
          return;
        }
        stream = opened;
        setProblem(null);
        const video = videoRef.current!;
        video.srcObject = stream;
        await video.play().catch(() => {});
        if (!upload || disposed) return;
        const id = stream.getVideoTracks()[0]?.getSettings().deviceId ?? '';
        const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
        uploader = new FrameUploader({
          url: `${scheme}://${window.location.host}/ws/ingest?device_hash=${deviceHash(id)}`,
          capture: () => grab(video),
          minIntervalMs: () => 1000 / (useStore.getState().settings?.detection.inference_fps ?? 4),
          onProblem: (message) => {
            setUploadProblem(message);
            // Connected: the server now keys zones to this camera's device_hash.
            if (message === null) void reloadZones();
          },
        });
        uploader.start();
      } catch (error) {
        setProblem(cameraProblem(error));
      }
    }
    void open();
    return () => {
      disposed = true;
      uploader?.stop();
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [deviceId, upload, attempt, reloadZones]);

  const report = useCallback(() => {
    const video = videoRef.current;
    if (video?.videoWidth) {
      onSize(orientedSize({ width: video.videoWidth, height: video.videoHeight }, rotation));
    }
  }, [onSize, rotation]);
  useEffect(report, [report]);

  return (
    <div className="absolute inset-0" style={{ containerType: 'size' }}>
      <video
        ref={videoRef}
        className="video-source absolute top-1/2 left-1/2 max-w-none object-contain"
        style={orientedStyle(rotation, mirror)}
        muted
        playsInline
        autoPlay
        onLoadedMetadata={report}
        onResize={report}
        aria-label="Kitchen camera"
      />
      {(problem ?? uploadProblem) && (
        <div role="alert" className="absolute inset-x-4 bottom-4 z-20 rounded-xl bg-surface p-4 text-xl">
          {problem ?? uploadProblem}
          {problem && (
            <button className="btn ml-4" onClick={() => setAttempt((n) => n + 1)}>
              Retry
            </button>
          )}
        </div>
      )}
    </div>
  );
}
