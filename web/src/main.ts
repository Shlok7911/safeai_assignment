interface Kpi {
  id: string;
  label: string;
  display: string;
  comparison: string;
  delta_display: string;
  tone: string;
  detail: string;
}

interface TableRow {
  service?: string;
  region?: string;
  date?: string;
  date_display?: string;
  requests: number;
  requests_display: string;
  errors?: number;
  errors_display?: string;
  error_rate: number | null;
  error_rate_display: string;
  error_rate_delta?: number | null;
  delta_display?: string;
  delta_tone?: string;
  p95_ms: number | null;
  p95_display: string;
  cost_usd: number | null;
  cost_display: string;
}

interface SeriesPoint {
  date: string;
  error_rate: number | null;
  requests: number;
  in_recent: boolean;
}

interface Briefing {
  title: string;
  dek: string;
  headline_tone: string;
  header_note: string;
  kpis: Kpi[];
  kpi_scope: string;
  callout: { service: string } | null;
  context: string | null;
  table_mode: "services" | "days";
  table: TableRow[];
  series: SeriesPoint[];
  series_label: string;
  services: string[];
  data_start: string | null;
  data_end: string | null;
  notes: string[];
  source_rows: number;
  rows: number;
  comparison: { recent_end: string | null };
}

interface ViewState {
  service: string;
  start: string;
  end: string;
  q: string;
  field: string;
  sortKey: string;
  sortDir: "asc" | "desc";
}

const FILTERS: Record<Briefing["table_mode"], { value: string; label: string }[]> = {
  services: [
    { value: "service", label: "Service" },
    { value: "region", label: "Region" },
    { value: "requests", label: "Requests" },
    { value: "error_rate", label: "Error rate" },
    { value: "error_rate_delta", label: "Vs prior" },
    { value: "p95_ms", label: "p95" },
    { value: "cost_usd", label: "Spend" },
  ],
  days: [
    { value: "date", label: "Date" },
    { value: "requests", label: "Requests" },
    { value: "errors", label: "Errors" },
    { value: "error_rate", label: "Error rate" },
    { value: "p95_ms", label: "p95" },
    { value: "cost_usd", label: "Cost" },
  ],
};

const state: ViewState = {
  service: "all",
  start: "",
  end: "",
  q: "",
  field: "service",
  sortKey: "error_rate_delta",
  sortDir: "desc",
};

let latest: Briefing | null = null;
let errorMessage = "";
let requestId = 0;

const root = document.querySelector("#app");
if (!(root instanceof HTMLElement)) {
  throw new Error("Missing #app");
}
const app: HTMLElement = root;

document.addEventListener("change", onChange);
document.addEventListener("submit", (event) => event.preventDefault());
document.addEventListener("click", onClick);

void load();

async function load(): Promise<void> {
  const id = ++requestId;
  const params = new URLSearchParams();
  if (state.service !== "all") params.set("service", state.service);
  if (state.start) params.set("start", state.start);
  if (state.end) params.set("end", state.end);

  try {
    const response = await fetch(`/api/briefing?${params.toString()}`);
    const body: unknown = await response.json().catch(() => null);
    if (id !== requestId) return;
    if (!response.ok) {
      errorMessage = detailOf(body) ?? "Could not load the briefing.";
      render();
      return;
    }
    if (!isBriefing(body)) {
      errorMessage = "The briefing came back in an unexpected shape.";
      render();
      return;
    }
    errorMessage = "";
    latest = body;
    if (!state.start && body.data_start && body.data_end) {
      state.start = body.data_start;
      state.end = body.data_end;
    }
    document.title = `${body.title} · Morning briefing`;
    render();
  } catch {
    if (id !== requestId) return;
    errorMessage = "The briefing API is not responding.";
    render();
  }
}

function onChange(event: Event): void {
  const target = event.target;
  if (target instanceof HTMLSelectElement && target.name === "field") {
    state.field = target.value;
    state.q = "";
    render();
    return;
  }
  if (target instanceof HTMLSelectElement && target.name === "choice") {
    state.q = target.value;
    render();
    return;
  }
  if (target instanceof HTMLSelectElement && target.name === "service") {
    state.service = target.value || "all";
    void load();
    return;
  }
  if (target instanceof HTMLInputElement && (target.name === "start" || target.name === "end")) {
    state[target.name] = target.value;
    void load();
  }
}

