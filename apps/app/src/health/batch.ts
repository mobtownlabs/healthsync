import type { Sample } from './mapping';

/** The server refuses a batch of more than 2,000 samples or 5 MB, whole. */
export const SERVER_MAX_SAMPLES = 2000;
export const SERVER_MAX_BYTES = 5 * 1024 * 1024;

/** Stay well inside both, leaving room for the envelope and any rounding. */
export const BATCH_MAX_SAMPLES = 1000;
export const BATCH_MAX_BYTES = 4 * 1024 * 1024;

/** The UTF-8 length of a string, without TextEncoder (not on every JavaScript engine). */
export function utf8Length(text: string): number {
  let bytes = 0;
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code < 0x80) bytes += 1;
    else if (code < 0x800) bytes += 2;
    else if (code >= 0xd800 && code <= 0xdbff) {
      bytes += 4; // a surrogate pair, one code point
      i++;
    } else bytes += 3;
  }
  return bytes;
}

/**
 * Split samples into batches under both limits, keeping their order. A sample bigger than the
 * byte limit on its own (it cannot happen with the types sent) goes alone and the server decides.
 */
export function toBatches(
  samples: Sample[],
  maxSamples = BATCH_MAX_SAMPLES,
  maxBytes = BATCH_MAX_BYTES,
): Sample[][] {
  const batches: Sample[][] = [];
  let current: Sample[] = [];
  let bytes = 1; // the brackets, less the last comma
  for (const sample of samples) {
    const size = utf8Length(JSON.stringify(sample)) + 1; // and a comma
    if (current.length && (current.length >= maxSamples || bytes + size > maxBytes)) {
      batches.push(current);
      current = [];
      bytes = 1;
    }
    current.push(sample);
    bytes += size;
  }
  if (current.length) batches.push(current);
  return batches;
}
