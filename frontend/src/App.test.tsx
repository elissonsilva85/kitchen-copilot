import { render, screen } from '@testing-library/react';
import { App } from './App';
import { wsUrl } from './ws-url';

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  close() {}
}

describe('App (Phase 1 placeholder)', () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('renders the title and connects to the relative /ws URL', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: 'kitchen-copilot' })).toBeInTheDocument();
    expect(FakeWebSocket.instances[0]?.url).toBe(wsUrl());
    expect(wsUrl()).toMatch(/^ws:\/\/.+\/ws$/);
  });
});
