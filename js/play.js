"use strict";

// A test of playing on a tablet held upright: notes fall above, the keys are below.
// The music is one mixed file, so a key makes no sound of its own.
const DEFAULT_SONG = "f05634dc87d146c2";
const JUDGES = [
  { name: "Perfect", points: 2, color: COLORS.white },
  { name: "Great", points: 1, color: COLORS.yellow },
  { name: "Good", points: 0, color: COLORS.green },
  { name: "Bad", points: 0, color: COLORS.red },
];
const BAD = 3, MISS = 4;
// Largest distance from a note for each of them, in seconds. LR2 has a set for each #RANK;
// the saved charts do not hold #RANK, so this is its EASY set, which most charts use.
const WINDOWS = { touch: [.025, .055, .1, .16], lr2: [.021, .06, .12, .2] };
const EMPTY = 1; // LR2: a press with no note to judge counts when one comes within this time
const GRADES = ["F", "F", "E", "D", "C", "B", "A", "AA", "AAA"]; // by ninths of the best score
const KEYBOARD = { 7: ["ShiftLeft", "KeyS", "KeyD", "KeyF", "Space", "KeyJ", "KeyK", "KeyL"],
  5: ["ShiftLeft", "KeyD", "KeyF", "Space", "KeyJ", "KeyK"] };

/* Settings, kept in this browser */

const STORE = "bms-play-test";
// Arcade games show the time in view as a green number: 600 for one second.
const showSpeed = (v) => `${v.toFixed(2)} s · ${Math.round(v * 600)}`;
const on = [[false, "Off"], [true, "On"]];
const SETTINGS = [
  { id: "visible", name: "Note time", hint: "Time in view, and as a green number. Less is faster.", value: .8, min: .2, max: 2, step: .02, show: showSpeed },
  { id: "judge", name: "Judging", hint: "LR2 (Easy) also counts empty presses.", value: "touch", choices: [["touch", "Touch"], ["lr2", "LR2"]] },
  { id: "layout", name: "Keys", value: "rows", choices: [["rows", "Two rows"], ["even", "One row"]] },
  { id: "slide", name: "Slide across keys", hint: "Each key a finger slides onto is pressed.", value: true, choices: on },
  { id: "height", name: "Key height", value: 37, min: 20, max: 55, step: 1, show: (v) => `${v}%` },
  { id: "side", name: "Scratch side", value: "left", choices: [["left", "Left"], ["right", "Right"]] },
  { id: "autoScratch", name: "Auto scratch", value: false, choices: on },
  { id: "auto", name: "Autoplay", value: false, choices: on },
  { id: "fps", name: "Show FPS", value: true, choices: on },
  { id: "music", name: "Music offset", hint: "Notes come before the sound: raise it.", value: 0, min: -300, max: 500, step: 5, show: (v) => `${v} ms` },
  { id: "touch", name: "Touch offset", hint: "Your hits are judged late: raise it.", value: 0, min: -200, max: 200, step: 5, show: (v) => `${v} ms` },
];
const set = Object.fromEntries(SETTINGS.map((s) => [s.id, s.value]));
try {
  const saved = JSON.parse(localStorage.getItem(STORE)) || {};
  for (const s of SETTINGS) {
    const value = saved[s.id];
    if (s.choices ? s.choices.some(([v]) => v === value) : value >= s.min && value <= s.max) set[s.id] = value;
  }
} catch { /* storage is off or empty */ }

function keep(id, value) {
  set[id] = value;
  try { localStorage.setItem(STORE, JSON.stringify(set)); } catch { /* not kept */ }
}

function change(id, value) {
  keep(id, value);
  showSettings();
  layOut();
}

