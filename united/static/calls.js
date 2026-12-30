const callForm = document.getElementById("call");
if (callForm) {
  const status = document.getElementById("call-status");
  callForm.addEventListener("input", () => { document.body.dataset.unsaved = "yes"; });
  callForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    status.textContent = "Saving…";
    try {
      const response = await fetch("/api/call", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fixture: +callForm.dataset.fixture, home: +callForm.elements.home.value, away: +callForm.elements.away.value }),
      });
      if (response.ok) { delete document.body.dataset.unsaved; location.reload(); return; }
      const { detail } = await response.json();
      status.textContent = typeof detail === "string" ? detail : "Use whole goals from 0 to 10.";
    } catch { status.textContent = "Not saved. The app is not responding; check that it is still running."; }
  });
}
