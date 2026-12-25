"use strict";

// Shared by the song list and the chart page.
const DIFFICULTIES = ["beginner", "normal", "hyper", "another", "insane"];
const $ = (id) => document.getElementById(id);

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

// Loading failed: say so, and offer to run `again` without leaving the page.
let retried = false;
function offerRetry(text, again) {
  const button = element("button", "button primary", "Try again");
  button.type = "button";
  button.addEventListener("click", () => {
    retried = true;
    button.remove();
    $("status").textContent = "Loading…";
    again();
  });
  $("status").textContent = text;
  $("status").after(button);
  if (retried) button.focus(); // the button pressed before this one is gone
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

// The name shown for a chart, and the difficulty that colors its level.
function chartLabel(chart, song) {
  const full = chartName(chart, song);
  const difficulty = difficultyOf(chart, song, full);
  return { name: full.replace(/^\[([^[\]]+)\]$/, "$1") || difficulty.toUpperCase() || "Chart", difficulty };
}

function setLevel(node, chart, difficulty) {
  node.className = `level ${difficulty}`;
  node.replaceChildren(element("span", "hidden", "Level "), String(chart.level ?? "?"));
}

const titleOf = (song) => song.title || (song.charts.find((c) => c.title) || {}).title || "Unknown title";

function formatRange(low, high) {
  if (low === null) return "?";
  return low === high ? String(low) : `${low}–${high}`;
}
