"use strict";

const PAGE_SIZE = 50;
// Google Drive cannot scan files over 100 MB for viruses and asks before downloading them.
const DRIVE_CONFIRM_BYTES = 100e6;
const DIFFICULTIES = ["beginner", "normal", "hyper", "another", "insane"];
const FIELDS = ["q", "event", "keys", "bpmMin", "bpmMax", "levelMin", "levelMax"];
const $ = (id) => document.getElementById(id);
let songs = [];
let matches = [];
let shown = 0;
let sort = { by: "title", down: false };

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Text in its original language. Kana and Hangul pick the matching font; otherwise
// lang="" only stops the text being treated as English.
function original(tag, className, text) {
  const node = element(tag, className, text);
  node.lang = /[\u3040-\u30ff]/.test(text) ? "ja" : /[\uac00-\ud7a3]/.test(text) ? "ko" : "";
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

const countSongs = (count) => `${count} ${count === 1 ? "song" : "songs"}`;

// Full-width and half-width forms, and upper and lower case, count as the same.
const normalize = (text) => text.normalize("NFKC").toLowerCase();

function prepare(song) {
  const parts = [song, ...song.charts].flatMap((s) => [s.title, s.subtitle, s.artist, s.genre]);
  song.searchText = normalize([...new Set(parts.filter(Boolean))].join("\n"));
}

function readFilters() {
  const filters = { words: normalize($("q").value).split(/\s+/).filter(Boolean), event: $("event").value };
  for (const id of FIELDS.slice(2)) filters[id] = $(id).value === "" ? null : Number($(id).value);
  return filters;
}

// One chart has to meet the key, level and BPM filters together.
function chartMatches(chart, f) {
  if (f.keys !== null && chart.keys !== f.keys) return false;
  if (f.levelMin !== null && (chart.level === null || chart.level < f.levelMin)) return false;
  if (f.levelMax !== null && (chart.level === null || chart.level > f.levelMax)) return false;
  if (f.bpmMin !== null && (chart.bpmMax === null || chart.bpmMax < f.bpmMin)) return false;
  if (f.bpmMax !== null && (chart.bpmMin === null || chart.bpmMin > f.bpmMax)) return false;
  return true;
}

// Return the song with the level range of its matching charts, or null.
function findMatch(song, f) {
  if (f.event && !song.events.includes(f.event)) return null;
  if (!f.words.every((word) => song.searchText.includes(word))) return null;
  const charts = song.charts.filter((chart) => chartMatches(chart, f));
  if (!charts.length) return null;
  const levels = charts.map((c) => c.level).filter((level) => level !== null);
  return {
    song,
    low: levels.length ? Math.min(...levels) : null,
    high: levels.length ? Math.max(...levels) : null,
  };
}

// Going up compares the lowest value of each song, going down the highest. Unknown goes last.
function sortMatches() {
  const { by, down } = sort;
  const value = {
    title: (m) => m.song.titleRank,
    level: (m) => (down ? m.high : m.low),
    bpm: (m) => (down ? m.song.bpmMax : m.song.bpmMin),
  }[by];
  matches.sort((a, b) => {
    const [x, y] = [value(a), value(b)];
    if (x === null || y === null) return (x === null) - (y === null) || a.song.titleRank - b.song.titleRank;
    return (down ? y - x : x - y) || a.song.titleRank - b.song.titleRank;
  });
}

function drawSorts() {
  for (const button of $("sorts").children) {
    const on = button.value === sort.by;
    button.setAttribute("aria-pressed", String(on));
    button.querySelector(".icon")?.remove();
    const name = button.textContent;
    const order = button.value === "title" ? ["A to Z", "Z to A"] : ["low to high", "high to low"];
    if (on) button.append(icon("down"));
    button.classList.toggle("up", on && !sort.down);
    button.setAttribute("aria-label", name + (on ? `, ${order[Number(sort.down)]}` : ""));
  }
}

// The part of a chart's name that sets it apart from the song, such as "[ANOTHER]".
function chartName(chart, song) {
  const title = titleOf(song);
  const parts = [];
  if (chart.title && chart.title !== title) {
    parts.push(chart.title.startsWith(title) ? chart.title.slice(title.length).trim() : chart.title);
  }
  if (chart.subtitle && chart.subtitle !== song.subtitle) parts.push(chart.subtitle);
  return parts.join(" ");
}

// The name written on the chart decides, because people see it; otherwise #DIFFICULTY does.
function difficultyOf(chart, song, name) {
  const words = song.title ? name.toLowerCase().match(/[a-z]+/g) || [] : [];
  const named = DIFFICULTIES.filter((d) => words.includes(d) || (d === "insane" && words.includes("insanity")));
  return named.length === 1 ? named[0] : DIFFICULTIES[chart.difficulty - 1] || "";
}

function chartItem(chart, song) {
  const full = chartName(chart, song);
  const difficulty = difficultyOf(chart, song, full);
  const name = full.replace(/^\[([^[\]]+)\]$/, "$1") || difficulty.toUpperCase() || "Chart";
  const level = element("b", `level ${difficulty}`, String(chart.level ?? "?"));
  level.prepend(element("span", "hidden", "Level "));
  const item = element("li");
  item.append(original("span", "", name), level);
  return item;
}

// Charts with the same number of keys share a box with a heading.
function keyGroups(song) {
  const groups = new Map();
  const charts = [...song.charts]
    .sort((a, b) => (a.keys ?? 999) - (b.keys ?? 999) || (a.level ?? 1e9) - (b.level ?? 1e9));
  for (const chart of charts) groups.set(chart.keys, [...(groups.get(chart.keys) || []), chart]);
  return [...groups].map(([keys, list]) => {
    const group = element("section", "group");
    const heading = element("h3", "", keys === null ? "Unknown keys" : `${keys} Keys`);
    heading.append(element("small", "", `${list.length} ${list.length === 1 ? "chart" : "charts"}`));
    const items = element("ul");
    items.append(...list.map((chart) => chartItem(chart, song)));
    group.append(heading, items);
    return group;
  });
}

function linkLine(tag, className, symbol, name, note) {
  const node = element(tag, `line ${className}`);
  const text = element("span", "", name);
  if (note) text.append(element("small", "", note));
  node.append(icon(symbol), text);
  return node;
}

function formatSize(bytes) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(2)} GB` : `${Math.max(0.1, bytes / 1e6).toFixed(1)} MB`;
}

function webAddress(value) {
  return typeof value === "string" && /^https?:\/\//i.test(value) ? value : null;
}

// The original link comes first. Our Drive copy is only offered with permission.
function downloadSource(song) {
  const direct = webAddress(song.direct_url);
  if (direct) return { url: direct, drive: false };
  const id = song.drive_file_id;
  if (song.mirror_ok !== true || !id || !/^[\w-]+$/.test(id)) return null;
  return { url: `https://drive.google.com/uc?export=download&id=${id}`, drive: true };
}

