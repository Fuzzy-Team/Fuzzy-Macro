// The live boost tracker's rows, drawn the same way in the Tools tab and the pop-out window (tracker.html).
// A row is { key, label, status, detail, elapsed, remaining, estimated } from live_buffs.py.

function formatTrackerTime(seconds) {
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  return minutes ? `${minutes}:${String(total % 60).padStart(2, "0")}` : `${total}s`;
}

function boostTrackerRowText(row) {
  switch (row.status) {
    case "active": {
      const parts = [row.detail];
      if (row.remaining !== null) parts.push(`${formatTrackerTime(row.remaining)} left (est.)`);
      else if (row.elapsed !== null) parts.push(`up ${formatTrackerTime(row.elapsed)}`);
      return parts.filter(Boolean).join(" · ") || "On";
    }
    case "ready":
      return "Ready";
    case "cooldown":
      return `Cooldown ${formatTrackerTime(row.remaining)} (est.)`;
    case "inactive":
      return "Not seen";
    default:
      return "Unknown";
  }
}

// Only the rows change between polls, so the list is rebuilt in place.
function renderBoostTrackerRows(list, status) {
  list.replaceChildren(
    ...(status.items || []).map((row) => {
      const item = document.createElement("li");
      item.className = `boost-tracker-row ${row.status}`;
      const label = document.createElement("span");
      label.textContent = row.label;
      const value = document.createElement("strong");
      value.textContent = boostTrackerRowText(row);
      item.append(label, value);
      return item;
    })
  );
}
