export interface HttpLikeError {
  response?: { status?: number };
  code?: string;
  message?: string;
}

function getStatus(err: unknown): number | undefined {
  if (typeof err === "object" && err !== null && "response" in err) {
    const resp = (err as HttpLikeError).response;
    if (typeof resp?.status === "number") return resp.status;
  }
  return undefined;
}

/**
 * Returns true ONLY for genuine authentication/authorization rejections (401/403).
 * Timeouts, offline errors, and 5xx outages MUST NOT be treated as invalid sessions.
 */
export function isAuthFailureError(err: unknown): boolean {
  const status = getStatus(err);
  return status === 401 || status === 403;
}

/**
 * Returns true for transient cold-start, network, timeout, or upstream 5xx failures.
 */
export function isTransientServerError(err: unknown): boolean {
  if (isAuthFailureError(err)) return false;
  const status = getStatus(err);
  if (status !== undefined) {
    return status === 408 || status === 429 || (status >= 500 && status <= 599);
  }
  if (typeof err === "object" && err !== null) {
    const { code, message } = err as HttpLikeError;
    if (code === "ECONNABORTED" || code === "ETIMEDOUT" || code === "ERR_NETWORK") {
      return true;
    }
    if (typeof message === "string" && /timeout|network|fetch|aborted/i.test(message)) {
      return true;
    }
  }
  return false;
}

export interface RetryOptions {
  maxRetries?: number;
  baseDelayMs?: number;
  slowThresholdMs?: number;
  onSlow?: () => void;
  sleep?: (ms: number) => Promise<void>;
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export async function retryOnTransientError<T>(
  operation: () => Promise<T>,
  options: RetryOptions = {}
): Promise<T> {
  const maxRetries = options.maxRetries ?? 2;
  const baseDelayMs = options.baseDelayMs ?? 1500;
  const slowThresholdMs = options.slowThresholdMs ?? 4000;
  const sleep = options.sleep ?? defaultSleep;

  let slowTimer: ReturnType<typeof setTimeout> | null = null;
  if (options.onSlow) {
    slowTimer = setTimeout(() => {
      options.onSlow?.();
    }, slowThresholdMs);
  }

  try {
    let attempt = 0;
    while (true) {
      try {
        return await operation();
      } catch (err) {
        if (attempt >= maxRetries || !isTransientServerError(err)) {
          throw err;
        }
        options.onSlow?.();
        const delay = baseDelayMs * 2 ** attempt;
        attempt += 1;
        await sleep(delay);
      }
    }
  } finally {
    if (slowTimer !== null) {
      clearTimeout(slowTimer);
    }
  }
}
