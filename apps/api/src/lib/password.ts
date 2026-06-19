import { randomBytes, scrypt as scryptCallback, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';

const scrypt = promisify(scryptCallback);

const SCRYPT_PREFIX = 'scrypt';
const KEY_LENGTH = 64;

export function isLegacyPasswordHash(value: string | null | undefined): boolean {
  return typeof value === 'string' && value.startsWith('hashed_');
}

export function isScryptHash(value: string | null | undefined): boolean {
  return typeof value === 'string' && value.startsWith(`${SCRYPT_PREFIX}:`);
}

export async function hashPassword(password: string): Promise<string> {
  const salt = randomBytes(16).toString('hex');
  const derivedKey = (await scrypt(password, salt, KEY_LENGTH)) as Buffer;
  return `${SCRYPT_PREFIX}:${salt}:${derivedKey.toString('hex')}`;
}

export async function verifyPassword(password: string, hashedPassword: string | null | undefined): Promise<boolean> {
  if (!hashedPassword) {
    return false;
  }

  if (isLegacyPasswordHash(hashedPassword)) {
    return hashedPassword === `hashed_${password}`;
  }

  if (!isScryptHash(hashedPassword)) {
    return false;
  }

  const [, salt, storedKeyHex] = hashedPassword.split(':');
  if (!salt || !storedKeyHex) {
    return false;
  }

  const derivedKey = (await scrypt(password, salt, KEY_LENGTH)) as Buffer;
  const storedKey = Buffer.from(storedKeyHex, 'hex');

  if (storedKey.length !== derivedKey.length) {
    return false;
  }

  return timingSafeEqual(storedKey, derivedKey);
}