function onClick(event: Event): void {
  const target = event.target;
  if (!(target instanceof Element)) return;
  const serviceButton = target.closest("button[data-service]");
  if (serviceButton instanceof HTMLButtonElement) {
    const next = serviceButton.dataset.service || "all";
    if (next === state.service) return;
    const nextMode = next === "all" ? "services" : "days";
    state.q = "";
    if (!FILTERS[nextMode].some((item) => item.value === state.field)) {
      state.field = FILTERS[nextMode][0].value;
    }
    state.service = next;
    void load();
    return;
  }
  const button = target.closest("button[data-sort]");
  if (!(button instanceof HTMLButtonElement)) return;
  const key = button.dataset.sort;
  if (!key) return;
  if (state.sortKey === key) {
    state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
  } else {
    state.sortKey = key;
    state.sortDir = key === "service" || key === "date" ? "asc" : "desc";
  }
  render();
}

function render(): void {
  const active = document.activeElement;
  const activeName = active instanceof HTMLInputElement || active instanceof HTMLSelectElement
    ? active.name
    : "";
  const caret = active instanceof HTMLInputElement ? active.selectionStart : null;

  app.innerHTML = latest ? page(latest) : fallback();

  if (!activeName) return;
  const next = app.querySelector(`[name="${CSS.escape(activeName)}"]`);
  if (next instanceof HTMLInputElement || next instanceof HTMLSelectElement) {
    next.focus();
    if (next instanceof HTMLInputElement && caret !== null) {
      next.setSelectionRange(caret, caret);
    }
  }
}

function page(briefing: Briefing): string {
  const sorted = sortRows(briefing);
  return `
    ${sidebar(briefing)}
    <main class="wrap">
      ${header(briefing)}
      <div class="body">
        <p class="header-note"><span class="star" aria-hidden="true">*</span>${esc(briefing.header_note)}</p>
        <h1>${briefing.headline_tone === "worse" ? '<span class="mark" aria-hidden="true"></span>' : ""}${esc(briefing.title)}</h1>
        <p class="dek">${esc(briefing.dek)}</p>
        ${errorMessage ? `<p class="error" role="alert">${esc(errorMessage)}</p>` : ""}
        <p class="scope">${esc(briefing.kpi_scope)}</p>
        <section class="kpis" aria-label="Decision numbers">
          ${briefing.kpis.map(kpi).join("")}
        </section>
        ${briefing.context ? `<p class="context">${esc(briefing.context)}</p>` : ""}
        <section class="panel" aria-label="Evidence">
          ${chart(briefing)}
          ${table(briefing, sorted)}
        </section>
        ${notes(briefing)}
      </div>
    </main>
  `;
}

function sidebar(briefing: Briefing): string {
  const items = [{ name: "All services", value: "all" }]
    .concat(briefing.services.map((name) => ({ name, value: name })))
    .map((item) => {
      const current = state.service === item.value;
      return `<button type="button" data-service="${esc(item.value)}"${current ? ' aria-current="true"' : ""}><span class="mark" aria-hidden="true"></span>${esc(item.name)}</button>`;
    })
    .join("");
  return `
    <aside class="side">
      <div class="side-head">
        <p class="kicker">Morning briefing</p>
      </div>
      <nav aria-label="Services">
        <p class="side-label">Services</p>
        ${items}
      </nav>
    </aside>
  `;
}

function header(briefing: Briefing): string {
  const field = effectiveField(briefing.table_mode);
  const picked = selectedChoice(briefing);
  const columns = FILTERS[briefing.table_mode]
    .map((item) => option(item.value, item.label, item.value === field))
    .join("");
  const values = choiceOptions(briefing, field)
    .map((item) => option(item.value, item.label, item.value === picked))
    .join("");
  return `
    <header class="top">
      <form id="filters">
        <label>From
          <input type="date" name="start" required value="${esc(state.start)}" min="${esc(briefing.data_start ?? "")}" max="${esc(briefing.data_end ?? "")}">
        </label>
        <label>To
          <input type="date" name="end" required value="${esc(state.end)}" min="${esc(briefing.data_start ?? "")}" max="${esc(briefing.data_end ?? "")}">
        </label>
        <label>Filter
          <span class="search">
            <select name="field" aria-label="Column to filter">${columns}</select>
            <select name="choice" aria-label="Value to filter">${values}</select>
          </span>
        </label>
      </form>
    </header>
  `;
}

function option(value: string, label: string, selected: boolean): string {
  return `<option value="${esc(value)}"${selected ? " selected" : ""}>${esc(label)}</option>`;
}

