/** Rotation and mirroring as the server applies them: rotate clockwise first, then mirror. */
import type { CSSProperties } from 'react';
import type { CameraSelection } from '../contract/types.gen';
import type { Size } from './useContentRect';

type Rotation = CameraSelection['rotation'];

const sideways = (rotation: Rotation) => rotation === 90 || rotation === 270;

export function orientedSize({ width, height }: Size, rotation: Rotation): Size {
  return sideways(rotation) ? { width: height, height: width } : { width, height };
}

/** For a centered element inside a size container. A sideways picture swaps the container's sides. */
export function orientedStyle(rotation: Rotation, mirror: boolean): CSSProperties {
  const [width, height] = sideways(rotation) ? ['100cqh', '100cqw'] : ['100cqw', '100cqh'];
  // CSS applies the rightmost transform first.
  return {
    width,
    height,
    transform: `translate(-50%, -50%)${mirror ? ' scaleX(-1)' : ''} rotate(${rotation}deg)`,
  };
}
