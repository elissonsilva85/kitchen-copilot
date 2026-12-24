"""Maintainers: regenerate the bundled prompt embeddings (needs the CLIP package and network once).

python -m backend.vision.tools.build_embeddings
"""

from __future__ import annotations

import numpy as np

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.embeddings import BUNDLED, encode_with_clip

#: Beyond the default prompts: likely choices when tuning prompts or writing another recipe.
VOCABULARY = """
beef; beef steak; cooked steak; grilled steak; ribeye steak; sirloin steak; tenderloin; raw meat; raw beef;
meat; cooked meat; grilled meat; piece of meat; slice of meat; burger patty; hamburger; pork chop; bacon;
sausage; chicken breast; raw chicken; grilled chicken; chicken thigh; fish; fish fillet; salmon;
salmon fillet; shrimp; egg; fried egg; pancake; toast; bread; butter; garlic; herbs; onion; potato; vegetable;
person; arm; finger; glove; oven mitt; kitchen tongs; metal tongs; turner; fork; knife; spoon; ladle; whisk;
basting spoon; meat thermometer; towel; paper towel; pan; skillet; cast iron skillet; griddle; grill pan;
grill; pot; lid; bowl; tray; baking sheet; cutting board; wooden board; stove; burner; bottle
"""


def main() -> None:
    defaults = DetectionSettings()
    texts = [*defaults.target_prompts, *defaults.occluder_prompts, *defaults.distractor_prompts]
    texts += [" ".join(t.split()) for t in VOCABULARY.split(";")]
    texts = list(dict.fromkeys(t.lower() for t in texts))
    vectors = encode_with_clip(texts)
    np.savez_compressed(BUNDLED, texts=np.array(texts), vectors=vectors.astype(np.float16))
    print(f"Wrote {len(texts)} prompts to {BUNDLED} ({BUNDLED.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
