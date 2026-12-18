/** The time zone the phone is in now, such as Asia/Tokyo, or null when it cannot tell. */
export function phoneTimeZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}