function showSettings() {
  const focused = document.activeElement?.dataset.key;
  $("settings").replaceChildren(...SETTINGS.map((s) => {
    const row = element("div", "setting"), text = element("div", "", s.name), control = element("div");
    if (s.hint) text.append(element("small", "", s.hint));
    const button = (label, key, act) => {
      const node = element("button", "", label);
      node.type = "button";
      node.dataset.key = `${s.id}${key}`;
      node.addEventListener("click", act);
      control.append(node);
      return node;
    };
    if (s.choices) {
      for (const [value, label] of s.choices) {
        const node = button(label, value, () => change(s.id, value));
        node.setAttribute("aria-label", `${s.name}: ${label}`);
        node.setAttribute("aria-pressed", String(set[s.id] === value));
      }
    } else {
      const step = (label, by, word) => {
        const next = Math.round((set[s.id] + by) * 100) / 100;
        const node = button(label, by, () => change(s.id, next));
        node.className = "step";
        node.setAttribute("aria-label", `${s.name}: ${word}`);
        node.disabled = next < s.min || next > s.max;
      };
      step("−", -s.step, "less");
      control.append(element("output", "", s.show(set[s.id])));
      step("+", s.step, "more");
    }
    row.append(text, control);
    return row;
  }));
  if (focused) $("settings").querySelector(`[data-key="${focused}"]`)?.focus();
}

/* Where everything is. Lane 0 is the scratch. */

const canvas = $("game");
let song = null, chart = null, lanes = [], mainBpm = 120, run = null, playing = false;
let g, width = 0, height = 0, line = 0, left = 0, right = 0;
let columns = []; // for each lane: x and width of its notes
let keys = [];    // for each lane: the rectangle to press

function layOut() {
  width = canvas.clientWidth;
  height = canvas.clientHeight;
  if (!width || !height) return;
  g = painter(canvas, width, height, Math.min(devicePixelRatio || 1, 2), { alpha: false });
  line = Math.round(height * (1 - set.height / 100));
  $("menu").style.setProperty("--menu", line >= 560 ? `${line - 12}px` : "100%");
  const wide = Math.min(width, height * .75), count = lanes.length - 1;
  left = (width - wide) / 2;
  right = left + wide;
  if (count > 0) {
    const mirror = set.side === "right";
    const disc = set.layout === "rows" ? wide * .2 : wide * 1.35 / (count + 1.35);
    const from = mirror ? left : left + disc, area = wide - disc, lane = area / count;
    columns = lanes.map((_, i) => (i ? { x: from + (i - 1) * lane, w: lane }
      : { x: mirror ? right - disc : left, w: disc }));
    const top = line + 14, tall = height - top - 12; // off the edge, where Android has gestures
    keys = columns.map(({ x, w }, i) => {
      if (!i || set.layout === "even") return { x, y: top, w, h: tall };
      const size = area / Math.ceil(count / 2); // odd keys touch each other; even keys sit between them
      return i % 2 ? { x: from + (i - 1) / 2 * size, y: top + tall * .46, w: size, h: tall * .54 }
        : { x: from + (i / 2 - .4) * size, y: top, w: size * .8, h: tall * .46 };
    });
  }
  draw();
}

const awayFrom = (key, x, y) =>
  Math.hypot(Math.max(key.x - x, 0, x - key.x - key.w), Math.max(key.y - y, 0, y - key.y - key.h));

// The key nearest to a touch, so a finger between two keys still counts.
function laneAt(x, y) {
  if (y < line - 24 || !keys.length) return -1;
  let best = -1, least = 60;
  keys.forEach((key, i) => {
    const away = awayFrom(key, x, y);
    if (away < least) [best, least] = [i, away];
  });
  return best;
}

/* Music and its clock */

let audio = null, buffer = null, source = null, startAt = 0, startFrom = 0;
let gap = null, latency = 0;

// The audio clock moves in jumps; the clock of the page and of touches does not. The
// distance between them is followed slowly, so notes move smoothly and stay with the music.
function readClock() {
  const raw = audio.currentTime - performance.now() / 1000;
  const late = audio.outputLatency || audio.baseLatency || 0;
  if (gap === null || Math.abs(raw - gap) > .06) [gap, latency] = [raw, late];
  gap += (raw - gap) * .04;
  latency += (late - latency) * .04;
}
// The place in the song that is heard at a time of the page's clock, in milliseconds.
const songTime = (ms) => ms / 1000 + gap - latency - startAt + startFrom - set.music / 1000;

function stopMusic() {
  if (source) source.stop();
  source = null;
}

function startMusic(from) {
  stopMusic();
  gap = null;
  startAt = audio.currentTime + .05;
  startFrom = from;
  if (!buffer || from >= buffer.duration) return;
  source = audio.createBufferSource();
  source.buffer = buffer;
  source.connect(audio.destination);
  if (from < 0) source.start(startAt - from); else source.start(startAt, from);
}

