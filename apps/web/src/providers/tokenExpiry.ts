/** True when the JWT's `exp` claim has passed (with a small clock-skew buffer). */
export function isAccessTokenExpired(token: string | null): boolean {
  if (!token) return false;
  try {
    const payload = JSON.parse(atob(token.split(".")[1]));
    return typeof payload.exp === "number" && payload.exp * 1000 <= Date.now() + 10_000;
  } catch {
    return false; // unparseable — let the server decide
  }
}
