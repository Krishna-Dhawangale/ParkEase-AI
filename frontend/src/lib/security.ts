/**
 * ParkEase AI — Client Security Helpers
 * URL sanitization, internal redirect checks, Web Crypto password generation,
 * and password strength validation.
 */

const SAFE_DATA_IMAGE_RE = /^data:image\/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$/i;

export function sanitizeUrl(rawUrl: string | null | undefined, fallback = ''): string {
  if (!rawUrl) return fallback;
  const trimmed = rawUrl.trim();
  if (!trimmed) return fallback;
  if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
    return trimmed;
  }
  if (SAFE_DATA_IMAGE_RE.test(trimmed)) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed, window.location.origin);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.href;
    }
  } catch {
    return fallback;
  }
  return fallback;
}

export function isSafeInternalRedirect(target: string | null | undefined, requiredPrefix?: string): boolean {
  if (!target) return false;
  const trimmed = target.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.includes('\\')) {
    return false;
  }
  if (requiredPrefix && !trimmed.startsWith(requiredPrefix)) {
    return false;
  }
  try {
    const resolved = new URL(trimmed, window.location.origin);
    return resolved.origin === window.location.origin;
  } catch {
    return false;
  }
}

export function safeInternalRedirect(
  target: string | null | undefined,
  fallback: string,
  requiredPrefix?: string
): string {
  return isSafeInternalRedirect(target, requiredPrefix) ? target!.trim() : fallback;
}

export function validatePasswordStrength(password: string): string | null {
  if (password.length < 8) {
    return 'Password must be at least 8 characters long.';
  }
  if (!/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/[0-9]/.test(password) || !/[^A-Za-z0-9]/.test(password)) {
    return 'Password must include uppercase, lowercase, a number, and a special character.';
  }
  return null;
}

export function generateSecurePassword(randomLength = 10): string {
  const upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  const lower = 'abcdefghijklmnopqrstuvwxyz';
  const digits = '0123456789';
  const special = '!@#$%^&*';
  const all = upper + lower + digits + special;

  const pick = (charset: string) => {
    const buf = new Uint32Array(1);
    crypto.getRandomValues(buf);
    return charset[buf[0] % charset.length];
  };

  const chars = [pick(upper), pick(lower), pick(digits), pick(special)];
  for (let i = 0; i < randomLength; i++) {
    chars.push(pick(all));
  }
  // Fisher-Yates shuffle via Web Crypto
  const rand = new Uint32Array(chars.length);
  crypto.getRandomValues(rand);
  for (let i = chars.length - 1; i > 0; i--) {
    const j = rand[i] % (i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join('');
}