// The last lines of an opened song.
function linkLines(song, name) {
  const source = downloadSource(song);
  const official = webAddress(song.official_url);
  const lines = [];
  if (source) {
    const notes = [];
    if (source.drive && song.size) notes.push(formatSize(song.size));
    if (source.drive && !(song.size < DRIVE_CONFIRM_BYTES)) {
      notes.push("Google Drive may ask you to confirm before downloading.");
    }
    const link = linkLine("a", "download", "download", "Download", notes.join(" · "));
    link.href = source.url;
    link.rel = "noreferrer";
    link.setAttribute("aria-label", [`Download ${name}`, ...notes].join(", "));
    lines.push(link);
  }
  if (official) {
    const link = linkLine("a", "", "open", "Official page", "");
    link.href = official;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", `Official page for ${name}, opens in a new tab`);
    lines.push(link);
  }
  if (!lines.length) lines.push(linkLine("div", "none", "download", "Not available yet", ""));
  return lines;
}

const titleOf = (song) => song.title || (song.charts.find((c) => c.title) || {}).title || "Unknown title";

function formatRange(low, high) {
  if (low === null) return "?";
  return low === high ? String(low) : `${low}–${high}`;
}

function songDetails(song, name) {
  const facts = [];
  if (song.subtitle) facts.push(original("span", "", song.subtitle));
  if (song.genre) facts.push(original("span", "", song.genre));
  if (song.bpmMin !== null) facts.push(element("span", "", `${formatRange(song.bpmMin, song.bpmMax)} BPM`));
  const heading = element("p", "facts");
  heading.append(...facts);
  const details = element("div", "details");
  if (facts.length) details.append(heading);
  details.append(...keyGroups(song), ...linkLines(song, name));
  return details;
}

function songItem({ song, low, high }) {
  const item = element("li");
  const name = titleOf(song);
  const row = element("button", "row");
  row.type = "button";
  row.setAttribute("aria-expanded", "false");

  const text = element("span", "row-text");
  const sub = element("span", "row-sub");
  // The value being sorted by comes first, so the order makes sense.
  if (sort.by === "level") sub.append(element("b", "", `Level ${formatRange(low, high)}`), " · ");
  if (sort.by === "bpm") sub.append(element("b", "", `${formatRange(song.bpmMin, song.bpmMax)} BPM`), " · ");
  sub.append(original("span", "", song.artist || "Unknown artist"), ` · ${song.events.join(", ")}`);
  // Charts that disagree on the title leave it empty until it is reviewed.
  text.append(original("span", song.title ? "row-title" : "row-title unknown", name), sub);
  row.append(text, icon("down"));

  let details;
  row.addEventListener("click", () => {
    const open = row.getAttribute("aria-expanded") !== "true";
    if (!details) item.append(details = songDetails(song, name));
    details.hidden = !open;
    row.setAttribute("aria-expanded", String(open));
    item.classList.toggle("open", open);
  });
  item.append(row);
  return item;
}

function showMore() {
  const next = matches.slice(shown, shown + PAGE_SIZE);
  $("songs").append(...next.map(songItem));
  shown += next.length;
  $("more").hidden = shown >= matches.length;
}