/* Judging */

function newRun() {
  const queues = lanes.map(() => []);
  const ends = new Map(chart.holds.map((h) => [`${h.lane}:${h.beat}`, h]));
  for (const note of chart.notes) {
    queues[note.lane].push({ time: note.time, beat: note.beat, hold: ends.get(`${note.lane}:${note.beat}`), done: false });
  }
  const mine = (i) => !set.auto && !(set.autoScratch && !i);
  return {
    queues, next: lanes.map(() => 0), held: lanes.map(() => null), mine: lanes.map((_, i) => mine(i)),
    total: queues.reduce((sum, q, i) => sum + (mine(i) || set.auto ? q.length : 0), 0),
    counts: [0, 0, 0, 0, 0], early: 0, late: 0, errors: [], drops: 0,
    combo: 0, best: 0, last: null, empty: 0, judging: set.judge, within: WINDOWS[set.judge], time: -2, gaps: [], assisted: set.auto ? "Autoplay" : set.autoScratch ? "Auto scratch" : "",
  };
}

const glow = []; // for each lane: when it was last lit, on the page's clock
const flash = []; // for each lane: when a note was last hit, and its color
const down = lanes.map(() => 0);

function score(lane, note, judge, error) {
  note.done = true;
  run.counts[judge] += 1;
  run.combo = judge < 3 ? run.combo + 1 : 0;
  run.best = Math.max(run.best, run.combo);
  if (judge && judge < MISS) run[error < 0 ? "early" : "late"] += 1;
  run.last = { judge, error, at: performance.now() };
  if (judge < 3) flash[lane] = { at: performance.now(), color: JUDGES[judge].color };
  if (note.hold && judge < 3) run.held[lane] = note;
}

function press(lane, ms) {
  glow[lane] = performance.now();
  if (!playing || !run.mine[lane]) return;
  const time = songTime(ms) - set.touch / 1000, queue = run.queues[lane];
  let i = run.next[lane];
  while (queue[i]?.done) i += 1;
  // A note that is already well past gives way to a nearer one after it.
  while (queue[i + 1] && time - queue[i].time > run.within[2]
    && Math.abs(time - queue[i + 1].time) < time - queue[i].time) {
    score(lane, queue[i], MISS, 0);
    i += 1;
  }
  run.next[lane] = i;
  const note = queue[i];
  if (!note) return;
  const error = time - note.time, judge = run.within.findIndex((most) => Math.abs(error) <= most);
  if (judge < 0) {
    if (run.judging === "lr2" && error < 0 && error >= -EMPTY) run.empty += 1; // keeps the combo
    return;
  }
  score(lane, note, judge, error);
  run.next[lane] += 1;
  run.errors.push(error);
}

// Letting go of a long note too early breaks the combo. The scratch does not need holding.
function release(lane, ms) {
  const note = run && run.held[lane];
  if (!note || !playing || !lane || !run.mine[lane]) return;
  run.held[lane] = null;
  if (songTime(ms) - set.touch / 1000 >= note.hold.endTime - run.within[BAD]) return;
  run.drops += 1;
  run.combo = 0;
  run.last = { judge: MISS, error: 0, at: performance.now() };
}

function passNotes(time) {
  run.queues.forEach((queue, lane) => {
    const mine = run.mine[lane], limit = mine ? time - set.touch / 1000 - run.within[BAD] : time;
    let i = run.next[lane];
    for (; queue[i] && (queue[i].done || queue[i].time < limit); i++) {
      if (queue[i].done) continue;
      if (mine) score(lane, queue[i], MISS, 0);
      else {
        glow[lane] = performance.now();
        if (set.auto) score(lane, queue[i], 0, 0);
        else {
          queue[i].done = true;
          if (queue[i].hold) run.held[lane] = queue[i];
        }
      }
    }
    run.next[lane] = i;
    if (run.held[lane] && time >= run.held[lane].hold.endTime) run.held[lane] = null;
  });
}

/* Touches */

const fingers = new Map();
const TURN = 14; // how far a finger on the scratch must come back to count again
const LEAVE = 8; // how far a finger must be off its key to slide onto the next one

function hold(id, lane, x, y, ms) {
  fingers.set(id, { lane, x, y, ms, far: y, way: 0 });
  down[lane] = (down[lane] || 0) + 1;
  press(lane, ms);
}

