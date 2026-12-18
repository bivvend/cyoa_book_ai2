// The session owns every transition. Never replay a failed or uncertain POST.
async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw Object.assign(new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`), { status: response.status });
  }
  return response.json();
}

export function readSheet() {
  return request("/api/sheet");
}

function checked(view) {
  if (!Number.isInteger(view?.revision) || typeof view.section !== "string" ||
      !Array.isArray(view.paragraphs) || !Array.isArray(view.choices) || typeof view.ended !== "boolean") {
    throw new Error("Invalid game view");
  }
  return view;
}

export function read() {
  return request("/api/game").then(view => view.started === false ? view : checked(view));
}

export function bookmarks() {
  return request("/api/bookmarks");
}

export function submit(path, body) {
  return request("/api/" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
}

export function select(id, revision) {
  return submit("choice", { choice_id: id, revision }).then(checked);
}

export function act(command, revision) {
  return submit("action", { ...command, revision }).then(checked);
}
