/**
 * Dev-only contract validation of incoming messages (lazy-loaded, so Ajv and the schema are
 * not part of the production bundle). Lives outside src/contract/, which is frozen.
 */
import Ajv, { type ValidateFunction } from 'ajv';
import schema from '../../../contract/schema/contract.schema.json';

const ajv = new Ajv({ allErrors: true, strict: true });
ajv.addSchema(schema, 'contract');

export function validatorFor(model: string): ValidateFunction {
  const validate = ajv.getSchema(`contract#/definitions/${model}`);
  if (!validate) throw new Error(`no schema definition for ${model}`);
  return validate;
}

/** Returns a human-readable violation, or null when the value matches the model. */
export function violation(model: string, value: unknown): string | null {
  const validate = validatorFor(model);
  return validate(value) ? null : ajv.errorsText(validate.errors);
}