function lift(id, ms) {
  const finger = fingers.get(id);
  if (!finger) return;
  fingers.delete(id);
  letGo(finger.lane, ms);
}

function letGo(lane, ms) {
  down[lane] -= 1;
  if (!down[lane]) release(lane, ms);
}

// A quick slide jumps over whole keys between two events, so the line between them is
// followed in small steps, each with its own time.
function slide(finger, x, y, ms) {
  const from = { x: finger.x, y: finger.y, ms: finger.ms };
  [finger.x, finger.y, finger.ms] = [x, y, ms];
  const steps = Math.ceil(Math.hypot(x - from.x, y - from.y) / 6);
  for (let i = 1; i <= steps; i++) {
    const part = i / steps, at = from.ms + (ms - from.ms) * part;
    const px = from.x + (x - from.x) * part, py = from.y + (y - from.y) * part;
    if (awayFrom(keys[finger.lane], px, py) < LEAVE) continue;
    const lane = laneAt(px, py);
    if (lane < 1 || lane === finger.lane) continue; // never onto the scratch by accident
    letGo(finger.lane, at);
    finger.lane = lane;
    down[lane] += 1;
    press(lane, at);
  }
}

canvas.addEventListener("pointerdown", (event) => {
  if (event.pointerType === "mouse" && event.button) return;
  const lane = laneAt(event.clientX, event.clientY);
  if (lane >= 0) hold(event.pointerId, lane, event.clientX, event.clientY, event.timeStamp);
  if (!playing) requestAnimationFrame(idle);
});
canvas.addEventListener("pointermove", (event) => {
  const finger = fingers.get(event.pointerId);
  if (!finger) return;
  if (finger.lane) {
    if (!set.slide) return;
    const events = event.getCoalescedEvents?.() || []; // every place since the last frame
    for (const { clientX, clientY, timeStamp } of events.length ? events : [event]) slide(finger, clientX, clientY, timeStamp);
    return;
  }
  const moved = event.clientY - finger.far;
  if (!finger.way) {
    if (Math.abs(moved) > TURN) [finger.way, finger.far] = [Math.sign(moved), event.clientY];
  } else if (moved * finger.way > 0) finger.far = event.clientY;
  else if (Math.abs(moved) > TURN) {
    [finger.way, finger.far] = [-finger.way, event.clientY];
    press(0, event.timeStamp);
  }
});
for (const name of ["pointerup", "pointercancel"]) {
  addEventListener(name, (event) => lift(event.pointerId, event.timeStamp));
}
// No long-press menu, scrolling or zoom on the keys.
canvas.addEventListener("touchstart", (event) => event.cancelable && event.preventDefault(), { passive: false });
addEventListener("contextmenu", (event) => event.preventDefault());
addEventListener("keydown", (event) => {
  if (event.code === "Escape" && playing) return pause();
  if (playing && (event.code === "ArrowUp" || event.code === "ArrowDown")) {
    event.preventDefault();
    return setSpeed(event.code === "ArrowUp" ? -1 : 1);
  }
  const lane = (KEYBOARD[lanes.length - 1] || []).indexOf(event.code);
  if (!playing || lane < 0) return;
  event.preventDefault();
  if (!event.repeat && !fingers.has(event.code)) hold(event.code, lane, 0, 0, event.timeStamp);
});
addEventListener("keyup", (event) => lift(event.code, event.timeStamp));

/* Drawing */

function draw() {
  if (!g) return;
  const now = performance.now();
  box(g, 0, 0, width, height, COLORS.back);
  if (!chart) return;
  box(g, left, 0, right - left, line, COLORS.panel);
  columns.forEach(({ x, w }, i) => {
    if (!i) box(g, x, 0, w, line, COLORS.scratch);
    const lit = down[i] ? 1 : Math.max(0, 1 - (now - (glow[i] ?? -1e9)) / 120);
    for (let q = 0; lit && q < 6; q++) box(g, x, line - (q + 1) * line * .05, w, line * .05, lanes[i].color, lit * .22 * (1 - q / 6));
    box(g, x - .5, 0, 1, line, "#fff", .12);
  });
  if (run) drawNotes(now);
  box(g, left, line, right - left, 4, COLORS.red);
  drawKeys(now);
}

