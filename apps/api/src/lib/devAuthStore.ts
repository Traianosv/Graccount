import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { hashPassword } from './password.js';

type DevStoredUser = {
  id: string;
  email: string;
  hashedPassword: string;
  firstName?: string;
  lastName?: string;
  role: 'OWNER' | 'ADMIN' | 'MEMBER' | 'VIEWER';
  tenantId: string;
  tenantName: string;
  tenantSlug: string;
  emailVerified: boolean;
  lastLoginAt?: string;
  createdAt: string;
  updatedAt: string;
};

type DevAuthData = {
  users: DevStoredUser[];
};

const DEV_AUTH_FILE = resolve(process.cwd(), 'apps/api/data/dev-auth-users.json');

async function ensureDefaultAdmin(store: DevAuthData): Promise<DevAuthData> {
  const adminEmail = 'admin@graccount.gr';
  const existingAdmin = store.users.find((user) => user.email.toLowerCase() === adminEmail);

  if (existingAdmin) {
    return store;
  }

  const now = new Date().toISOString();
  const adminPassword = process.env.SEED_ADMIN_PASSWORD || 'admin123456';
  const adminUser: DevStoredUser = {
    id: 'dev_admin_user',
    email: adminEmail,
    hashedPassword: await hashPassword(adminPassword),
    firstName: 'System',
    lastName: 'Admin',
    role: 'OWNER',
    tenantId: 'dev_admin_tenant',
    tenantName: 'Test Firm',
    tenantSlug: 'test-firm',
    emailVerified: true,
    lastLoginAt: undefined,
    createdAt: now,
    updatedAt: now,
  };

  store.users.push(adminUser);
  await saveStore(store);
  return store;
}

async function ensureStore(): Promise<DevAuthData> {
  try {
    const raw = await readFile(DEV_AUTH_FILE, 'utf-8');
    const parsed = JSON.parse(raw) as DevAuthData;
    return ensureDefaultAdmin({ users: parsed.users || [] });
  } catch {
    await mkdir(resolve(process.cwd(), 'apps/api/data'), { recursive: true });
    const initial = { users: [] };
    await writeFile(DEV_AUTH_FILE, JSON.stringify(initial, null, 2), 'utf-8');
    return ensureDefaultAdmin(initial);
  }
}

async function saveStore(data: DevAuthData): Promise<void> {
  await mkdir(resolve(process.cwd(), 'apps/api/data'), { recursive: true });
  await writeFile(DEV_AUTH_FILE, JSON.stringify(data, null, 2), 'utf-8');
}

export async function findDevUserByEmail(email: string): Promise<DevStoredUser | null> {
  const store = await ensureStore();
  return store.users.find((user) => user.email.toLowerCase() === email.toLowerCase()) || null;
}

export async function findDevUserById(id: string): Promise<DevStoredUser | null> {
  const store = await ensureStore();
  return store.users.find((user) => user.id === id) || null;
}

export async function createDevUser(input: Omit<DevStoredUser, 'createdAt' | 'updatedAt'>): Promise<DevStoredUser> {
  const store = await ensureStore();
  const now = new Date().toISOString();
  const user: DevStoredUser = {
    ...input,
    createdAt: now,
    updatedAt: now,
  };
  store.users.push(user);
  await saveStore(store);
  return user;
}

export async function updateDevUser(id: string, patch: Partial<DevStoredUser>): Promise<DevStoredUser | null> {
  const store = await ensureStore();
  const index = store.users.findIndex((user) => user.id === id);
  if (index === -1) {
    return null;
  }

  const updated: DevStoredUser = {
    ...store.users[index],
    ...patch,
    updatedAt: new Date().toISOString(),
  };
  store.users[index] = updated;
  await saveStore(store);
  return updated;
}
