const lab = JSON.parse(document.getElementById("lab-data").textContent);
const $ = (id) => document.getElementById(id);
const men = [...document.querySelectorAll(".man")];
const players = new Map(lab.players.map((p) => [p.code, p]));
const saved = lab.saved;
let formation = lab.last.formation, slots = [...lab.last.slots], chosen = null, latest = 0, timer = null;

const places = () => lab.formations[formation];
const team = () => ({ formation, slots });
// The team and a typed score are both kept safe from a reload until saved or put back.
let teamChanged = false, scoreTyped = false, watched = false;
const guard = () => { if (teamChanged || scoreTyped || watched) document.body.dataset.unsaved = "yes"; else delete document.body.dataset.unsaved; };
const isLast = () => formation === lab.last.formation && slots.every((c, i) => c === lab.last.slots[i]);

async function send(path, body) {
  let response;
  try {
    response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { throw new Error("The app is not responding. Check that it is still running."); }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "That did not work. Reload the page and try again.");
  return result;
}

function item(p) {
  const li = document.createElement("li"), button = document.createElement("button");
  const name = document.createElement("b"), about = document.createElement("small");
  button.type = "button";
  button.dataset.code = p.code;
  name.textContent = p.name;
  const place = chosen === null ? null : places()[chosen].role;
  const wrongGoal = place && (place === "GK") !== (p.role === "GK");
  const strange = place && !wrongGoal && !p.fits.includes(place);
  about.textContent = [lab.jobs[p.role], p.note.toLowerCase(), strange && p.available ? "out of position here" : ""].filter(Boolean).join(", ");
  button.disabled = !p.available || Boolean(wrongGoal);
  button.append(name, about);
  li.append(button);
  return li;
}

// While a place is being filled, the players who suit it and are fit come first.
const suits = (p) => chosen === null ? 0 : (p.available ? 2 : 0) + (p.fits.includes(places()[chosen].role) ? 3 : 0);

function draw() {
  men.forEach((man, i) => {
    const place = places()[i], p = players.get(slots[i]), strange = !p.fits.includes(place.role);
    man.style.left = `${place.x}%`;
    man.style.bottom = `${place.y}%`;
    man.querySelector("b").textContent = place.role;
    man.querySelector("span").textContent = p.name;
    man.classList.toggle("strange", strange);
    man.setAttribute("aria-pressed", String(chosen === i));
    man.setAttribute("aria-label", `${p.name}, ${lab.jobs[place.role]}${strange ? ", out of position" : ""}${p.note ? `, ${p.note.toLowerCase()}` : ""}`);
  });
  const focused = document.activeElement?.dataset?.code;
  $("bench").replaceChildren(...lab.players.filter((p) => !slots.includes(p.code)).sort((a, b) => suits(b) - suits(a)).map(item));
  if (focused) $("bench").querySelector(`[data-code="${focused}"]`)?.focus();
  $("shape").value = formation;
  const odd = slots.filter((c, i) => !players.get(c).fits.includes(places()[i].role)).map((c) => players.get(c).name);
  const doubts = slots.map((c) => players.get(c)).filter((p) => /likely/.test(p.note)).map((p) => `${p.name} (${p.note})`);
  const notes = [odd.length && `Out of position: ${odd.join(", ")}.`, doubts.length && `Doubtful: ${doubts.join(", ")}.`].filter(Boolean);
  if (chosen !== null) $("bench").scrollTop = 0;
  $("hint").textContent = chosen !== null
    ? `Who plays instead of ${players.get(slots[chosen]).name}? Choose from the list, or another player on the pitch to swap places.`
    : ["Choose a player on the pitch, then who should take his place.", ...notes].join(" ");
}

async function price() {
  const mine = ++latest, cells = $("yours").querySelectorAll("td");
  const fill = (row, r) => [...r.chances.map((c) => `${c}%`), ...r.goals.map((g) => g.toFixed(2))].forEach((text, i) => { row[i].textContent = text; });
  try {
    const r = await send("/api/lab/odds", { ...team(), fixture: lab.fixture });
    if (mine !== latest) return;
    fill(cells, r);
    fill($("before").querySelectorAll("td"), r.base);
    $("play").disabled = false;
  } catch (e) {
    if (mine !== latest) return;
    cells.forEach((c) => { c.textContent = "–"; });
    $("play").disabled = true;
    $("hint").textContent = e.message;
  }
}

function changed() {
  teamChanged = !isLast();
  watched = false;
  guard();
  stopMatch();
  $("match").hidden = true;
  $("play").textContent = "Play the match";
  draw();
  price();
}

men.forEach((man, i) => man.addEventListener("click", () => {
  if (chosen === null) { chosen = i; draw(); return; }
  if (chosen === i) { chosen = null; draw(); return; }
  if ((places()[i].role === "GK") !== (places()[chosen].role === "GK")) {
    chosen = i; draw(); return; // a goalkeeper cannot swap places, so start again from this player
  }
  [slots[i], slots[chosen]] = [slots[chosen], slots[i]];
  chosen = null;
  changed();
}));