function kpi(item: Kpi): string {
  return `
    <article class="kpi">
      <div class="label">${esc(item.label)}</div>
      <p class="value">${esc(item.display)}</p>
      <p class="delta tone-${esc(item.tone)}">${esc(item.delta_display)} <span class="tone-flat">· ${esc(item.comparison)}</span></p>
      <p class="detail">${esc(item.detail)}</p>
    </article>
  `;
}

function chart(briefing: Briefing): string {
  const series = briefing.series.filter((point): point is SeriesPoint & { error_rate: number } =>
    point.error_rate !== null && /^\d{4}-\d{2}-\d{2}$/.test(point.date)
  );
  const caption = `${briefing.series_label}. The shaded band is the latest window, which is what the numbers use.`;
  if (series.length < 2) {
    return `<figure class="chart"><figcaption>${esc(caption)}</figcaption><p class="empty">Not enough days to draw.</p></figure>`;
  }

  const width = 720;
  const height = 196;
  const pad = { l: 48, r: 12, t: 16, b: 28 };
  const innerW = width - pad.l - pad.r;
  const innerH = height - pad.t - pad.b;
  const maxRate = Math.max(...series.map((point) => point.error_rate), 0.005) * 1.12;
  const step = innerW / (series.length - 1);
  const x = (index: number) => pad.l + index * step;
  const y = (rate: number) => pad.t + (1 - rate / maxRate) * innerH;

  const firstRecent = series.findIndex((point) => point.in_recent);
  const band = firstRecent >= 0
    ? `<rect x="${(x(firstRecent) - step / 2).toFixed(1)}" y="${pad.t}" width="${(width - pad.r - (x(firstRecent) - step / 2)).toFixed(1)}" height="${innerH.toFixed(1)}" fill="#f6e6e1"></rect>`
    : "";

  const coords = series.map((point, index) => `${x(index).toFixed(1)},${y(point.error_rate).toFixed(1)}`);
  const rising = firstRecent > 0 && series[series.length - 1].error_rate > series[firstRecent].error_rate;
  const stroke = `fill="none" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"`;
  const line = `<polyline ${stroke} stroke="#1a1814" points="${(rising ? coords.slice(0, firstRecent + 1) : coords).join(" ")}"></polyline>`;
  const recentLine = rising
    ? `<polyline ${stroke} stroke="#8e2f2a" points="${coords.slice(firstRecent).join(" ")}"></polyline>`
    : "";

  const dots = series.map((point, index) => {
    const recentDot = point.in_recent && rising;
    const fill = recentDot ? "#8e2f2a" : "#1a1814";
    return `<circle cx="${x(index).toFixed(1)}" cy="${y(point.error_rate).toFixed(1)}" r="2.4" fill="${fill}" stroke="#f7f4ee" stroke-width="1.5" vector-effect="non-scaling-stroke"><title>${esc(shortDate(point.date))}, ${esc(percent(point.error_rate))}, ${esc(point.requests.toLocaleString("en-US"))} requests</title></circle>`;
  }).join("");

  const yTop = percent(maxRate);
  const yMid = percent(maxRate / 2);
  const labels = [
    labelAt(series[0], x(0), height),
    labelAt(series[Math.floor(series.length / 2)], x(Math.floor(series.length / 2)), height),
    labelAt(series[series.length - 1], x(series.length - 1), height),
  ].join("");

  const described = `${briefing.series_label}. ${shortDate(series[0].date)} ${percent(series[0].error_rate)} through ${shortDate(series[series.length - 1].date)} ${percent(series[series.length - 1].error_rate)}.`;

  return `
    <figure class="chart">
      <figcaption>${esc(caption)}</figcaption>
      <svg class="chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(described)}">
        ${band}
        <line x1="${pad.l}" y1="${(pad.t + innerH).toFixed(1)}" x2="${width - pad.r}" y2="${(pad.t + innerH).toFixed(1)}" stroke="#d4cdc0" stroke-width="1" vector-effect="non-scaling-stroke"></line>
        <line x1="${pad.l}" y1="${y(maxRate / 2).toFixed(1)}" x2="${width - pad.r}" y2="${y(maxRate / 2).toFixed(1)}" stroke="#d4cdc0" stroke-width="1" stroke-dasharray="3 4" vector-effect="non-scaling-stroke"></line>
        <text x="${pad.l - 8}" y="${(pad.t + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#5e584f">${esc(yTop)}</text>
        <text x="${pad.l - 8}" y="${(y(maxRate / 2) + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#5e584f">${esc(yMid)}</text>
        ${line}
        ${recentLine}
        ${dots}
        ${labels}
      </svg>
    </figure>
  `;
}

