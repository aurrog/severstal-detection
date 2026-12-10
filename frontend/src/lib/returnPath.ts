export function getReturnPath(state: unknown): string {
  if (typeof state !== "object" || state === null || !("from" in state) || typeof state.from !== "string") return "/";
  const from = state.from;
  return ["/uploads", "/journal", "/analytics", "/users", "/models"].includes(from)
    || /^\/(lines|runs|frames)\/[a-zA-Z0-9_-]+$/.test(from) ? from : "/";
}
