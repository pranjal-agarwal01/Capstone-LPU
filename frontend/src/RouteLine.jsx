const STOPS = ["Category type", "Master category", "Category", "Sub category"];

// The request's path through the RMS form, drawn as a line with four stops.
// Empty stops stay hollow until the router (or the student) fills them in.
export default function RouteLine({ path, tone = "route" }) {
  return (
    <ol className={`route-line tone-${tone}`} aria-label="Where this request will be filed">
      {STOPS.map((label, i) => {
        const value = path?.[i];
        return (
          <li key={label} className={value ? "filled" : ""}>
            <span className="stop" aria-hidden="true" />
            <span className="stop-label">{label}</span>
            <span className="stop-value">{value || "Not decided yet"}</span>
          </li>
        );
      })}
    </ol>
  );
}

// A request's journey between desks, for the staff console.
export function Journey({ events }) {
  const stops = events.filter((e) => e.to_desk); // filed and moved; resolved and escalated stay put
  return (
    <ol className="journey" aria-label="Desks this request has been at">
      {stops.map((e) => (
        <li key={e.id} data-kind={e.kind}>
          <span className="stop" aria-hidden="true" />
          <span translate="no">{e.to_desk}</span>
        </li>
      ))}
    </ol>
  );
}
