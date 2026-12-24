import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './app/App';
import { createApp, detectMode } from './app/create';
import './index.css';

const root = document.getElementById('root');
if (!root) throw new Error('#root element missing');

void createApp(detectMode(window.location.search, import.meta.env)).then((controller) => {
  createRoot(root).render(
    <StrictMode>
      <App controller={controller} />
    </StrictMode>,
  );
});