function drawNotes(now) {
  const time = run.time, at = chart.beatAt(time);
  const beat = line / (set.visible * mainBpm / 60), top = at + line / beat + .3;
  const y = (b) => line - (b - at) * beat, tall = Math.max(12, height / 75);
  for (let i = Math.max(after(chart.bars, at, (b) => b.beat) - 1, 0); i < chart.bars.length && chart.bars[i].beat < top; i++) {
    if (chart.bars[i].beat >= at) box(g, left, y(chart.bars[i].beat) - .5, right - left, 1, "#fff", .35);
  }
  run.queues.forEach((queue, lane) => {
    const { x, w } = columns[lane], color = lanes[lane].color;
    const body = (note, from) => {
      const end = Math.max(y(note.hold.end), 0);
      box(g, x + w * .15, end, w * .7, Math.max(from - end, 0), color, run.held[lane] === note ? .8 : .45);
    };
    if (run.held[lane]) body(run.held[lane], line);
    for (let i = run.next[lane]; i < queue.length && queue[i].beat < top; i++) {
      const note = queue[i];
      if (note.done) continue;
      const place = Math.min(y(note.beat), line + 4); // a note just missed waits at the line
      if (note.hold) body(note, place);
      box(g, x + 2, place - tall, w - 4, tall, color, note.time < time ? .5 : 1);
    }
    const hit = flash[lane] ? 1 - (now - flash[lane].at) / 180 : 0;
    if (hit > 0) box(g, x + 1, line - tall * 1.5, w - 2, tall * 1.5, flash[lane].color, hit * .9);
  });

  const middle = (left + right) / 2, last = run.last;
  if (run.combo > 1) label(g, middle, line * .5, String(run.combo), 56, "rgba(255,255,255,.85)", "center", true);
  if (last && now - last.at < 600) {
    const judge = JUDGES[last.judge] || { name: "Miss", color: COLORS.dim };
    label(g, middle, line * .5 + 38, judge.name, 28, judge.color, "center", true);
    if (last.judge && last.judge < MISS) {
      label(g, middle, line * .5 + 62, last.error < 0 ? "Early" : "Late", 16, last.error < 0 ? COLORS.blue : COLORS.amber, "center", true);
    }
  }
  if (run.assisted) label(g, left + 12, 28, run.assisted, 14, COLORS.dim, "left", true);
  if (now - speedAt < 1200) label(g, middle, line * .2, showSpeed(set.visible), 24, COLORS.white, "center", true);
  if (set.fps) label(g, left + 12, 50, `${rate} fps${screenRate()}`, 14, COLORS.dim, "left", true);
  box(g, left, 0, (right - left) * Math.max(0, Math.min(1, time / chart.last)), 3, COLORS.white, .8);
}

function drawKeys(now) {
  keys.forEach((key, i) => {
    const lit = down[i] ? 1 : Math.max(0, 1 - (now - (glow[i] ?? -1e9)) / 120);
    const shape = () => {
      g.beginPath();
      g.roundRect(key.x + 3, key.y + 3, key.w - 6, key.h - 6, 14);
      g.fill();
    };
    g.fillStyle = "#2a2e38";
    shape();
    g.globalAlpha = .18 + lit * .72;
    g.fillStyle = lanes[i].color;
    shape();
    g.globalAlpha = 1;
    label(g, key.x + key.w / 2, key.y + key.h / 2 + 7, i ? lanes[i].name : "Scratch", i ? 20 : 15, lit > .5 ? COLORS.back : COLORS.white, "center", true);
  });
}

// Keys also light up in the menu, to try the layout.
function idle() {
  if (playing) return;
  draw();
  if (fingers.size || glow.some((at) => performance.now() - at < 150)) requestAnimationFrame(idle);
}

/* Playing */

// Faster or slower notes during a song. The menu is brought up to date when it opens.
let speedAt = -1e9;
function setSpeed(way) {
  const { min, max, step: by } = SETTINGS.find((s) => s.id === "visible");
  keep("visible", Math.max(min, Math.min(max, Math.round((set.visible + way * by) * 100) / 100)));
  speedAt = performance.now();
}

