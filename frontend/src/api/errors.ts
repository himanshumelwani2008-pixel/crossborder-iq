// Error parsing for every backend reply. The backend uses two envelopes, kept as is:
//   {"error": {"code", "message"}}          main application, Backend A and C, the BFF
//   {"detail": "text"}                      Backend B (risk routes)
//   {"detail": [{loc, msg, type}, ...]}     FastAPI request validation (422)

export type ErrorKind = "http" | "timeout" | "network" | "invalid_response" | "aborted";
export type Envelope = "error" | "problem" | "validation" | "none";

export interface FieldProblem {
  field: string;
  message: string;
}

export class ApiError extends Error {
  readonly kind: ErrorKind;
  readonly status: number | null;
  readonly code: string | null;
  readonly envelope: Envelope;
  readonly fields: FieldProblem[];

  constructor(init: {
    kind: ErrorKind;
    message: string;
    status?: number | null;
    code?: string | null;
    envelope?: Envelope;
    fields?: FieldProblem[];
  }) {
    super(init.message);
    this.name = "ApiError";
    this.kind = init.kind;
    this.status = init.status ?? null;
    this.code = init.code ?? null;
    this.envelope = init.envelope ?? "none";
    this.fields = init.fields ?? [];
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Turn a non-2xx reply body (already parsed JSON, or undefined) into an ApiError. */
export function errorFromBody(status: number, body: unknown): ApiError {
  if (isObject(body) && isObject(body.error)) {
    const { code, message } = body.error;
    return new ApiError({
      kind: "http", status, envelope: "error",
      code: typeof code === "string" ? code : null,
      message: typeof message === "string" ? message : `Request failed (${status})`,
    });
  }
  if (isObject(body) && typeof body.detail === "string") {
    return new ApiError({ kind: "http", status, envelope: "problem", message: body.detail });
  }
  if (isObject(body) && Array.isArray(body.detail)) {
    const fields = body.detail.filter(isObject).map((item) => ({
      field: Array.isArray(item.loc) ? item.loc.filter((p) => p !== "body").join(".") : "",
      message: typeof item.msg === "string" ? item.msg : "invalid",
    }));
    return new ApiError({
      kind: "http", status, envelope: "validation", fields,
      message: fields.length
        ? fields.map((f) => (f.field ? `${f.field}: ${f.message}` : f.message)).join("; ")
        : "The request was not valid.",
    });
  }
  return new ApiError({ kind: "http", status, message: `Request failed (${status})` });
}

const STATUS_TEXT: Record<number, string> = {
  400: "The request was not accepted.",
  401: "Not authorised. The demo proxy's service key is missing or wrong.",
  403: "Forbidden.",
  404: "Not found.",
  409: "Conflict with the current state.",
  413: "The request is too large.",
  422: "Some input is not valid.",
  502: "A backend service gave an unusable reply.",
  503: "A required service or data set is unavailable.",
  504: "The backend did not answer in time.",
};

/** A short, plain headline for the error; the server message is shown below it. */
export function headline(error: ApiError): string {
  switch (error.kind) {
    case "timeout":
      return "The request timed out.";
    case "network":
      return "The demo proxy could not be reached.";
    case "invalid_response":
      return "The server reply could not be read.";
    case "aborted":
      return "The request was cancelled.";
    default:
      return (error.status !== null && STATUS_TEXT[error.status]) || `Request failed (${error.status ?? "?"}).`;
  }
}
