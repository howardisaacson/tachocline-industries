// The browser calls the same origin. Vite proxies /api in development.
// nginx proxies /api in the Compose `web` container. There is no CORS header
// on the API, and this page does not add one.

import { kpRequestPaths } from "./kp.js";
import { solarRvRequestPath } from "./solarRv.js";

export async function loadKp(nowMs) {
  const paths = kpRequestPaths(nowMs);
  const [minute, gfz] = await Promise.all([
    readPage(paths.minute),
    readPage(paths.gfz),
  ]);
  return { minute, gfz };
}

export function loadInterpretation() {
  return getJson("/api/v1/kp-interpretation");
}

export function loadSolarSummary() {
  return getJson("/api/v1/solar-summary");
}

export function loadSolarRv(nowMs) {
  return readPage(solarRvRequestPath(nowMs));
}

async function readPage(path) {
  try {
    return { ok: true, page: await getJson(path) };
  } catch (error) {
    return { ok: false, message: error.message };
  }
}

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(`${response.status} from ${path.split("?")[0]}`);
  }
  return response.json();
}
