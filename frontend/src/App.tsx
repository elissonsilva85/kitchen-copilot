import { useEffect, useState } from 'react';
import type { Hello, ServerMessage } from './contract/types.gen';
import { wsUrl } from './ws-url';

type Connection = 'connecting' | 'open' | 'closed';

const PROTOCOL_MAJOR = 1;

/**
 * Phase 1 placeholder: proves the frontend ↔ backend wiring against the fixture server.
 * Phase 2 (frontend agent) replaces this with the real app shell, transport and Mock Mode.
 */
export function App() {
  const [connection, setConnection] = useState<Connection>('connecting');
  const [hello, setHello] = useState<Hello | null>(null);
  const [stateCount, setStateCount] = useState(0);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;

    const connect = () => {
      setConnection('connecting');
      socket = new WebSocket(wsUrl());
      socket.onopen = () => setConnection('open');
      socket.onclose = () => {
        setConnection('closed');
        if (!disposed) retry = setTimeout(connect, 2000);
      };
      socket.onmessage = (event: MessageEvent<string>) => {
        const message = JSON.parse(event.data) as ServerMessage;
        if (message.type === 'hello') setHello(message.payload);
        if (message.type === 'state') setStateCount((n) => n + 1);
      };
    };

    connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, []);

  const major = hello ? Number.parseInt(hello.protocol_version, 10) : null;
  const mismatch = major !== null && major !== PROTOCOL_MAJOR;

  return (
    <main className="mx-auto flex min-h-full max-w-3xl flex-col justify-center gap-6 p-8">
      <h1 className="text-5xl font-bold tracking-tight">kitchen-copilot</h1>
      <p className="text-xl text-muted">100% local AI cooking assistant — Phase 1 skeleton.</p>
      <section
        aria-live="polite"
        className="rounded-2xl border border-border bg-surface p-6 text-2xl"
        data-testid="connection"
      >
        {connection === 'open' && hello && !mismatch && (
          <span className="text-ok">Connected — protocol v{hello.protocol_version}</span>
        )}
        {connection === 'open' && mismatch && (
          <span className="text-danger">Protocol mismatch: server speaks v{hello?.protocol_version}</span>
        )}
        {connection === 'open' && !hello && <span>Connected, waiting for hello…</span>}
        {connection === 'connecting' && <span className="text-warn">Connecting to backend…</span>}
        {connection === 'closed' && (
          <span className="text-danger">Backend unreachable — retrying (is `make dev-backend` running?)</span>
        )}
      </section>
      {hello && (
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-lg">
          <dt className="text-muted">Server version</dt>
          <dd>{hello.server_version}</dd>
          <dt className="text-muted">Vision</dt>
          <dd>{hello.capabilities.vision}</dd>
          <dt className="text-muted">Camera modes</dt>
          <dd>{hello.capabilities.camera_modes.join(', ')}</dd>
          <dt className="text-muted">State messages received</dt>
          <dd data-testid="state-count">{stateCount}</dd>
        </dl>
      )}
    </main>
  );
}