function labelAt(point: SeriesPoint, xPos: number, height: number): string {
  const anchor = xPos < 80 ? "start" : xPos > 640 ? "end" : "middle";
  return `<text x="${xPos.toFixed(1)}" y="${height - 8}" text-anchor="${anchor}" font-size="11" fill="#5e584f">${esc(shortDate(point.date))}</text>`;
}

function table(briefing: Briefing, rows: TableRow[]): string {
  const { key, dir } = effectiveSort(briefing.table_mode);
  const heading = briefing.table_mode === "days"
    ? `${state.service}, day by day`
    : "By service";
  const note = briefing.table_mode === "days"
    ? "Each row is a day in the latest window."
    : "The table is the latest window. Sort a column to reorder it.";
  if (rows.length === 0) {
    const empty = selectedChoice(briefing)
      ? "Nothing in the table matches that."
      : "Nothing in this window.";
    return `<h2 class="sr-only">${esc(heading)}</h2><p class="empty">${esc(empty)}</p>`;
  }

  const head = briefing.table_mode === "days"
    ? [
        col("date", "Date", false, key, dir),
        col("requests", "Requests", true, key, dir),
        col("errors", "Errors", true, key, dir),
        col("error_rate", "Error rate", true, key, dir),
        col("p95_ms", "p95", true, key, dir),
        col("cost_usd", "Cost", true, key, dir),
      ]
    : [
        col("service", "Service", false, key, dir),
        col("requests", "Requests", true, key, dir),
        col("error_rate", "Error rate", true, key, dir),
        col("error_rate_delta", "Vs prior", true, key, dir),
        col("p95_ms", "p95", true, key, dir),
        col("cost_usd", "Spend", true, key, dir),
      ];

  const body = rows.map((row) => briefing.table_mode === "days" ? dayRow(row, briefing) : serviceRow(row, briefing)).join("");
  return `
    <div class="table-wrap">
      <table>
        <caption class="sr-only">${esc(heading)}. ${esc(note)}</caption>
        <thead><tr>${head.join("")}</tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>
    <p class="table-note">${esc(note)}</p>
  `;
}

function serviceRow(row: TableRow, briefing: Briefing): string {
  const focus = briefing.callout && row.service === briefing.callout.service;
  return `
    <tr class="${focus ? "focus" : ""}">
      <td class="service"><span class="name">${esc(row.service ?? "")}</span><span class="region">${esc(row.region ?? "")}</span></td>
      <td class="num">${esc(row.requests_display)}</td>
      <td class="num">${esc(row.error_rate_display)}</td>
      <td class="num tone-${esc(row.delta_tone ?? "flat")}">${esc(row.delta_display ?? "\u2014")}</td>
      <td class="num">${esc(row.p95_display)}</td>
      <td class="num">${esc(row.cost_display)}</td>
    </tr>
  `;
}

function dayRow(row: TableRow, briefing: Briefing): string {
  const latestDay = row.date === briefing.comparison.recent_end;
  return `
    <tr class="${latestDay ? "latest" : ""}">
      <td>${esc(row.date_display ?? "")}</td>
      <td class="num">${esc(row.requests_display)}</td>
      <td class="num">${esc(row.errors_display ?? "")}</td>
      <td class="num">${esc(row.error_rate_display)}</td>
      <td class="num">${esc(row.p95_display)}</td>
      <td class="num">${esc(row.cost_display)}</td>
    </tr>
  `;
}

function col(key: string, label: string, numeric: boolean, active: string, dir: "asc" | "desc"): string {
  const sorted = key === active ? (dir === "asc" ? "ascending" : "descending") : "none";
  const mark = key === active ? (dir === "asc" ? " \u2191" : " \u2193") : "";
  return `<th class="${numeric ? "num" : ""}" aria-sort="${sorted}"><button type="button" data-sort="${esc(key)}">${esc(label)}${mark}</button></th>`;
}

function notes(briefing: Briefing): string {
  const items = briefing.notes.map((note) => `<li>${esc(note)}</li>`).join("");
  return `
    <details>
      <summary>How these numbers were cleaned (${briefing.notes.length})</summary>
      <ul>${items}</ul>
      <p>${esc(String(briefing.source_rows))} source rows, ${esc(String(briefing.rows))} after cleaning.</p>
    </details>
  `;
}

