import { REPO_URL } from './demo';

export function DemoBanner() {
  return (
    <p className="border-b border-border bg-surface px-3 py-1 text-center text-sm text-muted">
      Live demo: a simulated cook running in your browser, no backend required. Press Start cooking.{' '}
      <a className="font-semibold text-text underline" href={REPO_URL} target="_blank" rel="noreferrer">
        Source on GitHub
      </a>
    </p>
  );
}
