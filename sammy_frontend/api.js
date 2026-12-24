// backend may return relative paths like /files/x.png, so add the base url
function fullUrl(path) {
  if (!path) return "";
  const absolute = path.startsWith("http") || path.startsWith("data:") || path.startsWith("blob:");
  return absolute ? path : API_BASE + path;
}

// one wrapper for all calls so errors are handled the same way everywhere
async function api(path, options = {}) {
  let res;
  try {
    res = await fetch(API_BASE + path, options);
  } catch (e) {
    throw new Error("Cannot reach the server. Is the backend running?");
  }

  if (!res.ok) {
    let msg = "Request failed (" + res.status + ")";
    try {
      const data = await res.json();
      if (typeof data.detail === "string") msg = data.detail; // FastAPI error format
    } catch (e) { /* response had no json body */ }
    throw new Error(msg);
  }
  return res.json();
}

// ---- mock helpers (only used when USE_MOCK = true) ----
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// draws a simple picture on a canvas and returns it as a data url
function mockImage(kind) {
  const c = document.createElement("canvas");
  c.width = c.height = 300;
  const g = c.getContext("2d");
  if (kind === "mask") {
    g.fillStyle = "rgba(255, 0, 0, 0.9)";
    g.beginPath();
    g.arc(150, 150, 70, 0, Math.PI * 2);
    g.fill();
  } else {
    g.fillStyle = "#888";
    g.fillRect(0, 0, 300, 300);
  }
  return c.toDataURL();
}

// ---- API calls used by the pages ----
async function uploadImage(file) {
  if (USE_MOCK) { await wait(500); return { image_id: 1 }; }
  const form = new FormData();
  form.append("file", file);
  return api("/upload", { method: "POST", body: form });
}

async function predict(imageId) {
  if (USE_MOCK) {
    await wait(800);
    return { mask_url: mockImage("mask"), area: 12.5, volume: 40.2 };
  }
  return api("/predict", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ image_id: imageId }),
  });
}

async function getHistory() {
  if (USE_MOCK) {
    await wait(400);
    return [1, 2, 3].map((i) => ({
      id: i,
      image_url: mockImage("base"),
      mask_url: mockImage("mask"),
      area: 10 + i,
      volume: 30 + i,
      created_at: new Date().toISOString(),
    }));
  }
  return api("/history");
}

// show a number with units, or N/A if the backend sent nothing
function fmt(value, unit) {
  return value === null || value === undefined ? "N/A" : Number(value).toFixed(2) + " " + unit;
}
