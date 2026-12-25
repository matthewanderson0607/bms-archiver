"use strict";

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

/* Chart view: the whole chart at a fixed size, one canvas for each column. */

const COLUMN = { beats: 36, beat: 26, left: 44, right: 32, bar: 22, foot: 62, top: 2, scale: 2 };

function drawColumns(chart, lanes, frame) {
  const columns = [];
  chart.bars.forEach((bar, i) => {
    let column = columns[columns.length - 1];
    if (!column || column.beats + bar.length > COLUMN.beats + 1e-7) {
      columns.push(column = { first: i, from: bar.beat, beats: 0 });
    }
    column.last = i;
    column.beats += bar.length;
  });
  const width = lanes.reduce((sum, lane) => sum + lane.width, COLUMN.left + COLUMN.right);
  const tallest = Math.max(...columns.map((c) => c.beats)) * COLUMN.beat;
  const height = COLUMN.top + tallest + COLUMN.foot;
  // Phones limit the size of a canvas and the memory of all of them, so only the
  // columns near the screen are drawn. More than about one on each side makes scrolling slow.
  const scale = Math.min(COLUMN.scale, 16000 / height);
  const watcher = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting) drawColumn(chart, lanes, columns[target.dataset.column], painter(target, width, height, scale), tallest);
      else target.width = target.height = 0;
    }
  }, { root: frame, rootMargin: "0px 220px" });
  frame.replaceChildren(...columns.map((column, i) => {
    const canvas = element("canvas");
    canvas.width = canvas.height = 0;
    canvas.dataset.column = i;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    watcher.observe(canvas);
    return canvas;
  }));
}

function drawColumn(chart, lanes, column, g, tallest) {
  const base = COLUMN.top + tallest;
  const from = column.from, to = column.from + column.beats;
  const y = (beat) => base - (beat - from) * COLUMN.beat;
  const top = y(to), left = COLUMN.left;
  const inside = (beat) => beat >= from - 1e-7 && beat < to - 1e-7;
  let right = left;
  const x = lanes.map((lane) => (right += lane.width) - lane.width);
  const wide = right - left;

  box(g, left, top, wide, base - top, COLORS.panel);
  lanes.forEach((lane, i) => lane.scratch && box(g, x[i], top, lane.width, base - top, COLORS.scratch));
  for (const edge of [...x, right]) box(g, edge - .25, top, .5, base - top, COLORS.white, .16);
  for (let i = column.first; i <= column.last; i++) {
    const bar = chart.bars[i];
    for (let half = 1; half / 2 < bar.length - 1e-7; half++) {
      box(g, left, y(bar.beat + half / 2) - .25, wide, .5, COLORS.white, half % 2 ? .08 : .22);
    }
    box(g, left, y(bar.beat) - .5, wide, 1, COLORS.white, .62);
    label(g, left - 6, y(bar.beat) - 2, String(i).padStart(3, "0"), 11, COLORS.dim, "right");
    if (bar.count) {
      box(g, right + 3, y(bar.beat + bar.length) + .5, Math.max(bar.heat * COLUMN.bar, 1),
        bar.length * COLUMN.beat - 1, heatColor(bar.heat), .85);
    }
  }
  box(g, left, top - .5, wide, 1, COLORS.white, .62);
  for (const { beat, bpm } of chart.changes.filter((c) => inside(c.beat))) {
    box(g, left - 38, y(beat) - .75, wide + 38, 1.5, COLORS.amber);
    label(g, left - 6, y(beat) - 14, String(bpm), 11, COLORS.amber, "right", true);
  }
  for (const { beat } of chart.stops.filter((s) => inside(s.beat))) {
    box(g, left - 8, y(beat) - .75, wide + 8, 1.5, COLORS.green);
  }
  for (const hold of chart.holds.filter((h) => h.end >= from - 1e-7 && h.beat < to - 1e-7)) {
    const lane = lanes[hold.lane];
    const end = y(Math.min(hold.end, to));
    box(g, x[hold.lane] + 2, end, lane.width - 4, y(Math.max(hold.beat, from)) - end, lane.color, .5);
    if (hold.end <= to + 1e-7) box(g, x[hold.lane] + 1, end, lane.width - 2, 2, lane.color);
  }
  for (const note of chart.notes.filter((n) => inside(n.beat))) {
    const lane = lanes[note.lane];
    box(g, x[note.lane] + 1, y(note.beat) - 5, lane.width - 2, 5, lane.color);
  }
  lanes.forEach((lane, i) => label(g, x[i] + lane.width / 2, base + 15, lane.name, 10, COLORS.dim, "center"));
  label(g, left + wide / 2, base + 34, clock(chart.bars[column.first].time), 12, COLORS.white, "center", true);
}

