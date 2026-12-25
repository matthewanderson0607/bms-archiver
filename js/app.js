"use strict";

const PAGE_SIZE = 50;
// Google Drive cannot scan files over 100 MB for viruses and asks before downloading them.
const DRIVE_CONFIRM_BYTES = 100e6;
const FIELDS = ["q", "event", "keys", "bpmMin", "bpmMax", "levelMin", "levelMax"];
const $ = (id) => document.getElementById(id);
let songs = [];
let matches = [];
let shown = 0;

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

function songMatches(song, f) {
  return (!f.event || song.events.includes(f.event))
    && f.words.every((word) => song.searchText.includes(word))
    && song.charts.some((chart) => chartMatches(chart, f));
}

function lanePattern(keys) {
  const side = { 5: "wbwbw", 7: "wbwbwbw" };
  if (side[keys]) return "s" + side[keys];
  if (side[keys / 2]) return "s" + side[keys / 2] + "-" + side[keys / 2] + "s";
  return keys === 9 ? "wbwbwbwbw" : "";
}

function chartGroup(keys, charts) {
  const item = element("li");
  const lanes = element("span", "lanes");
  lanes.setAttribute("aria-hidden", "true");
  for (const lane of lanePattern(keys)) lanes.append(element("i", lane === "-" ? "gap" : lane));
  const levels = charts.map((c) => c.level).sort((a, b) => (a ?? Infinity) - (b ?? Infinity));
  item.append(lanes, element("span", "", keys === null ? "Unknown keys" : `${keys} keys`));
  const label = element("span", "levels", levels.map((level) => level ?? "?").join(" "));
  label.setAttribute("aria-label", "levels " + levels.map((level) => level ?? "unknown").join(", "));
  label.setAttribute("role", "text");
  item.append(label);
  return item;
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

function songActions(song, name) {
  const actions = element("div", "actions");
  const source = downloadSource(song);
  const official = webAddress(song.official_url);
  if (source) {
    const link = element("a", "button primary");
    link.append(icon("download"), "Download");
    link.href = source.url;
    link.rel = "noreferrer";
    const size = source.drive && song.size ? formatSize(song.size) : "";
    if (size) link.append(" ", element("small", "", size));
    link.setAttribute("aria-label", `Download ${name}${size ? `, ${size}` : ""}`);
    actions.append(link);
  }
  if (official) {
    const link = element("a", "button", "Official page");
    link.href = official;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", `Official page for ${name}, opens in a new tab`);
    actions.append(link);
  }
  if (source && source.drive && !(song.size < DRIVE_CONFIRM_BYTES)) {
    actions.append(element("p", "note", "Google Drive may ask you to confirm before downloading."));
  }
  if (!source && !official) actions.append(element("p", "note", "Not available yet"));
  return actions;
}

function songItem(song) {
  const item = element("li");
  const info = element("div");
  // Charts that disagree on the title leave it empty until it is reviewed.
  const name = song.title || (song.charts.find((c) => c.title) || {}).title || "Unknown title";
  const heading = original("h2", song.title ? "" : "unknown", name);
  if (song.subtitle) heading.append(" ", original("span", "subtitle", song.subtitle));
  info.append(heading, original("p", song.artist ? "artist" : "artist unknown", song.artist || "Unknown artist"));

  const facts = element("p", "facts");
  if (song.genre) facts.append(original("span", "", song.genre));
  if (song.bpmMin !== null) {
    const range = song.bpmMin === song.bpmMax ? song.bpmMin : `${song.bpmMin}–${song.bpmMax}`;
    facts.append(element("span", "", `${range} BPM`));
  }
  facts.append(element("span", "", song.events.join(", ")));
  info.append(facts);

  const charts = element("ul", "charts");
  const modes = [...new Set(song.charts.map((c) => c.keys))].sort((a, b) => (a ?? 999) - (b ?? 999));
  for (const keys of modes) charts.append(chartGroup(keys, song.charts.filter((c) => c.keys === keys)));
  info.append(charts);
  item.append(info, songActions(song, name));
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
    const chip = element("button", "chip", `${key} keys`);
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
  matches = songs.filter((song) => songMatches(song, filters));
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
    $("sample").hidden = !library.sample;
  } catch (error) {
    console.error(error);
    $("status").textContent = "The song list could not be loaded. Check your connection and reload the page.";
    return;
  }
  fillSelect($("event"), [...new Set(songs.flatMap((s) => s.events))].sort(), (event) => event);
  const keys = [...new Set(songs.flatMap((s) => s.charts.map((c) => c.keys)))]
    .filter((key) => key !== null).sort((a, b) => a - b);
  fillSelect($("keys"), keys, (key) => `${key} keys`);
  drawKeyChips(keys);

  const query = new URLSearchParams(location.search);
  for (const id of FIELDS) if (query.has(id)) $(id).value = query.get(id);
  if (!$("event").value) $("event").value = ""; // an unknown event in the address
  if (!$("keys").value) $("keys").value = "";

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