function fallback(): string {
  return `
    <p class="kicker">Morning briefing</p>
    ${errorMessage ? `<p class="error" role="alert">${esc(errorMessage)}</p>` : "<p>Loading the latest window…</p>"}
  `;
}

function sortRows(briefing: Briefing): TableRow[] {
  const { key, dir } = effectiveSort(briefing.table_mode);
  return filterRows(briefing).sort((a, b) => compare(a, b, key, dir));
}

function filterRows(briefing: Briefing): TableRow[] {
  const field = effectiveField(briefing.table_mode);
  const choice = selectedChoice(briefing);
  if (!choice) return [...briefing.table];
  return briefing.table.filter((row) => rowMatches(briefing.table_mode, field, choice, row));
}

function selectedChoice(briefing: Briefing): string {
  const field = effectiveField(briefing.table_mode);
  const options = choiceOptions(briefing, field);
  return options.some((item) => item.value === state.q) ? state.q : "";
}

function choiceOptions(briefing: Briefing, field: string): { value: string; label: string }[] {
  const any = { value: "", label: "Any" };
  if (field === "service" || field === "region" || field === "date") {
    return [any, ...distinctChoices(briefing.table, field)];
  }
  if (field === "error_rate_delta") {
    return [
      any,
      { value: "worse", label: "Got worse" },
      { value: "flat", label: "About the same" },
      { value: "better", label: "Got better" },
    ];
  }
  return [any, ...bands(briefing.table_mode, field)];
}

function distinctChoices(rows: TableRow[], field: string): { value: string; label: string }[] {
  const seen = new Map<string, string>();
  for (const row of rows) {
    if (field === "service" && row.service) seen.set(row.service, row.service);
    if (field === "date" && row.date) seen.set(row.date, row.date_display ?? row.date);
    if (field === "region" && row.region) {
      for (const part of row.region.split(",")) {
        const name = part.trim();
        if (name) seen.set(name, name);
      }
    }
  }
  const items = [...seen].map(([value, label]) => ({ value, label }));
  if (field === "region") items.sort((a, b) => a.label.localeCompare(b.label));
  return items;
}

interface Band {
  value: string;
  label: string;
  test: (row: TableRow) => boolean;
}

function bands(mode: Briefing["table_mode"], field: string): Band[] {
  if (field === "error_rate") {
    return mode === "days"
      ? [
          band("under-2", "Under 2%", (row) => inRange(row.error_rate, null, 0.02)),
          band("2-to-3", "2% to 3%", (row) => inRange(row.error_rate, 0.02, 0.03)),
          band("over-3", "Over 3%", (row) => inRange(row.error_rate, 0.03, null)),
        ]
      : [
          band("under-0.5", "Under 0.5%", (row) => inRange(row.error_rate, null, 0.005)),
          band("0.5-to-1", "0.5% to 1%", (row) => inRange(row.error_rate, 0.005, 0.01)),
          band("over-1", "Over 1%", (row) => inRange(row.error_rate, 0.01, null)),
        ];
  }
  if (field === "requests") {
    return mode === "days"
      ? [
          band("under-200k", "Under 200k", (row) => inRange(row.requests, null, 200_000)),
          band("over-200k", "200k and over", (row) => inRange(row.requests, 200_000, null)),
        ]
      : [
          band("under-500k", "Under 500k", (row) => inRange(row.requests, null, 500_000)),
          band("500k-to-1m", "500k to 1M", (row) => inRange(row.requests, 500_000, 1_000_000)),
          band("over-1m", "Over 1M", (row) => inRange(row.requests, 1_000_000, null)),
        ];
  }
  if (field === "errors") {
    return [
      band("under-5k", "Under 5k", (row) => inRange(row.errors, null, 5_000)),
      band("5k-to-8k", "5k to 8k", (row) => inRange(row.errors, 5_000, 8_000)),
      band("over-8k", "Over 8k", (row) => inRange(row.errors, 8_000, null)),
    ];
  }
  if (field === "p95_ms") {
    return mode === "days"
      ? [
          band("under-1s", "Under 1 s", (row) => inRange(row.p95_ms, null, 1_000)),
          band("1-to-1.2s", "1 to 1.2 s", (row) => inRange(row.p95_ms, 1_000, 1_200)),
          band("over-1.2s", "Over 1.2 s", (row) => inRange(row.p95_ms, 1_200, null)),
        ]
      : [
          band("under-200ms", "Under 200 ms", (row) => inRange(row.p95_ms, null, 200)),
          band("200-to-500ms", "200 to 500 ms", (row) => inRange(row.p95_ms, 200, 500)),
          band("over-500ms", "Over 500 ms", (row) => inRange(row.p95_ms, 500, null)),
        ];
  }
  if (field === "cost_usd") {
    return mode === "days"
      ? [
          band("under-100", "Under $100", (row) => inRange(row.cost_usd, null, 100)),
          band("over-100", "$100 and over", (row) => inRange(row.cost_usd, 100, null)),
        ]
      : [
          band("under-400", "Under $400", (row) => inRange(row.cost_usd, null, 400)),
          band("400-to-700", "$400 to $700", (row) => inRange(row.cost_usd, 400, 700)),
          band("over-700", "Over $700", (row) => inRange(row.cost_usd, 700, null)),
        ];
  }
  return [];
}

