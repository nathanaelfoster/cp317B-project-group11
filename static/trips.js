// UI-7: Trips screen. Save a connection you make often, share it with other
// riders, and follow trips other riders have shared.
//
// Loaded last, so it can use: $, el, state, showScreen (app.js), inTen, VERDICT_TEXT,
// initTransfers, checkTransfer (transfers.js), setAccessibleOnly (profile.js) and
// apiRequest (auth.js).
//
// Backend (see docs/shared-trips.md):
//   GET    /api/trips                 -> {mine: [trip], following: [trip]}   (login)
//   POST   /api/trips                 -> 201 trip                            (login)
//   PATCH  /api/trips/<id>            -> trip          (owner only)
//   DELETE /api/trips/<id>            -> {ok}          (owner only)
//   GET    /api/trips/shared?accessible=1 -> {trips: [trip]}                 (anyone)
//   POST / DELETE /api/trips/<id>/follow                                     (login)

// The owned trip the transfer screen was opened from, so the rider can update it there.
state.tripContext = null;

// Which pill colour goes with each verdict. The words always carry the meaning.
const TRIP_PILL = { "Very likely": "ontime", "Likely": "ontime", "Risky": "early", "Unlikely": "late" };

const tripDate = (iso) => new Date(iso).toLocaleDateString([], {
  month: "short", day: "numeric", timeZone: "America/Toronto" });

function showTripsMessage(message) {
  const box = $("trips-message");
  box.textContent = message;
  box.hidden = !message;
  if (message) box.focus();
}

// "You'll usually make it: about 9 in 10 times", as a pill.
function tripVerdict(trip) {
  const r = trip.reliability;
  if (r.verdict === "No longer runs") {
    return el("p", { class: "status pill late" }, "✕ This connection no longer runs at this stop");
  }
  const v = VERDICT_TEXT[r.verdict] || VERDICT_TEXT["Not enough data"];
  const text = r.made_pct == null ? v.title : `${v.title}: ${inTen(r.made_pct)}`;
  return el("p", { class: `status pill ${TRIP_PILL[r.verdict] || "scheduled"}` },
    el("span", { "aria-hidden": "true" }, `${v.icon} `), text);
}

function followersText(n) {
  if (n === 0) return "No followers yet";
  return n === 1 ? "1 rider follows this" : `${n} riders follow this`;
}

// Open the transfer check with this trip's stop and buses filled in.
async function openTrip(trip) {
  state.tripContext = trip.is_owner ? trip : null;
  showScreen("transfers");
  // A trip saved for accessible buses turns the shared accessible setting on.
  if (trip.accessible_only && !state.accessibleOnly) setAccessibleOnly(true);
  await initTransfers(trip.stop_id);
  $("transfer-from").value = JSON.stringify([trip.from.route_id, trip.from.headsign]);
  $("transfer-to").value = JSON.stringify([trip.to.route_id, trip.to.headsign]);
  checkTransfer();
}

async function tripAction(run, doneMessage) {
  try {
    await run();
    await loadTrips();
    showTripsMessage(doneMessage);
  } catch (error) {
    showTripsMessage(error.message);
  }
}

// Small form inside a card to rename a trip or change its note.
function editForm(trip, card) {
  const name = el("input", { type: "text", maxlength: "60", value: trip.name, required: "" });
  const note = el("textarea", { maxlength: "200", rows: "3" }, trip.note || "");
  const form = el("form", { class: "stack trip-edit" },
    el("label", {}, "Trip name", name),
    el("label", {}, "Note for riders (optional)", note),
    el("button", { class: "primary", type: "submit" }, "Save changes"),
    el("button", { class: "secondary", type: "button", onclick: () => loadTrips() }, "Cancel"));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    tripAction(() => apiRequest(`/api/trips/${trip.id}`, "PATCH", { name: name.value, note: note.value }),
      trip.followers ? "Trip updated. Riders who follow it will see the change." : "Trip updated.");
  });
  card.querySelector(".trip-actions").replaceWith(form);
  name.focus();
}

