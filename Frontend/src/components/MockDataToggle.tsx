// Dev/mock-only control (break-ui): switch the mock API between demo, worst-case and empty data.
// Rendered only when VITE_MOCK_API=true; never part of the product UI.
const OPTIONS = [
  { id: "demo", label: "Demo data" },
  { id: "worst", label: "Worst case" },
  { id: "empty", label: "Empty" },
] as const;

export default function MockDataToggle() {
  const current = sessionStorage.getItem("vakriti.mock.data") ?? "demo";
  function pick(id: string) {
    const url = new URL(window.location.href);
    url.searchParams.set("data", id);
    window.location.assign(url.toString());
  }
  return (
    <div className="mock-toggle" role="radiogroup" aria-label="Mock data set (development only)">
      {OPTIONS.map((o) => (
        <button key={o.id} type="button" role="radio" aria-checked={current === o.id} className={current === o.id ? "on" : ""} onClick={() => pick(o.id)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
