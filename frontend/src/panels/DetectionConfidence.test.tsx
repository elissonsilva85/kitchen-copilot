import { fireEvent, render, screen } from '@testing-library/react';
import settingsFixture from '../../../contract/fixtures/rest/settings.json';
import { ControllerContext } from '../app/context';
import type { Controller } from '../app/controller';
import type { Settings } from '../contract/types.gen';
import { useStore } from '../state/store';
import { DetectionConfidence } from './DetectionConfidence';

const initial = useStore.getState();
beforeEach(() => useStore.setState(initial, true));

it('shows the saved threshold and saves a new one once the slider is released', () => {
  const patchSettings = vi.fn(() => Promise.resolve());
  useStore.setState({ settings: structuredClone(settingsFixture) as Settings });
  render(
    <ControllerContext.Provider value={{ patchSettings } as unknown as Controller}>
      <DetectionConfidence />
    </ControllerContext.Provider>,
  );
  const slider = screen.getByLabelText(/Detection confidence 0\.05/);
  expect(slider).toHaveAttribute('min', '0.05');

  fireEvent.change(slider, { target: { value: '0.2' } });
  expect(patchSettings).not.toHaveBeenCalled();
  fireEvent.pointerUp(slider);
  expect(patchSettings).toHaveBeenCalledExactlyOnceWith({ detection: { conf_new: 0.2 } });
});