/* Live view: notes fall to the line. It only moves after Play. Some songs have music. */

const SPEEDS = [1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 7, 8];

// `audio` is null or { url, seconds }; the music starts at the start of the chart.
function liveView(chart, lanes, audio) {
  const [field, density] = [$("field"), $("density")];
  const picture = document.createElement("canvas"); // the density wave, drawn once for each size
  const last = chart.last;
  const start = audio ? 0 : Math.min(0, chart.times[0] - 1.5);
  const end = Math.max(last + 1.5, audio ? audio.seconds : 0);
  let music = null, waiting = false;
  const byLane = lanes.map((_, i) => chart.notes.filter((n) => n.lane === i).map((n) => n.time));
  const holdsByLane = lanes.map((_, i) => chart.holds.filter((h) => h.lane === i));
  let time = start, speed = 4, playing = false, dragging = false, live = false, before = 0, written = -1;
  const units = lanes.reduce((sum, lane) => sum + lane.width / 16, 0);
  document.body.style.setProperty("--units", units);
  let width = 0, height = 0, g, strip, x = [], w = [], left = 0, right = 0;

  function drawDensity() {
    const wide = density.clientWidth, tall = density.clientHeight;
    const scale = Math.min(devicePixelRatio || 1, 3);
    if (!wide || !tall) return;
    if (!strip || strip.wide !== wide || strip.tall !== tall || strip.scale !== scale) {
      const p = painter(picture, wide, tall, scale);
      // A wave: the more notes in a stretch of time, the taller its bar.
      const upright = tall > wide, long = upright ? tall : wide, across = upright ? wide : tall;
      const count = Math.max(1, Math.floor(long / 5)), size = long / count, part = end / count;
      const amounts = Array.from({ length: count }, (_, i) =>
        after(chart.times, (i + 1) * part) - (i ? after(chart.times, i * part) : 0));
      const most = Math.max(...amounts);
      amounts.forEach((amount, i) => {
        const high = Math.max(2, amount / most * (across - 10)), color = heatColor(amount / most);
        if (upright) box(p, (wide - high) / 2, tall - (i + 1) * size + 1, high, size - 2, color);
        else box(p, i * size + 1, (tall - high) / 2, size - 2, high, color);
      });
      strip = { wide, tall, scale, g: density.getContext("2d") };
      density.width = picture.width;
      density.height = picture.height;
    }
    // Many frames a second: the wave is only drawn again when its line has moved a pixel.
    const place = live ? Math.round(Math.max(0, time / end) * Math.max(density.width, density.height)) : -1;
    if (strip.place === place) return;
    strip.place = place;
    const s = strip.g;
    s.clearRect(0, 0, density.width, density.height);
    s.globalAlpha = live ? .4 : 1;
    s.drawImage(picture, 0, 0);
    s.globalAlpha = 1;
    if (!live) return;
    const part = Math.max(0, time / end);
    s.fillStyle = "#fff";
    if (tall > wide) { // upright: from the bottom up, as the notes come from above
      const done = part * density.height, y = density.height - done;
      if (done >= 1) s.drawImage(picture, 0, y, picture.width, done, 0, y, picture.width, done);
      s.fillRect(0, y - scale, density.width, 2 * scale);
    } else {
      const done = part * density.width;
      if (done >= 1) s.drawImage(picture, 0, 0, done, picture.height, 0, 0, done, picture.height);
      s.fillRect(done - scale, 0, 2 * scale, density.height);
    }
    density.setAttribute("aria-orientation", tall > wide ? "vertical" : "horizontal");
    density.setAttribute("aria-valuenow", String(Math.max(0, Math.round(time))));
    density.setAttribute("aria-valuetext", `${clock(Math.min(time, last))} of ${clock(last)}`);
  }

  function resize() {
    if (live) {
      width = field.clientWidth;
      height = field.clientHeight;
      g = painter(field, width, height, Math.min(devicePixelRatio || 1, 2), { alpha: false });
      const unit = Math.min((width - 8) / units, 90);
      left = right = (width - units * unit) / 2;
      w = lanes.map((lane) => lane.width / 16 * unit);
      x = w.map((size) => (right += size) - size);
    }
    draw();
  }

  function draw() {
    drawDensity();
    if (!live) return;
    box(g, 0, 0, width, height, COLORS.back);
    const line = height - 54, beat = SPEEDS[speed] * 38, now = chart.beatAt(time);
    const top = now + line / beat + .2, tall = Math.max(8, Math.min(14, height / 60));
    const y = (b) => line - (b - now) * beat;
    const wide = right - left;
    const passed = after(chart.times, time);

    box(g, left, 0, wide, height, COLORS.panel);
    const glow = lanes.map((lane, i) => {
      if (lane.scratch) box(g, x[i], 0, w[i], height, COLORS.scratch);
      const hit = after(byLane[i], time) - 1;
      const held = holdsByLane[i].some((h) => h.time <= time && h.endTime >= time);
      const value = held ? 1 : hit < 0 ? 0 : Math.max(0, 1 - (time - byLane[i][hit]) / .16);
      if (value) {
        for (let q = 0; q < 6; q++) box(g, x[i], line - (q + 1) * line * .07, w[i], line * .07, lane.color, value * .2 * (1 - q / 6));
      }
      return value;
    });
    for (const edge of [...x, right]) box(g, edge - .5, 0, 1, height, "#fff", .12);

    for (let i = Math.max(after(chart.bars, now, (b) => b.beat) - 1, 0); i < chart.bars.length; i++) {
      const bar = chart.bars[i];
      if (bar.beat > top) break;
      if (bar.beat >= now) box(g, left, y(bar.beat) - .5, wide, 1, "#fff", .45);
      for (let q = Math.max(1, Math.ceil(now - bar.beat)); q < bar.length && bar.beat + q < top; q++) {
        box(g, left, y(bar.beat + q) - .5, wide, 1, "#fff", .1);
      }
    }
    for (const change of chart.changes) {
      if (change.beat < now || change.beat >= top) continue;
      box(g, left, y(change.beat) - 1, wide, 2, COLORS.amber, .9);
      label(g, left + 5, y(change.beat) - 6, `BPM ${change.bpm}`, 11, COLORS.amber, "left");
    }
    for (const hold of chart.holds) {
      if (hold.endTime < time || hold.beat >= top) continue;
      const end = Math.max(y(hold.end), 0);
      box(g, x[hold.lane] + 3, end, w[hold.lane] - 6, Math.min(y(hold.beat), line) - end, lanes[hold.lane].color, .55);
    }
    for (let i = passed; i < chart.notes.length && chart.notes[i].beat < top; i++) {
      const { lane, beat: b } = chart.notes[i];
      box(g, x[lane] + 1.5, y(b) - tall, w[lane] - 3, tall, lanes[lane].color);
    }
    box(g, left, line, wide, 3, COLORS.red);
    lanes.forEach((lane, i) => {
      box(g, x[i] + 1.5, line + 7, w[i] - 3, height - line - 11, "#2a2e38");
      if (glow[i]) {
        box(g, x[i] + 1.5, line + 7, w[i] - 3, height - line - 11, lane.color, glow[i]);
        box(g, x[i] + 1.5, line - tall, w[i] - 3, tall, "#fff", glow[i] * .8);
      }
      label(g, x[i] + w[i] / 2, line + 33, lane.name, w[i] < 18 ? 9 : 13, glow[i] > .5 ? COLORS.back : COLORS.dim, "center", true);
    });
    if (passed) {
      g.globalAlpha = .8;
      label(g, (left + right) / 2, height * .3, String(passed), 34, "#fff", "center", true);
      g.globalAlpha = 1;
    }
    // New text makes the browser lay out the page, so not in every frame.
    if (playing && Math.abs(time - written) < .1) return;
    written = time;
    $("now").textContent = `BPM ${chart.pointAt(time).bpm} · ${passed - after(chart.times, time - 1)} notes/s · ${clock(Math.min(time, last))} / ${clock(last)}`;
  }

  function step(now) {
    if (!playing) return;
    const passed = Math.min((now - before) / 1000, .25);
    before = now;
    if (!dragging) time = music ? followMusic(passed) : time + passed;
    if (time >= end) {
      time = end;
      play(false);
    }
    draw();
    if (playing) requestAnimationFrame(step);
  }

  // The notes follow the music. Its clock moves in small jumps, so they are smoothed out.
  function followMusic(passed) {
    if (music.ended || time >= audio.seconds - .05) return time + passed;
    const ready = !music.paused && !music.seeking && music.readyState >= 3;
    if (waiting === ready) {
      waiting = !ready;
      showPlay();
    }
    if (!ready) return time; // still loading
    const gap = music.currentTime - (time + passed);
    return Math.abs(gap) > .08 ? music.currentTime : time + passed + gap * .1;
  }

  // Nothing is loaded before the first Play.
  function startMusic() {
    if (!music) {
      music = new Audio();
      music.preload = "auto";
      music.muted = muted;
      music.addEventListener("loadedmetadata", placeMusic);
      music.addEventListener("error", dropMusic);
      music.src = audio.url;
    }
    placeMusic();
    waiting = true;
    if (time < audio.seconds - .05) {
      music.play().catch((error) => error.name !== "AbortError" && dropMusic());
    }
  }

  function placeMusic() {
    if (!music || !music.readyState || time >= audio.seconds) return;
    if (Math.abs(music.currentTime - time) > .01) music.currentTime = time;
  }

  function dropMusic() {
    if (!audio) return;
    audio = music = null;
    waiting = false;
    $("trouble").hidden = false;
    $("sound").hidden = true;
    showPlay();
  }

  let muted = false;
  function showSound() {
    $("sound").replaceChildren(icon(muted ? "mute" : "sound"));
    $("sound").setAttribute("aria-pressed", String(!muted));
    if (music) music.muted = muted;
  }

  function showPlay() {
    const text = !playing ? (time >= end ? "Play again" : "Play") : waiting ? "Loading…" : "Pause";
    $("play").replaceChildren(icon(playing ? "pause" : "play"), text);
  }

  function play(on) {
    if (on && !playing) {
      if (time >= end) time = start;
      before = performance.now();
      if (audio) startMusic();
      requestAnimationFrame(step);
    }
    if (!on) {
      waiting = false;
      if (music) music.pause();
    }
    playing = on;
    showPlay();
  }

  function seek(to) {
    time = Math.max(start, Math.min(end - .01, to));
    if (!dragging) placeSought();
    if (!playing) play(false);
    draw();
  }

  function placeSought() {
    if (!music) return;
    placeMusic();
    // The music may have ended, or not have started, at the place left behind.
    if (playing && music.paused) startMusic();
  }

  function setSpeed(change) {
    speed = Math.max(0, Math.min(SPEEDS.length - 1, speed + change));
    $("speed").replaceChildren("Speed", element("b", "", `×${SPEEDS[speed]}`));
    $("slower").disabled = speed === 0;
    $("faster").disabled = speed === SPEEDS.length - 1;
    if (live) draw();
  }

  const drag = (event) => {
    const area = density.getBoundingClientRect();
    seek((area.height > area.width ? (area.bottom - event.clientY) / area.height
      : (event.clientX - area.left) / area.width) * end);
  };
  density.addEventListener("pointerdown", (event) => {
    if (!live) return;
    density.setPointerCapture(event.pointerId);
    dragging = true;
    drag(event);
  });
  density.addEventListener("pointermove", (event) => dragging && drag(event));
  for (const name of ["pointerup", "pointercancel"]) {
    density.addEventListener(name, () => {
      if (dragging) placeSought();
      dragging = false;
    });
  }
  $("sound").hidden = !audio;
  $("sound").addEventListener("click", () => { muted = !muted; showSound(); });
  showSound();
  field.addEventListener("click", () => play(!playing));
  $("play").addEventListener("click", () => play(!playing));
  $("slower").addEventListener("click", () => setSpeed(-1));
  $("faster").addEventListener("click", () => setSpeed(1));
  // After a tap, Space means Play again and not the button that was tapped.
  document.addEventListener("click", (event) => event.detail && document.activeElement.blur());
  document.addEventListener("keydown", (event) => {
    if (!live || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === " " && event.target.closest("button, a")) return; // the button handles it
    const action = {
      " ": () => play(!playing),
      ArrowLeft: () => seek(time - 3), ArrowRight: () => seek(time + 3),
      ArrowUp: () => setSpeed(1), ArrowDown: () => setSpeed(-1),
      // Elsewhere these keys scroll the page.
      ...(event.target === density && {
        Home: () => seek(start), End: () => seek(end),
        PageUp: () => seek(time + 15), PageDown: () => seek(time - 15),
      }),
    }[event.key];
    if (!action) return;
    event.preventDefault();
    action();
  });
  document.addEventListener("visibilitychange", () => document.hidden && play(false));
  new ResizeObserver(resize).observe(density);
  new ResizeObserver(() => live && resize()).observe(field);
  play(false);
  setSpeed(0);

  return (on) => {
    live = on;
    if (on) $("wave").prepend(density);
    else $("chart").before(density);
    play(false);
    density.setAttribute("role", on ? "slider" : "img");
    density.setAttribute("aria-label", on ? "Position in the chart" : "Notes per second over the whole chart");
    if (!on) density.removeAttribute("aria-orientation");
    density.tabIndex = on ? 0 : -1;
    density.setAttribute("aria-valuemin", "0");
    density.setAttribute("aria-valuemax", String(Math.round(end)));
    resize();
  };
}

