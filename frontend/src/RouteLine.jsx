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

// A request's journey between desks: the person at each one when we know them, else the desk code.
export function Journey({ events, names = {} }) {
  const stops = events.filter((e) => e.to_desk); // filed and moved; resolved and escalated stay put
  return (
    <ol className="journey" aria-label="Who this request has been with">
      {stops.map((e) => (
        <li key={e.id} data-kind={e.kind}>
          <span className="stop" aria-hidden="true" />
          <span translate="no" title={e.to_desk}>{names[e.to_desk] || e.to_desk}</span>
        </li>
      ))}
    </ol>
  );
}
