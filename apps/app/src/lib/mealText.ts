/**
 * Whether what someone typed or said seems to name a time or more than one meal. Only then is
 * Claude asked to read it. A wrong yes costs one quick check, and a wrong no leaves the time in the
 * form, which is shown either way.
 */
const CLOCK =
  /\b(?:at|around|about|by|@)\s*\d{1,2}(?::?\d{2})?\b|\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*[ap]\.?m\b/i;
const WORDS =
  /\b(?:breakfast|brunch|lunch|dinner|supper|noon|midnight|morning|afternoon|evening|tonight|last night|yesterday|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|then|later|earlier|ago|o'?clock)\b/i;

export function namesATime(text: string): boolean {
  return CLOCK.test(text) || WORDS.test(text);
}

/** Two meals this close are taken as one by the server (2 minutes), so the form asks first. */
export function sameTime(whens: string[]): boolean {
  const times = whens.map((w) => Date.parse(w)).sort((a, b) => a - b);
  return times.some((t, i) => i > 0 && t - (times[i - 1] ?? 0) <= 2 * 60_000);
}