function tripCard(trip) {
  const user = state.user;
  const actions = [el("button", { class: "primary", type: "button", onclick: () => openTrip(trip) },
    "Check it now")];

  if (trip.is_owner) {
    actions.push(
      el("button", { class: "secondary", type: "button",
        onclick: () => tripAction(
          () => apiRequest(`/api/trips/${trip.id}`, "PATCH", { shared: !trip.shared }),
          trip.shared ? "Trip is private again." : "Trip shared. Other riders can now see and follow it.") },
        trip.shared ? "Stop sharing" : "Share with riders"),
      el("button", { class: "secondary", type: "button", onclick: (e) => editForm(trip, e.target.closest("li")) },
        "Rename or add a note"),
      el("button", { class: "secondary danger", type: "button",
        onclick: () => {
          const ask = trip.followers
            ? `Delete "${trip.name}"? ${followersText(trip.followers)} and will lose it too.`
            : `Delete "${trip.name}"?`;
          if (window.confirm(ask)) {
            tripAction(() => apiRequest(`/api/trips/${trip.id}`, "DELETE"), "Trip deleted.");
          }
        } }, "Delete"));
  } else if (user) {
    actions.push(trip.following
      ? el("button", { class: "secondary", type: "button", "aria-pressed": "true",
          onclick: () => tripAction(() => apiRequest(`/api/trips/${trip.id}/follow`, "DELETE"),
            "You no longer follow this trip.") }, "✓ Following (tap to stop)")
      : el("button", { class: "secondary", type: "button", "aria-pressed": "false",
          onclick: () => tripAction(() => apiRequest(`/api/trips/${trip.id}/follow`, "POST"),
            `You now follow "${trip.name}". It is in "Trips I follow".`) }, "Follow this trip"));
  }

  const badges = [];
  if (trip.is_owner) badges.push(el("span", { class: "badge" }, trip.shared ? "Shared" : "Private"));
  if (trip.accessible_only) badges.push(el("span", { class: "badge" }, "Accessible buses only"));

  const meta = trip.is_owner
    ? (trip.shared ? `${followersText(trip.followers)} · updated ${tripDate(trip.updated_at)}`
      : `Only you can see this · updated ${tripDate(trip.updated_at)}`)
    : `Shared by ${trip.shared_by} · ${followersText(trip.followers)} · updated ${tripDate(trip.updated_at)}`;

  return el("li", { class: "trip-card" },
    el("h3", {}, trip.name),
    badges.length ? el("div", { class: "badges" }, ...badges) : null,
    el("p", { class: "trip-line" }, "Ride the ", el("strong", {}, trip.from.label),
      ", then catch the ", el("strong", {}, trip.to.label), "."),
    el("p", { class: "muted small" }, `Switch at ${trip.stop_name}`),
    tripVerdict(trip),
    trip.note ? el("p", { class: "trip-note" }, trip.note) : null,
    el("p", { class: "muted small" }, meta),
    el("div", { class: "trip-actions" }, ...actions));
}

function fillTrips(list, trips, emptyText) {
  list.replaceChildren(...(trips.length
    ? trips.map(tripCard)
    : [el("li", { class: "muted" }, emptyText)]));
}

// Draw the whole Trips screen for whoever is logged in (or nobody).
async function loadTrips() {
  const user = state.user;
  $("trips-login").hidden = Boolean(user);
  $("trips-mine-section").hidden = !user;
  showTripsMessage("");
  try {
    const sharedUrl = state.accessibleOnly ? "/api/trips/shared?accessible=1" : "/api/trips/shared";
    const [mine, shared] = await Promise.all([
      user ? apiRequest("/api/trips") : Promise.resolve({ mine: [], following: [] }),
      apiRequest(sharedUrl)]);
    if (user) {
      fillTrips($("trips-mine"), mine.mine,
        "No trips yet. Check a transfer, then choose \"Save this trip\".");
      fillTrips($("trips-following"), mine.following,
        "You don't follow any trips yet. Pick one from the shared list below.");
    }
    // The shared list leaves out trips already shown above: the rider's own and the ones they follow.
    const others = shared.trips.filter((t) => !t.is_owner && !t.following);
    fillTrips($("trips-shared"), others,
      shared.trips.length && !others.length ? "You already have every shared trip in your lists above." :
      state.accessibleOnly
        ? "No accessible trips have been shared yet."
        : "No trips have been shared yet. Be the first: save a trip and share it.");
  } catch (error) {
    showTripsMessage("Sorry, we couldn't load trips. Try again.");
  }
}

// ---------- "Save this trip" under a transfer result ----------

