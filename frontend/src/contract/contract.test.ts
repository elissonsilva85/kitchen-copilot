/**
 * Contract conformance (integrator-owned, frozen): every fixture in contract/fixtures validates
 * against the generated JSON Schema with Ajv, and every invalid fixture is rejected. The backend
 * runs the same fixtures through pydantic (backend/shared/tests/test_contract_fixtures.py).
 */
import Ajv from 'ajv';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const ROOT = resolve(__dirname, '../../..');
const schema = JSON.parse(readFileSync(resolve(ROOT, 'contract/schema/contract.schema.json'), 'utf8'));
const index = JSON.parse(readFileSync(resolve(ROOT, 'contract/fixtures/index.json'), 'utf8')) as Record<
  'messages' | 'rest' | 'invalid',
  { file: string; model: string }[]
>;

const ajv = new Ajv({ allErrors: true, strict: true });
ajv.addSchema(schema, 'contract');
const load = (file: string): unknown =>
  JSON.parse(readFileSync(resolve(ROOT, 'contract/fixtures', file), 'utf8'));
const validatorFor = (model: string) => {
  const validate = ajv.getSchema(`contract#/definitions/${model}`);
  if (!validate) throw new Error(`no schema definition for ${model}`);
  return validate;
};

describe('contract fixtures (Ajv)', () => {
  const valid = [...index.messages, ...index.rest].filter((e) => e.model !== 'SettingsPatch');

  it.each(valid.map((e) => [e.file, e.model]))('%s is a valid %s', (file, model) => {
    const validate = validatorFor(model);
    const ok = validate(load(file));
    expect(validate.errors ?? []).toEqual([]);
    expect(ok).toBe(true);
  });

  // Semantic checks (no self-intersection, x + w <= 1, device index XOR key) live in pydantic;
  // JSON Schema rejects only what it can express (ranges, enums, required, extra keys).
  const schemaExpressible = new Set([
    'invalid/bbox-pixel-coords.json',
    'invalid/polygon-too-few-points.json',
    'invalid/steak-action.unknown.json',
    'invalid/settings.unknown-key.json',
  ]);
  it.each(index.invalid.filter((e) => schemaExpressible.has(e.file)).map((e) => [e.file, e.model]))(
    '%s is rejected as %s',
    (file, model) => {
      expect(validatorFor(model)(load(file))).toBe(false);
    },
  );
});
