# Recipes

Recipes are data: zones, timer parameters, steps and voice prompts per locale (YAML).
Every `*.yaml` file here is loaded at startup and validated. An invalid file is reported with the
path of the offending value (for example `steps[2].zone_id: unknown zone 'grill'`).

The top-level fields match the `Recipe` type in [`docs/CONTRACT.md`](../docs/CONTRACT.md) §7
(example in §2.3 #11). Optional fields (`duration_param`, `side`, `on_complete`, `to_zone_id`) may
be left out. `locales` is derived from `prompts`, so don't write it.

## Prompts

`prompts` maps a locale (`en-US`, `pt-BR`, …) to `key: text`. `en-US` is required.

- **Lookup order:** `<key>.<variant>` → `<key>` in the recipe, then the same in
  `backend/core/locales/<locale>.yaml`, then everything again in `en-US`.
- **Variants:** the step ID (`step_started.baste`), the action (`pre_alert.flip`), or the count
  (`steaks_seen.one`, `done.many`).
- **Placeholders:** `{steak}` / `{steaks}` ("Steak #1 and #2"), `{the_steaks}` (the same with the
  locale's article before each item), `{count}`, `{duration}` ("2 minutes 30 seconds"),
  `{seconds}`, `{zone}`.
- **`object_label`** localizes the item name (`Bife` → "Bife #1").
- **`zone.<id>`** is the spoken name of a zone (default: its `label`).

Adding a locale needs no code: add its block here and a `backend/core/locales/<locale>.yaml` file.
