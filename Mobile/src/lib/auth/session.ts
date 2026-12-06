import * as SecureStore from 'expo-secure-store';

/**
 * The API token lives only in the Android keystore-backed SecureStore.
 * The dev identity (phone + name) is kept so a dev token can be silently renewed on 401.
 */
const TOKEN_KEY = 'vakriti.token';
const DEV_ID_KEY = 'vakriti.devIdentity';

let cachedToken: string | null | undefined;

export async function getToken(): Promise<string | null> {
  if (cachedToken !== undefined) return cachedToken;
  cachedToken = await SecureStore.getItemAsync(TOKEN_KEY);
  return cachedToken;
}

export async function setToken(token: string | null): Promise<void> {
  cachedToken = token;
  if (token) await SecureStore.setItemAsync(TOKEN_KEY, token);
  else await SecureStore.deleteItemAsync(TOKEN_KEY);
}

export interface DevIdentity {
  phone: string;
  name: string;
}

export async function getDevIdentity(): Promise<DevIdentity | null> {
  const raw = await SecureStore.getItemAsync(DEV_ID_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as DevIdentity;
  } catch {
    return null;
  }
}

export async function setDevIdentity(id: DevIdentity | null): Promise<void> {
  if (id) await SecureStore.setItemAsync(DEV_ID_KEY, JSON.stringify(id));
  else await SecureStore.deleteItemAsync(DEV_ID_KEY);
}

export async function clearSession(): Promise<void> {
  await setToken(null);
  await setDevIdentity(null);
}
