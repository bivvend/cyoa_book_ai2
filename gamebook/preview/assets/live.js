// The session owns every transition. Never replay a failed or uncertain POST.
async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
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
  return request("/api/game").then(checked);
}

export function select(id, revision) {
  return request("/api/choice", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ choice_id: id, revision }),
  }).then(checked);
}

export function act(command, revision) {
  return request("/api/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...command, revision }),
  }).then(checked);
}