function band(value: string, label: string, test: (row: TableRow) => boolean): Band {
  return { value, label, test };
}

function inRange(value: number | null | undefined, min: number | null, max: number | null): boolean {
  if (value === null || value === undefined) return false;
  if (min !== null && value < min) return false;
  if (max !== null && value >= max) return false;
  return true;
}

function rowMatches(mode: Briefing["table_mode"], field: string, choice: string, row: TableRow): boolean {
  if (field === "service") return row.service === choice;
  if (field === "date") return row.date === choice;
  if (field === "region") {
    return (row.region ?? "").split(",").some((part) => part.trim() === choice);
  }
  if (field === "error_rate_delta") return (row.delta_tone ?? "flat") === choice;
  const match = bands(mode, field).find((item) => item.value === choice);
  return match ? match.test(row) : true;
}

function effectiveField(mode: Briefing["table_mode"]): string {
  const allowed = FILTERS[mode].map((item) => item.value);
  if (allowed.includes(state.field)) return state.field;
  return allowed[0];
}

function effectiveSort(mode: Briefing["table_mode"]): { key: string; dir: "asc" | "desc" } {
  const dayKeys = ["date", "requests", "errors", "error_rate", "p95_ms", "cost_usd"];
  const serviceKeys = ["service", "requests", "error_rate", "error_rate_delta", "p95_ms", "cost_usd"];
  const allowed = mode === "days" ? dayKeys : serviceKeys;
  if (!allowed.includes(state.sortKey)) {
    return mode === "days"
      ? { key: "date", dir: "asc" }
      : { key: "error_rate_delta", dir: "desc" };
  }
  return { key: state.sortKey, dir: state.sortDir };
}

function compare(a: TableRow, b: TableRow, key: string, dir: "asc" | "desc"): number {
  const av = raw(a, key);
  const bv = raw(b, key);
  const aMissing = av === null || av === undefined || av === "";
  const bMissing = bv === null || bv === undefined || bv === "";
  if (aMissing && bMissing) return 0;
  if (aMissing) return 1;
  if (bMissing) return -1;
  let result = 0;
  if (typeof av === "number" && typeof bv === "number") result = av - bv;
  else result = String(av).localeCompare(String(bv));
  return dir === "asc" ? result : -result;
}

function raw(row: TableRow, key: string): string | number | null | undefined {
  switch (key) {
    case "service": return row.service;
    case "date": return row.date;
    case "requests": return row.requests;
    case "errors": return row.errors;
    case "error_rate": return row.error_rate;
    case "error_rate_delta": return row.error_rate_delta;
    case "p95_ms": return row.p95_ms;
    case "cost_usd": return row.cost_usd;
    default: return null;
  }
}

function shortDate(isoDate: string): string {
  const [, monthText, dayText] = isoDate.split("-");
  const month = Number(monthText);
  const day = Number(dayText);
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  if (!month || !day || month > 12) return isoDate;
  return `${day} ${months[month - 1]}`;
}

function percent(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

function esc(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function detailOf(body: unknown): string | null {
  if (!body || typeof body !== "object" || !("detail" in body)) return null;
  const detail = (body as { detail: unknown }).detail;
  return typeof detail === "string" ? detail : null;
}

function isBriefing(body: unknown): body is Briefing {
  if (!body || typeof body !== "object") return false;
  const record = body as Partial<Briefing>;
  return typeof record.title === "string"
    && typeof record.dek === "string"
    && Array.isArray(record.kpis)
    && Array.isArray(record.table)
    && Array.isArray(record.series)
    && Array.isArray(record.services)
    && Array.isArray(record.notes);
}