function clearFields(ids) {
  for (const id of ids) $(id).value = "";
  update();
}

function rangeText(name, min, max) {
  if (min && max) return min === max ? `${name} ${min}` : `${name} ${min}–${max}`;
  if (min) return `${name} ${min}+`;
  return max ? `${name} up to ${max}` : "";
}

// Filters set in the sheet stay visible as chips; tapping one removes it.
function drawChips() {
  const active = [
    [$("event").value, ["event"]],
    [rangeText("BPM", $("bpmMin").value, $("bpmMax").value), ["bpmMin", "bpmMax"]],
    [rangeText("Level", $("levelMin").value, $("levelMax").value), ["levelMin", "levelMax"]],
  ];
  $("active").replaceChildren(...active.filter(([text]) => text).map(([text, ids]) => {
    const chip = element("button", "chip on", text);
    chip.type = "button";
    chip.append(icon("close"));
    chip.setAttribute("aria-label", `Remove filter: ${text}`);
    chip.addEventListener("click", () => {
      clearFields(ids);
      $("open-filters").focus();
    });
    return chip;
  }));
  for (const chip of $("quick-keys").children) {
    chip.setAttribute("aria-pressed", String(chip.value === $("keys").value));
  }
}

function drawKeyChips(keys) {
  $("quick-keys").append(...keys.map((key) => {
    const chip = element("button", "chip", `${key} Keys`);
    chip.type = "button";
    chip.value = key;
    chip.addEventListener("click", () => {
      $("keys").value = $("keys").value === chip.value ? "" : chip.value;
      update();
    });
    return chip;
  }));
}

function update() {
  const filters = readFilters();
  matches = songs.map((song) => findMatch(song, filters)).filter(Boolean);
  sortMatches();
  drawSorts();
  shown = 0;
  $("songs").replaceChildren();
  showMore();

  const filtered = FIELDS.some((id) => $(id).value !== "");
  drawChips();
  $("clear-filters").disabled = !FIELDS.slice(1).some((id) => $(id).value !== "");
  $("show-results").textContent = matches.length ? `Show ${countSongs(matches.length)}` : "No songs match";
  $("clear-all").hidden = matches.length > 0 || !filtered;
  $("status").textContent = matches.length
    ? (filtered ? `${matches.length} of ${countSongs(songs.length)}` : countSongs(songs.length))
    : songs.length ? "No songs match. Try fewer words or clear the filters." : "The library is empty.";

  const query = new URLSearchParams();
  for (const id of FIELDS) if ($(id).value) query.set(id, $(id).value);
  if (sort.by !== "title" || sort.down) query.set("sort", (sort.down ? "-" : "") + sort.by);
  history.replaceState(null, "", query.size ? `?${query}` : location.pathname);
}

function fillSelect(select, values, label) {
  for (const value of values) select.append(new Option(label(value), value));
}

async function start() {
  try {
    const response = await fetch("data/library.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const library = await response.json();
    songs = library.songs;
    songs.forEach(prepare);
    const collator = new Intl.Collator("ja", { numeric: true });
    [...songs].sort((a, b) => collator.compare(titleOf(a), titleOf(b)))
      .forEach((song, rank) => { song.titleRank = rank; });
    $("sample").hidden = !library.sample;
  } catch (error) {
    console.error(error);
    $("status").textContent = "The song list could not be loaded. Check your connection and reload the page.";
    return;
  }
  fillSelect($("event"), [...new Set(songs.flatMap((s) => s.events))].sort(), (event) => event);
  const keys = [...new Set(songs.flatMap((s) => s.charts.map((c) => c.keys)))]
    .filter((key) => key !== null).sort((a, b) => a - b);
  fillSelect($("keys"), keys, (key) => `${key} Keys`);
  drawKeyChips(keys);

  const query = new URLSearchParams(location.search);
  for (const id of FIELDS) if (query.has(id)) $(id).value = query.get(id);
  if (!$("event").value) $("event").value = ""; // an unknown event in the address
  if (!$("keys").value) $("keys").value = "";
  const wanted = /^(-?)(title|level|bpm)$/.exec(query.get("sort") || "");
  if (wanted) sort = { by: wanted[2], down: wanted[1] === "-" };
  $("sorts").hidden = false;
  for (const button of $("sorts").children) {
    button.addEventListener("click", () => {
      sort = { by: button.value, down: sort.by === button.value && !sort.down };
      update();
    });
  }

  let timer;
  $("filters").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(update, 120);
  });
  $("filters").addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    update();
    $("sheet").close();
    document.activeElement.blur(); // closes the phone keyboard
  });
  $("open-filters").addEventListener("click", () => $("sheet").showModal());
  $("close-filters").addEventListener("click", () => $("sheet").close());
  $("sheet").addEventListener("click", (event) => {
    if (event.target === $("sheet")) $("sheet").close(); // the area around the sheet
  });
  $("clear-filters").addEventListener("click", () => clearFields(FIELDS.slice(1)));
  $("clear-all").addEventListener("click", () => clearFields(FIELDS));
  $("more").addEventListener("click", showMore);
  update();
}

start();
