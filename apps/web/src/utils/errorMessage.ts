/**
 * Renders a mutation failure as toast text. The dataProvider response interceptor
 * copies a FastAPI `detail` string onto `message`, so an AxiosError always carries
 * readable text; without this, `String(e)` prints "[object Object]".
 */
/**
 * Readable text for a FastAPI `detail` body field, or null when it has none.
 * A string detail is used as-is; a validation error list (422) becomes its
 * `msg` fields joined with "; ", so raw Pydantic JSON never reaches the UI.
 * An object detail (e.g. the 2FA challenge) is structured data, not text: null.
 * Shared by the axios interceptor (dataProvider) and the auth provider's fetch.
 */
export const detailMessage = (detail: unknown): string | null => {
  if (typeof detail === "string") return detail || null;
  if (!Array.isArray(detail) || detail.length === 0) return null;
  return detail
    .map((entry) =>
      typeof entry === "object" && entry !== null && "msg" in entry
        ? String((entry as { msg: unknown }).msg)
        : String(entry),
    )
    .join("; ");
};

export const errorMessage = (raw: unknown): string => {
  if (typeof raw === "string" && raw) return raw;
  const { message } = (raw ?? {}) as { message?: unknown };
  return typeof message === "string" && message ? message : "Request failed";
};