// What the transfer form currently has selected, in the shape the API wants.
function tripFromTransferForm() {
  const [fromRoute, fromHeadsign] = JSON.parse($("transfer-from").value);
  const [toRoute, toHeadsign] = JSON.parse($("transfer-to").value);
  return { stop_id: $("transfer-stop").value, from_route: fromRoute, from_headsign: fromHeadsign,
           to_route: toRoute, to_headsign: toHeadsign, accessible_only: state.accessibleOnly };
}

function tripSaveForm(panel) {
  const stopName = $("transfer-stop").selectedOptions[0]?.textContent || "";
  const fromRoute = ($("transfer-from").selectedOptions[0]?.textContent || "").split(" to ")[0];
  const toRoute = ($("transfer-to").selectedOptions[0]?.textContent || "").split(" to ")[0];
  const name = el("input", { type: "text", maxlength: "60", required: "",
    value: `${fromRoute} to ${toRoute} at ${stopName}`.slice(0, 60) });
  const note = el("textarea", { maxlength: "200", rows: "3",
    placeholder: "For example: the ramp is on the north side of the shelter" });
  const share = el("input", { type: "checkbox" });
  const message = el("p", { class: "notice", role: "status", hidden: "" });
  const form = el("form", { class: "stack trip-save" },
    el("label", {}, "Trip name", name),
    el("label", {}, "Note for riders (optional)", note),
    el("label", { class: "checkbox small" }, share, "Share with other riders"),
    el("p", { class: "muted small" }, "Shared trips show your username. You can stop sharing at any time."),
    el("button", { class: "primary", type: "submit" }, "Save trip"),
    message);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const trip = await apiRequest("/api/trips", "POST",
        { ...tripFromTransferForm(), name: name.value, note: note.value, shared: share.checked });
      state.tripContext = trip;
      panel.replaceChildren(el("p", { class: "notice", role: "status" },
        trip.shared ? `Saved and shared "${trip.name}". ` : `Saved "${trip.name}". `,
        el("button", { class: "link-button", type: "button", onclick: () => showScreen("trips") },
          "See my trips")));
    } catch (error) {
      message.textContent = error.message;
      message.hidden = false;
    }
  });
  panel.replaceChildren(form);
  name.focus();
  name.select();
}

// Called by renderTransferResult (transfers.js): the panel shown under every result.
function tripSavePanel() {
  const panel = el("div", { class: "trip-panel" });
  if (!state.user) {
    panel.append(el("p", { class: "muted small" }, "Take this trip often? ",
      el("button", { class: "link-button", type: "button", onclick: () => showScreen("profile") },
        "Log in to save and share it.")));
    return panel;
  }
  const context = state.tripContext;
  const now = tripFromTransferForm();
  const changed = context && (context.stop_id !== now.stop_id
    || context.from.route_id !== now.from_route || context.from.headsign !== now.from_headsign
    || context.to.route_id !== now.to_route || context.to.headsign !== now.to_headsign
    || context.accessible_only !== now.accessible_only);
  if (context && changed) {
    // Opened from one of the rider's own trips and then changed: offer to update it.
    panel.append(el("button", { class: "primary", type: "button", onclick: async () => {
      try {
        const trip = await apiRequest(`/api/trips/${context.id}`, "PATCH", now);
        state.tripContext = trip;
        panel.replaceChildren(el("p", { class: "notice", role: "status" },
          trip.followers
            ? `Updated "${trip.name}". ${followersText(trip.followers)} and will see the change.`
            : `Updated "${trip.name}".`));
      } catch (error) {
        panel.append(el("p", { class: "notice", role: "status" }, error.message));
      }
    } }, `Update "${context.name}" to these buses`));
  }
  if (!context || changed) {
    panel.append(el("button", { class: "secondary", type: "button", onclick: () => tripSaveForm(panel) },
      context ? "Save as a new trip" : "Save this trip"));
  } else {
    panel.append(el("p", { class: "muted small" }, `This is your saved trip "${context.name}".`));
  }
  return panel;
}

function wireTrips() {
  // Logging in or out changes what the screen shows.
  document.addEventListener("auth-changed", () => {
    state.tripContext = null;
    if (!$("screen-trips").hidden) loadTrips();
  });
  // Opening the transfer check from the tab bar or a stop is a fresh check, not an edit.
  document.querySelectorAll('[data-tab="transfers"]').forEach((button) =>
    button.addEventListener("click", () => { state.tripContext = null; }, true));
}

wireTrips();