// Real frames, counted from the times the browser gives for them.
let frameAt = 0, rate = 0, counted = 0, countFrom = 0;
function countFrame(ms) {
  if (frameAt && ms > frameAt) run.gaps.push(ms - frameAt);
  frameAt = ms;
  counted += 1;
  if (countFrom && ms - countFrom < 500) return;
  if (countFrom) rate = Math.round(counted * 1000 / (ms - countFrom));
  [counted, countFrom] = [0, ms];
}
// The Android app tells how often the screen is drawn; a browser does not.
const screenRate = () => (window.AndroidApp ? ` / ${Math.round(AndroidApp.screenRate())} Hz` : "");

function frameFacts(gaps) {
  if (gaps.length < 100) return "";
  const sorted = [...gaps].sort((a, b) => a - b), usual = sorted[sorted.length >> 1];
  const slow = gaps.filter((ms) => ms > usual * 1.5).length;
  const average = gaps.length * 1000 / gaps.reduce((sum, ms) => sum + ms, 0);
  return `Average ${average.toFixed(1)} fps${screenRate()}, ${slow} slow frames of ${gaps.length}, longest ${Math.round(sorted[sorted.length - 1])} ms.`;
}

function step(ms) {
  if (!playing) return;
  countFrame(ms);
  readClock();
  run.time = songTime(performance.now());
  passNotes(run.time);
  draw();
  if (run.time > Math.max(chart.last + 1.5, buffer ? Math.min(buffer.duration, chart.last + 4) : 0)) finish();
  else requestAnimationFrame(step);
}

let starting = false;
async function begin(fresh) {
  if (starting || playing || !chart) return;
  starting = true;
  document.activeElement?.blur(); // Space is a key now, not the button
  if (!window.AndroidApp && document.fullscreenEnabled && !document.fullscreenElement) {
    document.documentElement.requestFullscreen({ navigationUI: "hide" }).catch(() => {});
  }
  try {
    await audio.resume();
  } catch (error) {
    console.error(error);
    $("status").textContent = "The sound could not start. Press Play again.";
    $("status").hidden = false;
    return;
  } finally {
    starting = false;
  }
  if (document.hidden) return;
  if (fresh) run = newRun();
  run.held.fill(null);
  startMusic(fresh ? -2 : Math.max(-2, run.time + set.music / 1000 - 1.5)); // back a little, to find the rhythm
  readClock();
  playing = true;
  frameAt = countFrom = counted = rate = 0;
  $("menu").hidden = true;
  $("tools").hidden = false;
  requestAnimationFrame(step);
}

function halt() {
  playing = false;
  stopMusic();
  fingers.clear();
  down.fill(0);
  $("tools").hidden = true;
  showSettings();
  $("menu").hidden = false;
  $("menu").scrollTop = 0;
}

function pause() {
  if (!playing) return;
  halt();
  $("results").hidden = true;
  $("resume").hidden = false;
  $("play").textContent = "Start over";
  $("play").classList.remove("primary");
  draw();
}

function reset() {
  run = null;
  $("results").hidden = $("resume").hidden = true;
  $("play").textContent = "Play";
  $("play").classList.add("primary");
}

function finish() {
  const { counts, total, best, drops, early, late, errors, assisted, gaps, empty, judging } = run;
  halt();
  reset();
  const points = counts.reduce((sum, n, i) => sum + n * (JUDGES[i]?.points || 0), 0);
  const part = points / Math.max(total * 2, 1);
  $("rate").textContent = `${GRADES[Math.floor(part * 9 + 1e-9)] || "AAA"} · ${(100 * part).toFixed(1)}%`;
  $("how").textContent = [`EX score ${points} / ${total * 2}`, judging === "lr2" ? "LR2 judging" : "Touch judging", assisted]
    .filter(Boolean).join(" · ");
  const rows = [...JUDGES.map((j, i) => [j.name, counts[i]]), ["Miss", counts[MISS]], ["Best combo", `${best} / ${total}`]];
  if (judging === "lr2") rows.push(["Empty", empty]);
  if (drops) rows.push(["Let go early", drops]);
  $("counts").replaceChildren(...rows.map(([name, value]) => {
    const row = element("div");
    row.append(element("dt", "", name), element("dd", "", String(value)));
    return row;
  }));
  // The usual error of the hits shows how far the touch offset is off.
  const middle = Math.round(errors.sort((a, b) => a - b)[errors.length >> 1] * 1000);
  const enough = errors.length >= 30;
  $("timing").textContent = enough
    ? `Early ${early}, late ${late}. Your hits are usually ${Math.abs(middle)} ms ${middle < 0 ? "early" : "late"}.` : "";
  $("frames").textContent = frameFacts(gaps);
  const next = Math.max(-200, Math.min(200, Math.round((set.touch + middle) / 5) * 5));
  $("fix").hidden = !enough || next === set.touch;
  $("fix").textContent = `Set touch offset to ${next} ms`;
  $("fix").onclick = () => { change("touch", next); $("fix").hidden = true; };
  $("results").hidden = false;
  $("play").textContent = "Play again";
  draw();
}

