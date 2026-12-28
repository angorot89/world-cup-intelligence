const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

export function backendUrl(pathname: string): URL {
  const baseUrl = process.env.API_INTERNAL_URL ?? DEFAULT_BACKEND_URL;
  const normalizedBase = baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`;
  const normalizedPath = pathname.startsWith("/")
    ? pathname.slice(1)
    : pathname;

  return new URL(normalizedPath, normalizedBase);
}

export function backendUnavailableResponse(): Response {
  return Response.json(
    {
      error: {
        code: "backend_unavailable",
        message: "The application service is temporarily unavailable.",
      },
    },
    { status: 503 },
  );
}
