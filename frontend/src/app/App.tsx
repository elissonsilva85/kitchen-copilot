import { useEffect, useState } from 'react';
import { DevPanel } from '../mock/DevPanel';
import { CaptionsLog } from '../panels/CaptionsLog';
import { ChecklistPanel } from '../panels/ChecklistPanel';
import { ControlsDrawer } from '../panels/ControlsDrawer';
import { NextActionBanner } from '../panels/NextActionBanner';
import { SessionControls } from '../panels/SessionControls';
import { StatusBar } from '../panels/StatusBar';
import { SteakPopover } from '../panels/SteakPopover';
import { PROTOCOL_MAJOR, useStore } from '../state/store';
import { VideoStage } from '../video/VideoStage';
import { ControllerContext } from './context';
import type { Controller } from './controller';
import { DEMO_MODE } from './demo';
import { DemoBanner } from './DemoBanner';
import { installShortcuts, SHORTCUTS } from './shortcuts';
import { installWakeLock } from './wake-lock';

export function App({ controller }: { controller: Controller }) {
  const [settings, setSettings] = useState(false);
  const [help, setHelp] = useState(false);
  const [cameraApplied, setCameraApplied] = useState(false);
  const theme = useStore((s) => s.prefs.theme);
  const protocol = useStore((s) => s.hello?.protocol_version);
  const toasts = useStore((s) => s.toasts);
  const mismatch = protocol !== undefined && Number.parseInt(protocol, 10) !== PROTOCOL_MAJOR;

  useEffect(() => controller.start(), [controller]);
  useEffect(() => installWakeLock(), []);
  useEffect(
    () =>
      installShortcuts(
        controller,
        () => setHelp((h) => !h),
        () => {
          setHelp(false);
          setSettings(false);
          useStore.setState({ selectedSteak: null, calibrating: false });
        },
      ),
    [controller],
  );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const devPanel = controller.mock && <DevPanel driver={controller.mock} defaultOpen={DEMO_MODE} />;

  return (
    <ControllerContext.Provider value={controller}>
      <div className="flex min-h-full flex-col lg:h-full">
        <StatusBar onSettings={() => setSettings(true)} onHelp={() => setHelp(true)} />
        {DEMO_MODE && (
          <>
            <DemoBanner />
            {devPanel}
          </>
        )}
        <main className="flex flex-1 flex-col lg:min-h-0 lg:flex-row">
          <div className="aspect-video lg:aspect-auto lg:w-3/4">
            <VideoStage cameraApplied={cameraApplied} />
          </div>
          <aside className="flex flex-col gap-3 p-3 lg:w-1/4 lg:overflow-y-auto">
            <NextActionBanner />
            <SessionControls />
            <ChecklistPanel />
            <CaptionsLog />
          </aside>
        </main>
        {!DEMO_MODE && devPanel}
      </div>
      {settings && (
        <ControlsDrawer onClose={() => setSettings(false)} onCameraApplied={() => setCameraApplied(true)} />
      )}
      <SteakPopover />
      {help && (
        <div
          role="dialog"
          aria-label="Keyboard shortcuts"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70"
        >
          <div className="rounded-2xl bg-surface p-6">
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-xl">
              {SHORTCUTS.map(([key, what]) => (
                <div key={key} className="contents">
                  <dt>
                    <kbd>{key}</kbd>
                  </dt>
                  <dd>{what}</dd>
                </div>
              ))}
            </dl>
            <button className="btn mt-4" autoFocus onClick={() => setHelp(false)}>
              Close
            </button>
          </div>
        </div>
      )}
      <div className="fixed bottom-2 left-2 z-50 flex max-w-lg flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="alert"
            className={`rounded-xl border-2 bg-surface p-3 ${t.tone === 'error' ? 'border-danger' : 'border-border'}`}
          >
            {t.text}
          </div>
        ))}
      </div>
      {mismatch && (
        <div
          role="alertdialog"
          aria-label="Protocol mismatch"
          className="fixed inset-0 z-[60] flex items-center justify-center bg-bg p-8 text-center text-3xl"
        >
          The server speaks protocol v{protocol}, this page speaks v{PROTOCOL_MAJOR}. Update both to the same
          version, then reload.
        </div>
      )}
    </ControllerContext.Provider>
  );
}