function choose(index) {
  const saved = song.charts[index];
  chart = decode(saved);
  lanes = lanesFor(saved.keys);
  down.length = glow.length = flash.length = 0;
  lanes.forEach(() => down.push(0));
  const amounts = new Map(); // the tempo with the most notes sets how fast they fall
  for (const time of chart.times) {
    const { bpm } = chart.pointAt(time + 1e-6);
    amounts.set(bpm, (amounts.get(bpm) || 0) + 1);
  }
  mainBpm = [...amounts].sort((a, b) => b[1] - a[1])[0][0];
  for (const button of $("charts").children) button.setAttribute("aria-pressed", String(Number(button.value) === index));
  reset();
  layOut();
}

async function load() {
  const query = new URLSearchParams(location.search);
  const id = query.get("id") || DEFAULT_SONG;
  if (!/^[\w-]+$/.test(id)) { $("status").textContent = "This link does not name a song."; return; }
  try {
    const response = await fetch(`data/charts/${id}.json`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    song = await response.json();
  } catch (error) {
    console.error(error);
    return offerRetry("The chart could not be loaded.", load);
  }
  const usable = song.charts.map((c, i) => [c, i]).filter(([c]) => c.notes && (c.keys === 7 || c.keys === 5))
    .sort(([a], [b]) => (a.level ?? 99) - (b.level ?? 99));
  if (!usable.length) { $("status").textContent = "This test needs a chart with 5 or 7 keys."; return; }
  $("title").replaceWith(Object.assign(original("h1", "", titleOf(song)), { id: "title" }));
  $("artist").textContent = song.artist || "Unknown artist";
  $("charts").replaceChildren(...usable.map(([saved, i]) => {
    const { name } = chartLabel(saved, song);
    const button = element("button", "", `${name} ${saved.level ?? "?"} · ${saved.notes} notes`);
    button.type = "button";
    button.value = i;
    button.addEventListener("click", () => choose(i));
    return button;
  }));
  const wanted = Number(query.get("chart")) - 1;
  const first = usable.find(([, i]) => i === wanted) || usable.find(([c]) => c.difficulty === 3) || usable[0];
  choose(first[1]);

  $("status").textContent = "Loading the music…";
  audio = new AudioContext({ latencyHint: "interactive" });
  // A call or another app may take the sound away.
  audio.addEventListener("statechange", () => audio.state !== "running" && pause());
  try {
    if (!usable.some(([c]) => c.audio)) throw new Error("no music");
    const response = await fetch(`data/audio/${id}.mp3`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    buffer = await audio.decodeAudioData(await response.arrayBuffer());
    $("status").hidden = true;
    $("credit").replaceChildren("Music: ", original("span", "", song.credit || song.artist || "Unknown artist"));
  } catch (error) {
    console.error(error);
    $("status").textContent = "The music could not be loaded. The chart plays without it.";
  }
  $("play").disabled = false;
}

$("play").addEventListener("click", () => begin(true));
$("resume").addEventListener("click", () => begin(false));
$("pause").addEventListener("click", pause);
// While other fingers are on the keys the browser makes no click, so these act on the touch.
for (const [id, way] of [["faster", -1], ["slower", 1]]) {
  $(id).addEventListener("pointerdown", () => setSpeed(way));
  $(id).addEventListener("click", (event) => event.detail || setSpeed(way)); // from a keyboard
}
document.addEventListener("visibilitychange", () => document.hidden && pause());
new ResizeObserver(layOut).observe(canvas);
showSettings();
load();