/* Page */

function showFacts(saved, chart, name) {
  const rate = (value) => `${value} notes/s`;
  const facts = [["", name], ["", `${saved.keys} Keys`], ["notes", saved.notes],
    ["BPM", formatRange(saved.bpmMin, saved.bpmMax)], ["Length", clock(chart.last)],
    ["Average", rate((chart.notes.length / chart.length).toFixed(1))], ["Peak", rate(chart.peak)]];
  $("facts").replaceChildren(...facts.map(([term, value]) => {
    const fact = element("div", term === "notes" ? "after" : ""); // "1870 notes", but "BPM 197"
    const dt = element("dt", term ? "" : "hidden", term || "Chart");
    const dd = original("dd", "", String(value));
    fact.append(dt, dd);
    return fact;
  }));
}

// Go back in history when the list is the page before this one; that keeps its filters and place.
function setUpBack() {
  const list = new URL("./", location.href);
  let from = null;
  try { from = new URL(document.referrer); } catch { /* opened from a link or bookmark */ }
  if (!from || from.origin !== list.origin || ![list.pathname, `${list.pathname}index.html`].includes(from.pathname)) return;
  $("back").href = from.href;
  $("back").addEventListener("click", (event) => {
    if (history.length < 2 || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    history.back();
  });
}

async function start() {
  const query = new URLSearchParams(location.search);
  const id = query.get("id") || "", number = Number(query.get("chart") || 1);
  const fail = (text) => { $("status").textContent = text; };
  if (!/^[\w-]+$/.test(id)) return fail("This link does not name a song.");
  let song;
  try {
    const response = await fetch(`data/charts/${id}.json`, { cache: "no-cache" });
    if (response.status === 404) return fail("This chart is not available. It may have been removed.");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    song = await response.json();
  } catch (error) {
    console.error(error);
    return offerRetry("The chart could not be loaded. Check your connection.", start);
  }
  const saved = song.charts[number - 1];
  if (!saved || !saved.notes) return fail("This chart is not available. It may have been removed.");

  const { name, difficulty } = chartLabel(saved, song);
  const title = titleOf(song);
  document.title = `${title} ${name} - BMS Archiver`;
  $("title").replaceWith(Object.assign(original("h1", "", title), { id: "title" }));
  $("artist").replaceChildren(original("span", "", song.artist || "Unknown artist"),
    (song.events || []).map((event) => ` · ${event}`).join(""));
  setLevel($("level"), saved, difficulty);
  $("level").hidden = false;
  $("sample").hidden = !song.sample;

  const chart = decode(saved), lanes = lanesFor(saved.keys);
  showFacts(saved, chart, name);
  // Canvas text does not wait for a font by itself.
  await Promise.all(["400 11px", "700 11px"].map((font) => document.fonts.load(`${font} "Google Sans"`))).catch(() => {});
  $("status").hidden = true;
  $("viewer").hidden = false;
  $("modes").hidden = false;
  drawColumns(chart, lanes, $("chart"));
  const audio = saved.audio ? { url: `data/audio/${id}.mp3`, seconds: saved.audio } : null;
  $("credit").hidden = !audio;
  $("credit").append("Music: ", original("span", "", song.credit || song.artist || "Unknown artist"));
  const setLive = liveView(chart, lanes, audio);
  const show = (mode) => {
    for (const button of $("modes").children) button.setAttribute("aria-pressed", String(button.value === mode));
    $("chart").hidden = mode !== "chart";
    $("live").hidden = mode !== "live";
    document.body.classList.toggle("live", mode === "live");
    setLive(mode === "live");
    // On a low screen the notes and Play fit together only after scrolling.
    if (mode === "live") $("live").querySelector(".dock").scrollIntoView({ block: "nearest" });
  };
  for (const button of $("modes").children) button.addEventListener("click", () => show(button.value));
  show("chart");
}

setUpBack();
start();
