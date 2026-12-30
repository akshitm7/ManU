// Reload when new odds or a new live score arrive, but never throw away what-if picks.
const body = document.body;
const form = document.getElementById("what-if");
const picks = () => Object.fromEntries(form ? new FormData(form) : []);
let lastLive;

// Never reload under someone's hands: wait until the page has been left alone for a while.
const QUIET = 15000;
let lastUsed = 0, reloading = false;
for (const used of ["pointermove", "pointerdown", "keydown", "wheel", "touchstart", "scroll"])
  addEventListener(used, () => { lastUsed = Date.now(); }, { passive: true });
function reloadWhenQuiet() {
  if (reloading) return;
  reloading = true;
  const timer = setInterval(() => {
    if (Object.keys(picks()).length || body.dataset.unsaved) { clearInterval(timer); reloading = false; return; }
    if (Date.now() - lastUsed >= QUIET) { clearInterval(timer); location.reload(); }
  }, 1000);
}

async function check() {
  let state;
  try { state = await (await fetch("/api/state")).json(); } catch { return; }
  const live = JSON.stringify(state.live);
  const changed = String(state.snapshot ?? "") !== body.dataset.snapshot ||
    (body.dataset.page === "home" && lastLive !== undefined && live !== lastLive);
  lastLive = live;
  if (!changed || body.dataset.page === "accuracy") return;
  if (Object.keys(picks()).length) {
    document.getElementById("what-if-status").textContent = "New results are in. Reload the page to use them.";
  } else reloadWhenQuiet();
}
if (body.dataset.page === "loading") setTimeout(() => location.reload(), 5000);
else { setInterval(check, 30000); check(); }
// The ages on the page are worked out when it loads, so refresh them now and then.
setInterval(() => { if (!document.hidden) reloadWhenQuiet(); }, 5 * 60000);

if (form) {
  const status = document.getElementById("what-if-status");
  const cells = document.querySelectorAll("[data-goal]");
  const start = [...cells].map((c) => c.textContent);
  let latest = 0;
  form.addEventListener("change", async () => {
    const mine = ++latest;
    const chosen = picks();
    status.textContent = "Simulating…";
    await new Promise((done) => setTimeout(done, 350)); // let quick picks settle into one simulation
    if (mine !== latest) return;
    try {
      const response = await fetch("/api/what-if", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(chosen),
      });
      const result = await response.json();
      if (mine !== latest) return;
      if (!response.ok) throw new Error(response.status === 422 ? "A match you picked has now been played. Reload the page." : "The odds are not ready yet. Try again in a minute.");
      for (const c of cells) c.textContent = c.dataset.goal === "points" ? result.points.toFixed(0) : result.text[c.dataset.goal];
      const n = Object.keys(chosen).length;
      status.textContent = `Based on ${n} pick${n > 1 ? "s" : ""}.`;
    } catch (e) {
      if (mine === latest) status.textContent = e instanceof TypeError ? "The app is not responding. Check that it is still running." : e.message;
    }
  });
  form.addEventListener("reset", () => {
    latest++;
    cells.forEach((c, i) => { c.textContent = start[i]; });
    status.textContent = "No picks yet.";
  });
  document.getElementById("more")?.addEventListener("click", (e) => {
    form.querySelectorAll(".extra").forEach((f) => { f.hidden = false; });
    e.target.remove();
  });
}

for (const figure of document.querySelectorAll("[data-chart]")) {
  const svg = figure.querySelector("svg");
  const readout = figure.querySelector("[data-readout]");
  const dots = [...svg.querySelectorAll("circle")];
  const clear = () => { dots.forEach((d) => d.classList.remove("on")); readout.textContent = readout.dataset.default; };
  svg.addEventListener("pointermove", (e) => {
    const box = svg.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * 320;
    const near = dots.reduce((a, b) => (Math.abs(b.cx.baseVal.value - x) < Math.abs(a.cx.baseVal.value - x) ? b : a));
    clear();
    near.classList.add("on");
    readout.textContent = near.dataset.text;
  });
  svg.addEventListener("pointerleave", clear);
}
