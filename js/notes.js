"use strict";

// Reading and drawing notes, shared by the chart page and the play page.
// The drawing area is always dark, so its colors do not follow the page.
const COLORS = {
  back: "#0e0f13", panel: "#17191f", scratch: "#261718", white: "#edf0f5", blue: "#54a8ff",
  red: "#ff5c54", yellow: "#ffd14d", green: "#5cd680", dim: "#8f96a8", amber: "#ffad33",
};
const FONT = '"Google Sans", system-ui, sans-serif';

// Lanes from left to right, in the order used by data/charts: name, color, width, scratch.
function lanesFor(keys) {
  const scratch = (name = "S") => ({ name, color: COLORS.red, width: 22, scratch: true });
  const key = (n) => (n % 2 ? { name: String(n), color: COLORS.white, width: 16 }
    : { name: String(n), color: COLORS.blue, width: 14 });
  const range = (n) => Array.from({ length: n }, (_, i) => i + 1);
  if (keys === 9) {
    const colors = ["white", "yellow", "green", "blue", "red", "blue", "green", "yellow", "white"];
    return colors.map((color, i) => ({ name: String(i + 1), color: COLORS[color], width: 15 }));
  }
  if (keys === 24) {
    const black = [1, 3, 6, 8, 10];
    return [scratch("↑"), scratch("↓"), ...range(24).map((n) => (black.includes((n - 1) % 12)
      ? { name: String(n), color: COLORS.blue, width: 14 } : { name: String(n), color: COLORS.white, width: 16 }))];
  }
  const side = range(keys > 9 ? keys / 2 : keys).map(key);
  return keys > 9 ? [scratch(), ...side, ...side.map((l) => ({ ...l })), scratch()] : [scratch(), ...side];
}

// Index of the first item in a sorted list whose value is greater than the given one.
function after(list, value, read = (x) => x) {
  let low = 0, high = list.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (read(list[middle]) <= value) low = middle + 1; else high = middle;
  }
  return low;
}

// Turn the saved chart into beats and seconds. The format is described in tools/bms_notes.py.
function decode(saved) {
  const bars = [];
  const lengths = new Map(saved.beats || []);
  const amount = (value) => {
    const [top, bottom = 1] = String(value).split("/").map(Number);
    return top / bottom;
  };
  let beat = 0, length = 4;
  saved.taps.forEach((_, i) => {
    if (lengths.has(i)) length = amount(lengths.get(i));
    bars.push({ beat, length });
    beat += length;
  });
  const at = (measure, part) => {
    const [top, bottom = 1] = String(part).split("/").map(Number);
    return bars[measure].beat + bars[measure].length * top / bottom;
  };

  const unpack = (measures) => measures.flatMap((text, measure) => (text ? text.split(" ") : []).flatMap((word) => {
    const [lane, division, places] = word.split(":");
    const width = (division - 1).toString(36).length;
    return Array.from({ length: places.length / width }, (_, i) => ({
      lane: Number(lane),
      beat: at(measure, `${parseInt(places.substr(i * width, width), 36)}/${division}`),
    }));
  }));

  // Each point holds the time a note there is played (hit) and the time the chart moves on (go).
  const changes = (saved.changes || []).map(([m, part, bpm]) => ({ beat: at(m, part), bpm }));
  const stops = (saved.stops || []).map(([m, part, ticks]) => ({ beat: at(m, part), rest: ticks / 48 }));
  const points = [{ beat: 0, hit: 0, go: 0, bpm: saved.bpm }];
  const events = [...changes, ...stops]
    .sort((a, b) => a.beat - b.beat || ("rest" in a) - ("rest" in b)); // a new BPM applies to a stop
  for (const event of events) {
    let last = points[points.length - 1];
    if (event.beat > last.beat + 1e-7) {
      const hit = last.go + (event.beat - last.beat) * 60 / last.bpm;
      points.push(last = { beat: event.beat, hit, go: hit, bpm: last.bpm });
    }
    if ("rest" in event) last.go += event.rest * 60 / last.bpm; else last.bpm = event.bpm;
  }
  const secondsAt = (b) => {
    const point = points[after(points, b + 1e-7, (p) => p.beat) - 1];
    return b > point.beat + 1e-7 ? point.go + (b - point.beat) * 60 / point.bpm : point.hit;
  };
  const pointAt = (seconds) => points[Math.max(after(points, seconds, (p) => p.hit) - 1, 0)];
  const beatAt = (seconds) => {
    const point = pointAt(seconds);
    const next = points[points.indexOf(point) + 1];
    if (seconds < point.go && point !== points[0]) return point.beat; // inside a stop
    const b = point.beat + (seconds - point.go) * point.bpm / 60;
    return next ? Math.min(b, next.beat) : b;
  };

  const notes = unpack(saved.taps);
  const holds = [];
  const started = new Map();
  for (const place of unpack(saved.holds || [])) { // starts and ends alternate in each lane
    if (started.has(place.lane)) {
      const start = started.get(place.lane);
      holds.push({ lane: place.lane, beat: start, end: place.beat, time: secondsAt(start), endTime: secondsAt(place.beat) });
      notes.push({ lane: place.lane, beat: start });
      started.delete(place.lane);
    } else started.set(place.lane, place.beat);
  }
  notes.sort((a, b) => a.beat - b.beat);
  for (const note of notes) note.time = secondsAt(note.beat);

  // Density: notes per second in each measure.
  for (const bar of bars) bar.count = 0;
  for (const note of notes) bars[after(bars, note.beat + 1e-7, (b) => b.beat) - 1].count += 1;
  for (const bar of bars) {
    bar.time = secondsAt(bar.beat);
    bar.end = secondsAt(bar.beat + bar.length);
    bar.density = bar.count / Math.max(bar.end - bar.time, 1e-6);
  }
  const top = Math.max(...bars.map((b) => b.density));
  for (const bar of bars) bar.heat = bar.density / top;

  const times = notes.map((n) => n.time);
  const length_ = Math.max(times[times.length - 1] - times[0], 1);
  const last = Math.max(...times.slice(-1), ...holds.map((h) => h.endTime));
  const peak = times.reduce((most, time, i) => Math.max(most, after(times, time + 1 - 1e-6) - i), 0);
  return { bars, notes, holds, times, changes, stops, beatAt, pointAt, length: length_, last, peak, end: bars[bars.length - 1].end };
}

function heatColor(value) {
  const [green, yellow, red] = [[92, 214, 128], [255, 209, 77], [255, 92, 84]];
  const [from, to, part] = value < .5 ? [green, yellow, value * 2] : [yellow, red, value * 2 - 1];
  return `rgb(${from.map((v, i) => Math.round(v + (to[i] - v) * part)).join()})`;
}

function clock(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function painter(canvas, width, height, scale, options) {
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const g = canvas.getContext("2d", options);
  g.scale(scale, scale);
  return g;
}

function box(g, x, y, width, height, color, alpha = 1) {
  g.globalAlpha = alpha;
  g.fillStyle = color;
  g.fillRect(x, y, width, height);
  g.globalAlpha = 1;
}

function label(g, x, y, text, size, color, align, bold) {
  g.font = `${bold ? 700 : 400} ${size}px ${FONT}`;
  g.textAlign = align;
  g.fillStyle = color;
  g.fillText(text, x, y);
}
