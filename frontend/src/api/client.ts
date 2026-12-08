/** Appels à l'API Flask. Toute réponse non 2xx lève ApiError avec le message du serveur. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    throw new ApiError(text.slice(0, 200) || res.statusText, res.status);
  }
  if (!res.ok) {
    const error = body && typeof body === "object" && "error" in body ? String(body.error) : res.statusText;
    throw new ApiError(error, res.status);
  }
  return body as T;
}

export function get<T>(path: string, params?: Record<string, string>): Promise<T> {
  const query = params ? `?${new URLSearchParams(params).toString()}` : "";
  return fetch(`${path}${query}`, { headers: { Accept: "application/json" } }).then((r) => parse<T>(r));
}

export function del<T>(path: string): Promise<T> {
  return fetch(path, { method: "DELETE", headers: { Accept: "application/json" } }).then((r) => parse<T>(r));
}

export function post<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method: "POST" };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  return fetch(path, init).then((r) => parse<T>(r));
}
