import { expect, type Page } from '@playwright/test';

export interface Spoken {
  text: string;
  lang: string;
  voice: string | null;
}

/** Deterministic speech: an English and a Portuguese voice; utterances end at once and are logged. */
export async function fakeSpeech(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const voices = [
      { voiceURI: 'fake-en', name: 'Fake English', lang: 'en-US', default: true, localService: true },
      { voiceURI: 'fake-pt', name: 'Fake Português', lang: 'pt-BR', default: false, localService: true },
    ];
    class Utterance {
      lang = '';
      voice: unknown = null;
      rate = 1;
      volume = 1;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(public text: string) {}
    }
    const spoken: Spoken[] = [];
    Object.defineProperty(window, 'spoken', { value: spoken });
    const synth = {
      getVoices: () => voices,
      speak: (u: Utterance) => {
        const voice = (u.voice as { lang: string } | null)?.lang ?? null;
        spoken.push({ text: u.text, lang: u.lang, voice });
        setTimeout(() => u.onend?.(), 20);
      },
      cancel: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
    };
    Object.defineProperty(window, 'SpeechSynthesisUtterance', { value: Utterance });
    Object.defineProperty(window, 'speechSynthesis', { value: synth });
  });
}

export const spoken = (page: Page): Promise<Spoken[]> =>
  page.evaluate(() => (window as unknown as { spoken: Spoken[] }).spoken);

export async function open(page: Page, scenario: string, speed = 10): Promise<void> {
  await fakeSpeech(page);
  await page.goto(`/?mock=${scenario}&speed=${speed}`);
  await expect(page.getByTestId('connection')).toHaveText(/Live/);
}

export const start = (page: Page) => page.getByRole('button', { name: /Start cooking/ }).click();
