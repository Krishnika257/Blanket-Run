import { Amplify } from 'aws-amplify';
import { signIn, signOut, fetchAuthSession, fetchUserAttributes, signUp, confirmSignUp } from 'aws-amplify/auth';

export const isLiveMode = Boolean(import.meta.env.VITE_API_URL && import.meta.env.VITE_COGNITO_USER_POOL_ID && import.meta.env.VITE_COGNITO_USER_POOL_CLIENT_ID);

export function configureAws() {
  if (!isLiveMode) return;
  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId: import.meta.env.VITE_COGNITO_USER_POOL_ID,
        userPoolClientId: import.meta.env.VITE_COGNITO_USER_POOL_CLIENT_ID,
        loginWith: { email: true }
      }
    }
  });
}

export async function getSession() {
  if (!isLiveMode) return null;
  const session = await fetchAuthSession();
  if (!session.tokens?.accessToken) return null;
  const idToken = session.tokens.idToken?.toString();
  const attributes = await fetchUserAttributes().catch(() => ({}));
  const payload = session.tokens.idToken?.payload || {};
  const groups = payload['cognito:groups'] || [];
  const role = groups.includes('CollectionStaff') ? 'Collection staff' : groups.includes('Coordinator') ? 'Coordinator' : groups.includes('Volunteer') ? 'Volunteer' : groups.includes('Donor') ? 'Donor' : 'Volunteer';
  return { accessToken: session.tokens.accessToken.toString(), idToken, role, groups, attributes };
}

export async function login(email, password) { return signIn({ username: email, password }); }
export async function register(email, password) { return signUp({ username: email, password, options: { userAttributes: { email } } }); }
export async function verify(email, code) { return confirmSignUp({ username: email, confirmationCode: code }); }
export async function logout() { return signOut(); }

export async function api(path, options = {}, accessToken) {
  const response = await fetch(`${import.meta.env.VITE_API_URL}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}), ...(options.headers || {}) }
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(body.error || `Request failed (${response.status})`);
    error.status = response.status;
    error.code = body.code;
    throw error;
  }
  return body;
}