$("bench").addEventListener("click", (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  if (chosen === null) { $("hint").textContent = `First choose who ${button.querySelector("b").textContent} should replace on the pitch.`; return; }
  const at = chosen;
  slots[at] = Number(button.dataset.code);
  chosen = null;
  changed();
  men[at].focus();
});

$("shape").addEventListener("change", async (e) => {
  const wanted = e.target.value, mine = ++latest;
  try {
    const r = await send("/api/lab/arrange", { formation: wanted, slots });
    if (mine !== latest) return;
    formation = wanted; slots = r.slots; chosen = null;
    changed();
  } catch (error) { e.target.value = formation; $("hint").textContent = error.message; }
});

function use(t) { formation = t.formation; slots = [...t.slots]; chosen = null; changed(); }
$("back").addEventListener("click", () => use(lab.last));
$("mine")?.addEventListener("click", () => {
  if (saved.slots.every((c) => players.has(c)) && lab.formations[saved.formation]) use(saved);
  else $("hint").textContent = "Someone in your saved team is no longer in the squad, so it cannot be shown.";
});

// --- The match ---
function stopMatch() { clearTimeout(timer); timer = null; $("skip").hidden = true; }

function line(text, minute, kind) {
  const li = document.createElement("li"), time = document.createElement("small"), words = document.createElement("span");
  time.textContent = minute; words.textContent = text; li.className = kind; li.append(time, words);
  $("feed").prepend(li);
}

function show(match) {
  stopMatch();
  $("feed").replaceChildren();
  $("match").hidden = false;
  $("totals").textContent = "";
  const score = [0, 0], [home, away] = match.teams;
  const half = { minute: 45.5, half: true };
  const steps = [...match.events.filter((e) => e.minute <= 45), half, ...match.events.filter((e) => e.minute > 45)];
  const board = (clock) => { $("clock").textContent = clock; $("result").textContent = `${home} ${score[0]}–${score[1]} ${away}`; };
  const step = (e) => {
    if (e.half) { line(`Half-time: ${home} ${score[0]}–${score[1]} ${away}.`, "", "pause"); board("Half-time"); return; }
    if (e.result === "goal") score[e.side]++;
    line(e.text, `${e.minute}′`, `${e.result === "goal" ? "goal" : "chance"} ${(e.side === 0) === lab.home ? "ours" : "theirs"}`);
    board(`${e.minute}′`);
  };
  const finish = () => {
    stopMatch();
    steps.splice(0).forEach(step);
    board("Full time");
    line(`Full time: ${home} ${score[0]}–${score[1]} ${away}.`, "", "pause");
    $("totals").textContent = `Possession: ${home} ${match.possession[0]}%, ${away} ${match.possession[1]}%. Shots: ${home} ${match.shots[0]}, ${away} ${match.shots[1]}.`;
    $("play-status").textContent = "That was one simulated match.";
    $("play").textContent = "Play it again";
    $("play").disabled = false;
  };
  board("Kick-off");
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { finish(); return; }
  $("skip").hidden = false;
  $("skip").onclick = () => { finish(); $("play").focus(); };
  const next = () => {
    if (!steps.length) { finish(); return; }
    const e = steps.shift();
    step(e);
    timer = setTimeout(next, e.result === "goal" ? 1800 : 550);
  };
  timer = setTimeout(next, 600);
}

$("play").addEventListener("click", async () => {
  stopMatch();
  $("play").disabled = true;
  $("play-status").textContent = "";
  const played = JSON.stringify(team());
  try {
    const match = await send("/api/lab/play", { ...team(), fixture: lab.fixture });
    if (played !== JSON.stringify(team())) return; // the team changed meanwhile
    watched = true; // keep the match on the page
    guard();
    show(match);
  } catch (e) { $("play-status").textContent = e.message; $("play").disabled = false; }
});

// --- Saving ---
const labCall = $("lab-call");
labCall.addEventListener("input", () => { scoreTyped = true; guard(); });
labCall.addEventListener("submit", async (e) => {
  e.preventDefault();
  const status = $("lab-call-status"), home = labCall.elements.home.value, away = labCall.elements.away.value;
  const mine = { formation, slots: [...slots] };
  status.textContent = "Saving…";
  try {
    await send("/api/call", { fixture: lab.fixture, home: +home, away: +away, lineup: mine });
    if (home === labCall.elements.home.value && away === labCall.elements.away.value) scoreTyped = false;
    if (JSON.stringify(mine) === JSON.stringify(team())) teamChanged = false;
    guard();
    status.textContent = `Saved ${home}–${away} with your ${mine.formation}.`;
  } catch (error) { status.textContent = error.message; }
});

draw();
