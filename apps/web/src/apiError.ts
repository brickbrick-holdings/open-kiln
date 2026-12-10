type ApiErrorOptions = {
  status: number;
  code?: string;
  dimension?: string;
  upgradeUrl?: string;
};

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly dimension?: string;
  readonly upgradeUrl?: string;

  constructor(message: string, options: ApiErrorOptions) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.dimension = options.dimension;
    this.upgradeUrl = options.upgradeUrl;
  }
}

export function asError(value: unknown): Error {
  return value instanceof Error
    ? value
    : new Error(typeof value === "string" ? value : "Request failed.");
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export function parseApiError(status: number, payload: unknown): ApiError {
  const detail = isRecord(payload) ? (payload.detail ?? payload) : payload;
  let message = `Request failed (HTTP ${status}).`;
  const options: ApiErrorOptions = { status };
  if (typeof detail === "string" && detail.trim()) {
    message = detail;
  } else if (isRecord(detail)) {
    if (typeof detail.code === "string") options.code = detail.code;
    if (typeof detail.dimension === "string")
      options.dimension = detail.dimension;
    if (typeof detail.upgrade_url === "string")
      options.upgradeUrl = detail.upgrade_url;
    if (typeof detail.message === "string" && detail.message.trim()) {
      message = detail.message;
    } else if (options.code === "quota_exceeded") {
      message = options.dimension
        ? `This workspace has reached its plan limit for ${options.dimension.replaceAll("_", " ")}.`
        : "This workspace has reached its plan limit.";
    }
  } else if (Array.isArray(detail)) {
    // FastAPI validation issues include the rejected input. Show only the field and reason.
    const messages = detail
      .filter(isRecord)
      .filter((issue) => typeof issue.msg === "string")
      .slice(0, 4)
      .map((issue) => {
        const field = Array.isArray(issue.loc)
          ? issue.loc.filter((x) => x !== "body").join(".")
          : "";
        return field ? `${field}: ${issue.msg}` : String(issue.msg);
      });
    if (messages.length) message = messages.join(" · ");
  }
  return new ApiError(message, options);
}

export function offersUpgrade(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.status === 402 || error.code === "quota_exceeded")
  );
}
