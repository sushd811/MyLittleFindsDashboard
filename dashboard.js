const get = id => document.getElementById(id);
const dateFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata", hourCycle: "h23" });
let feed;

function ist(value) {
  return value ? dateFormat.format(new Date(value)) + " IST" : "—";
}

function nextRefresh() {
  const now = new Date();
  const start = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const runs = [150, 450, 990].map(minute => start + minute * 60000);
  get("next").textContent = ist(runs.find(run => run > now) ?? runs[0] + 86400000);
}

function element(tag, text, css) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (css) node.className = css;
  return node;
}

function link(title, url) {
  const node = element("a", title);
  if (typeof url === "string" && url.startsWith("https://")) node.href = url;
  return node;
}

function renderRecords() {
  if (!feed) return;
  const search = get("search").value.trim().toLowerCase();
  const matches = feed.records.filter(item =>
    (!get("platform").value || item.source === get("platform").value) &&
    (!get("kind").value || item.kind === get("kind").value) &&
    [item.title, item.source, item.kind, item.summary].join(" ").toLowerCase().includes(search)
  ).sort((a, b) => b.updated.localeCompare(a.updated));
  get("count").textContent = matches.length + (matches.length === 1 ? " record" : " records");
  get("list").replaceChildren(...matches.map(item => {
    const row = element("li", "");
    row.append(element("span", item.source + " · " + item.kind, "badge"),
      link(item.title, item.url), element("span", item.summary),
      element("small", (item.published ? "Published " + ist(item.published) + " · " : "") + "Updated " + ist(item.updated)));
    return row;
  }));
}

function render() {
  const errors = Object.values(feed.sources).filter(item => item.error).length;
  const overdue = feed.lastAttempt && Date.now() - Date.parse(feed.lastAttempt) > 12 * 3600000;
  get("products").textContent = feed.records.filter(row => row.kind === "Product").length;
  get("videos").textContent = feed.records.filter(row => row.kind === "Video").length;
  get("last").textContent = ist(feed.lastSuccess);
  const status = [overdue && "Refresh overdue.",
    errors ? errors + " source check(s) failed." : feed.lastAttempt ? "Public sources verified." : "Awaiting first refresh."].filter(Boolean);
  get("sync").textContent = status.join(" ");
  get("sync").classList.toggle("error", Boolean(overdue || errors));
  get("events").replaceChildren(...feed.events.slice(0, 8).map(event => {
    const row = element("li", "");
    row.append(element("span", event.type + " · " + event.source, "badge"), link(event.title, event.url), element("small", ist(event.date)));
    return row;
  }));
  if (!feed.events.length) get("events").append(element("li", "No changes recorded yet."));
  get("source-list").replaceChildren(...Object.entries(feed.sources).map(([name, info]) => {
    const card = element("article", "", "source");
    const status = info.error || (name === "YouTube" ? info.count + " uploads in recent feed" : "Public source verified");
    card.append(link(name, info.url), element("p", status, info.error ? "error" : ""),
      element("small", "Checked " + ist(info.lastAttempt)), document.createElement("br"),
      element("small", "Last success " + ist(info.lastSuccess)));
    return card;
  }));
  renderRecords();
}

async function loadFeed() {
  try {
    const response = await fetch("./feed.json", { cache: "no-store" });
    if (!response.ok) throw new Error("Feed unavailable");
    const received = await response.json();
    if (!Array.isArray(received.records) || !Array.isArray(received.events) || !received.sources) {
      throw new Error("Invalid feed");
    }
    feed = received;
    render();
  } catch {
    get("sync").textContent = "Feed unavailable. Try refreshing the page.";
    get("sync").classList.add("error");
  }
}

get("search").addEventListener("input", renderRecords);
get("platform").addEventListener("change", renderRecords);
get("kind").addEventListener("change", renderRecords);
nextRefresh();
loadFeed();
setInterval(() => { nextRefresh(); loadFeed(); }, 5 * 60000);
