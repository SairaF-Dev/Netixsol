"""Build unified Week 15 (Days 1-5) Logistics Workbench for Hugging Face Spaces."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
import joblib
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED = PROJECT_ROOT / "data" / "processed"
MODELS_D2 = PROJECT_ROOT / "models" / "day2"
MODELS_D4 = PROJECT_ROOT / "models" / "day4"
MAPS_D1 = PROJECT_ROOT / "reports" / "day1" / "maps"
FIGS_D1 = PROJECT_ROOT / "reports" / "day1" / "figures"
FIGS_D2 = PROJECT_ROOT / "reports" / "day2" / "figures"
MAPS_D3 = PROJECT_ROOT / "reports" / "day3" / "maps"
FIGS_D3 = PROJECT_ROOT / "reports" / "day3" / "figures"
FIGS_D4 = PROJECT_ROOT / "reports" / "day4" / "figures"
SHOTS_D5 = PROJECT_ROOT / "reports" / "day5" / "screenshots"
STATIC_D5 = PROJECT_ROOT / "src" / "raftar" / "realtime" / "static"


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>RaftarExpress — Lahore AI Logistics Platform</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=Instrument+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" />
  <script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"></script>
  <style>
    /*
      VOICE   an ops lead briefing a colleague: plain words, one number that matters per tile
      IDEA    a dispatch board on warm paper; ink for structure, amber only where the answer is
      COLOUR  paper #F7F4EE, ink #1C1A16, amber marks #E08A1E, amber text #9A520A; green/red only for status
      TYPE    Instrument Sans for everything; IBM Plex Mono only for numbers in tables and readouts
      LAYOUT  quiet sidebar, page title on the paper (no banner box), cards with hairline borders
    */
    :root {
      --bg: #f7f4ee;
      --surface: #fffdf9;
      --sidebar-bg: #f1ede4;
      --border: #e4ddcf;
      --border-strong: #c9bfab;
      --ink: #1c1a16;
      --ink-2: #3c3830;
      --muted: #6b6356;
      --subtle: #efe9dd;
      --track: #efe9dd;
      --mark: #e08a1e;          /* amber for bars, sliders, highlights (never for small text) */
      --mark-soft: #fbead2;
      --accent: #9a520a;        /* amber dark enough for text and for white-on-amber */
      --accent-hover: #7f4308;
      --accent-soft: #fbead2;
      --accent-bd: #f0cf9e;
      --neutral-mark: #c4baa6;
      --pos-ink: #1f6b4f;
      --pos-bg: #e1efe7;
      --pos-bd: #bfdccc;
      --warn-ink: #8a4a06;
      --warn-bg: #fbead2;
      --warn-bd: #f0cf9e;
      --neg-ink: #b3361f;
      --neg-bg: #f9e3dd;
      --neg-bd: #efc0b4;
      --sans: "Instrument Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --num: "IBM Plex Mono", ui-monospace, monospace;
    }
    * { box-sizing: border-box; }
    html { font-size: 16px; height: 100%; margin: 0; }
    body {
      height: 100%;
      margin: 0;
      font-family: var(--sans);
      background: var(--bg);
      color: var(--ink);
      font-size: 0.875rem;
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }
    .mono { font-family: var(--num); font-variant-numeric: tabular-nums; }
    strong { font-weight: 600; }
    code {
      font-family: var(--num);
      font-size: 0.92em;
      background: var(--subtle);
      padding: 1px 5px;
      border-radius: 3px;
    }
    .sr-only {
      position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
      overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
    }
    .skip-link {
      position: fixed; top: -48px; left: 16px; z-index: 100;
      background: var(--ink); color: #fff; padding: 10px 14px; border-radius: 5px;
      font-size: 0.8125rem; font-weight: 600; text-decoration: none;
    }
    .skip-link:focus { top: 12px; }
    button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible,
    summary:focus-visible, [tabindex]:focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition-duration: 0.01ms !important;
        animation-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }
    }

    /* ---------------- shell & sidebar ---------------- */
    .app-shell { display: grid; grid-template-columns: 248px minmax(0, 1fr); min-height: 100vh; }
    .sidebar {
      background: var(--sidebar-bg);
      border-right: 1px solid var(--border);
      position: sticky; top: 0; height: 100vh; overflow-y: auto;
      display: flex; flex-direction: column; z-index: 40;
    }
    .brand-block { padding: 20px 20px 14px; }
    .brand-row { display: flex; align-items: center; gap: 9px; }
    .brand-badge {
      width: 11px; height: 11px; border-radius: 2px; background: var(--mark);
      transform: skewX(-14deg); flex: none;
    }
    .brand-title { font-size: 17px; font-weight: 700; letter-spacing: -0.02em; color: var(--ink); }
    .brand-sub { font-size: 0.8125rem; color: var(--muted); margin-top: 3px; padding-left: 20px; }

    .nav-scroll { padding: 4px 12px 20px; flex: 1; }
    .nav-group { margin-bottom: 10px; }
    .nav-group-label {
      font-size: 0.75rem; font-weight: 500; color: var(--muted);
      padding: 12px 10px 4px; display: flex; gap: 6px; align-items: baseline;
    }
    .nav-group-tag { font-weight: 600; color: var(--ink-2); order: -1; }
    .side-btn {
      width: 100%; min-height: 34px; text-align: left;
      background: transparent; border: 0; border-radius: 6px;
      color: var(--ink-2); font-family: inherit; font-size: 0.875rem; font-weight: 500;
      padding: 6px 10px; cursor: pointer; display: flex; align-items: center;
      transition: background 0.12s ease, color 0.12s ease;
    }
    .side-btn:hover { background: var(--subtle); color: var(--ink); }
    .side-btn.active { background: var(--mark-soft); color: var(--accent); font-weight: 600; }
    .side-footer {
      padding: 14px 20px; border-top: 1px solid var(--border);
      font-size: 0.75rem; color: var(--muted); line-height: 1.5;
    }

    /* ---------------- top bar ---------------- */
    .main-area { min-width: 0; display: flex; flex-direction: column; }
    .context-bar {
      position: sticky; top: 0; z-index: 30; height: 52px;
      background: rgba(247, 244, 238, 0.92);
      backdrop-filter: blur(6px);
      border-bottom: 1px solid var(--border);
      padding: 0 28px; display: flex; align-items: center; justify-content: space-between; gap: 12px;
    }
    .crumb-group { display: flex; align-items: center; gap: 8px; min-width: 0; }
    .menu-toggle {
      display: none; min-width: 40px; min-height: 40px; align-items: center; justify-content: center;
      background: var(--surface); border: 1px solid var(--border-strong); border-radius: 6px;
      padding: 6px 8px; cursor: pointer; color: var(--ink);
    }
    .crumb-sec { font-size: 0.8125rem; color: var(--muted); white-space: nowrap; }
    .crumb-sep { color: var(--border-strong); }
    .crumb-cur {
      font-size: 0.8125rem; font-weight: 600; color: var(--ink);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .header-actions { display: flex; align-items: center; gap: 14px; white-space: nowrap; }
    .health-pill { display: inline-flex; align-items: center; gap: 7px; font-size: 0.8125rem; color: var(--muted); }
    .health-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--pos-ink); display: inline-block; }
    .ghost-btn {
      min-height: 34px; background: transparent; color: var(--ink);
      border: 1px solid var(--border-strong); padding: 6px 12px;
      font-family: inherit; font-size: 0.8125rem; font-weight: 500; border-radius: 6px; cursor: pointer;
    }
    .ghost-btn:hover { background: var(--surface); }
    .drawer-backdrop { display: none; position: fixed; inset: 0; background: rgba(28, 26, 22, 0.35); z-index: 35; }
    @media (max-width: 1040px) {
      .app-shell { grid-template-columns: minmax(0, 1fr); }
      .sidebar {
        position: fixed; left: 0; top: 0; bottom: 0; width: 272px;
        transform: translateX(-102%); transition: transform 0.18s ease;
      }
      .sidebar.open { transform: translateX(0); }
      .drawer-backdrop.open { display: block; }
      .menu-toggle { display: inline-flex; }
      .health-pill { display: none; }
      .context-bar { padding: 0 14px; }
    }

    /* ---------------- page heading ---------------- */
    .view { display: none; padding: 30px 32px 56px; max-width: 1400px; width: 100%; margin: 0 auto; }
    .view.active { display: block; }
    .view-intro { margin-bottom: 24px; max-width: 820px; }
    .vi-eyebrow { font-size: 0.8125rem; font-weight: 500; color: var(--muted); margin-bottom: 6px; }
    .vi-title {
      font-size: clamp(1.5rem, 2.4vw, 1.875rem); font-weight: 700; letter-spacing: -0.025em;
      line-height: 1.15; margin: 0 0 10px; color: var(--ink); text-wrap: balance;
    }
    .vi-desc { margin: 0; font-size: 0.96875rem; color: var(--ink-2); max-width: 68ch; line-height: 1.6; }
    .vi-desc strong { color: var(--ink); }
    .vi-takeaway { display: none; }

    /* ---------------- grids & cards ---------------- */
    /* minmax(0, 1fr) stops wide nowrap tables from pushing columns past the viewport */
    .workbench { display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 16px; align-items: start; }
    .split-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 16px; }
    .split-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
    .split-4 { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
    .workbench > *, .split-2 > *, .split-3 > *, .split-4 > * { min-width: 0; }
    @media (max-width: 1100px) { .split-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    @media (max-width: 960px) { .workbench, .split-2, .split-3 { grid-template-columns: minmax(0, 1fr); } }
    @media (max-width: 560px) {
      .split-4 { grid-template-columns: minmax(0, 1fr); }
      .kv-list li { flex-direction: column; gap: 2px; }
      .view { padding: 20px 14px 40px; }
    }

    .box { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; }
    .box-hd {
      padding: 13px 16px 11px; border-bottom: 1px solid var(--border);
      font-size: 0.875rem; font-weight: 600; color: var(--ink);
      display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;
    }
    .box-hd label { font-weight: 600; }
    .box-bd { padding: 16px; }

    .stat-tile { border: 1px solid var(--border); background: var(--surface); padding: 14px 16px 13px; border-radius: 8px; }
    .stat-tile .sk { font-size: 0.8125rem; color: var(--muted); }
    .stat-tile .sv {
      font-family: var(--sans); font-variant-numeric: tabular-nums;
      font-size: clamp(1.375rem, 2vw, 1.75rem); font-weight: 600; letter-spacing: -0.02em;
      margin: 4px 0 2px; color: var(--ink); line-height: 1.2;
    }
    .stat-tile.highlight .sv { color: var(--accent); }
    .stat-tile .ss { font-size: 0.8125rem; color: var(--muted); }

    /* ---------------- status pills ---------------- */
    .pill {
      display: inline-block; padding: 2px 9px; border-radius: 99px;
      font-family: var(--sans); font-size: 0.75rem; font-weight: 500; white-space: nowrap;
    }
    .pill-pos { color: var(--pos-ink); background: var(--pos-bg); }
    .pill-warn { color: var(--warn-ink); background: var(--warn-bg); }
    .pill-neg { color: var(--neg-ink); background: var(--neg-bg); }
    .pill-info { color: var(--ink-2); background: var(--subtle); }
    #tblD4LlmTurns td, #tblD4CopilotLlm td { white-space: normal; vertical-align: top; line-height: 1.45; }
    #tblD4LlmTurns td:nth-child(1) { width: 30%; } #tblD4LlmTurns td:nth-child(2) { width: 14%; }
    #tblD4LlmTurns td:nth-child(4), #tblD4CopilotLlm td:nth-child(3) { width: 12%; }
    #tblD4CopilotLlm td:nth-child(1) { width: 26%; }
    .pill-neutral { color: var(--muted); background: var(--subtle); }
    .tier-tag {
      display: inline-block; padding: 2px 9px; font-size: 0.75rem; font-weight: 600;
      border-radius: 99px; border: 1px solid currentColor; white-space: nowrap;
    }

    /* ---------------- overview stage cards ---------------- */
    .d5-arch { display: grid; grid-template-columns: minmax(0, 1fr) 22px minmax(0, 1.1fr) 22px minmax(0, 1.1fr) minmax(0, 1fr); gap: 10px; align-items: center; }
    .d5-col { display: flex; flex-direction: column; gap: 8px; }
    .d5-arrow { color: var(--muted); font-size: 18px; text-align: center; }
    .d5-node { border-radius: 7px; padding: 9px 11px; font-size: 0.8125rem; line-height: 1.35; border: 1px solid var(--border); }
    .d5-node b { display: block; font-size: 0.875rem; margin-bottom: 2px; }
    .d5-node span { display: block; }
    .d5-node.soft { background: var(--surface); color: var(--ink-2); }
    .d5-node.amber { background: #c76a12; border-color: #c76a12; color: #fff; }
    .d5-node.ink { background: var(--ink); border-color: var(--ink); color: #f3eee6; }
    .d5-node.green { background: var(--pos-ink); border-color: var(--pos-ink); color: #fff; }
    .d5-note { font-size: 0.8125rem; color: var(--muted); margin: 10px 0 0; }
    .d5-tabs { display: inline-flex; gap: 6px; flex-wrap: wrap; }
    .d5-tabs .chip-btn.active { background: var(--ink); color: #fff; border-color: var(--ink); }
    .d5-code { background: #f6f2ea; border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; line-height: 1.6; white-space: pre-wrap; margin: 0; }
    @media (max-width: 960px) { .d5-arch { grid-template-columns: minmax(0, 1fr); } .d5-arrow { transform: rotate(90deg); } }
    .stage-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
    @media (max-width: 1180px) { .stage-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    @media (max-width: 680px) { .stage-grid { grid-template-columns: minmax(0, 1fr); } }
    .stage-card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px;
      display: flex; flex-direction: column; justify-content: space-between; gap: 14px;
    }
    .stage-step { font-size: 0.8125rem; font-weight: 500; color: var(--muted); }
    .stage-title { font-size: 1rem; font-weight: 600; margin: 2px 0 6px; letter-spacing: -0.01em; }
    .stage-story { font-size: 0.875rem; color: var(--ink-2); margin: 0; line-height: 1.55; }
    .stage-links { display: flex; flex-wrap: wrap; gap: 6px 14px; }
    .stage-links .chip-btn {
      background: none; border: 0; padding: 4px 0; min-height: 0; color: var(--accent);
      font-weight: 600; text-decoration: underline; text-decoration-color: var(--accent-bd);
      text-underline-offset: 3px;
    }
    .stage-links .chip-btn:hover { background: none; color: var(--accent-hover); text-decoration-color: currentColor; }
    .chip-btn {
      min-height: 34px; background: var(--surface); color: var(--ink);
      border: 1px solid var(--border-strong); border-radius: 99px; padding: 5px 13px;
      font-family: inherit; font-size: 0.8125rem; font-weight: 500; cursor: pointer;
      transition: background 0.12s ease, border-color 0.12s ease;
    }
    .chip-btn:hover { background: var(--subtle); border-color: var(--ink-2); }
    .chip-btn.active { background: var(--ink); color: #fff; border-color: var(--ink); }

    /* ---------------- tables & controls ---------------- */
    table { width: 100%; border-collapse: collapse; font-size: 0.8125rem; }
    th, td { padding: 8px 12px; border-bottom: 1px solid #efe9de; text-align: left; white-space: nowrap; }
    th {
      background: var(--surface); color: var(--muted); font-weight: 500; font-size: 0.75rem;
      border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 2;
    }
    td.num, th.num { text-align: right; font-family: var(--num); font-variant-numeric: tabular-nums; }
    th.num { font-family: var(--sans); }
    tr:hover td { background: #fbf7f0; }
    tr.selected-row td { background: var(--mark-soft) !important; font-weight: 600; }
    .order-select-btn {
      background: transparent; border: 1px solid var(--border-strong); border-radius: 5px;
      padding: 3px 8px; min-height: 28px; font-family: var(--num); font-size: 0.75rem;
      font-weight: 500; color: var(--ink); cursor: pointer;
    }
    .order-select-btn[aria-pressed="true"] { background: var(--ink); border-color: var(--ink); color: #fff; }
    .layer-fieldset { border: none; padding: 0; margin: 0; }
    .scroll-table { max-height: 320px; overflow: auto; }

    .layer-list { display: flex; flex-direction: column; gap: 4px; }
    .layer-item {
      display: flex; align-items: flex-start; gap: 9px; padding: 8px 10px;
      border: 1px solid transparent; border-radius: 6px; cursor: pointer; font-size: 0.8125rem;
    }
    .layer-item:hover { background: var(--subtle); }
    .layer-item.selected { background: var(--mark-soft); border-color: var(--accent-bd); font-weight: 600; }
    .layer-item input { margin-top: 3px; accent-color: var(--accent); }

    .kv-list { margin: 0; padding: 0; list-style: none; font-size: 0.8125rem; }
    .kv-list li { display: flex; justify-content: space-between; padding: 7px 0; border-bottom: 1px solid #efe9de; gap: 12px; }
    .kv-list li:last-child { border-bottom: none; }
    .kv-list .k { color: var(--muted); }
    .kv-list .v { font-family: var(--sans); font-variant-numeric: tabular-nums; font-weight: 600; text-align: right; color: var(--ink); }
    @media (max-width: 560px) { .kv-list .v { text-align: left; } }

    input[type="text"], input[type="number"], select {
      width: 100%; min-height: 40px; font-family: var(--sans); font-size: 0.875rem;
      padding: 8px 11px; border: 1px solid var(--border-strong); border-radius: 6px;
      background: var(--surface); color: var(--ink);
    }
    input[type="text"]:focus, select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(224, 138, 30, 0.18); outline: none; }
    input[type="range"] {
      -webkit-appearance: none; appearance: none; width: 100%; height: 28px;
      background: transparent; cursor: pointer; margin: 0;
    }
    input[type="range"]::-webkit-slider-runnable-track { height: 4px; background: var(--border); border-radius: 2px; }
    input[type="range"]::-moz-range-track { height: 4px; background: var(--border); border-radius: 2px; }
    input[type="range"]::-moz-range-progress { height: 4px; background: var(--mark); border-radius: 2px; }
    input[type="range"]::-webkit-slider-thumb {
      -webkit-appearance: none; width: 18px; height: 18px; margin-top: -7px; border-radius: 50%;
      background: var(--mark); border: 3px solid var(--surface); box-shadow: 0 0 0 1px var(--accent);
    }
    input[type="range"]::-moz-range-thumb {
      width: 14px; height: 14px; border-radius: 50%; background: var(--mark);
      border: 3px solid var(--surface); box-shadow: 0 0 0 1px var(--accent);
    }
    input[type="range"]:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
    .field { margin-bottom: 14px; }
    .field label {
      display: flex; justify-content: space-between; gap: 8px;
      font-size: 0.8125rem; font-weight: 500; color: var(--ink-2); margin-bottom: 3px;
    }
    .field label .mono { color: var(--ink); font-weight: 500; }
    .btn {
      min-height: 40px; background: var(--ink); color: #fff; border: 1px solid var(--ink);
      padding: 8px 16px; font-family: inherit; font-size: 0.875rem; font-weight: 600;
      border-radius: 6px; cursor: pointer; white-space: nowrap; transition: background 0.12s ease;
    }
    .btn:hover { background: #3a362e; }
    .raw-link { color: var(--accent); text-decoration: none; font-size: 0.8125rem; font-weight: 500; }
    .raw-link:hover { text-decoration: underline; }

    .note-text { font-size: 0.875rem; color: var(--ink-2); line-height: 1.6; margin: 0; }
    iframe.map-canvas { width: 100%; height: 540px; border: none; display: block; background: #ece6da; border-radius: 0 0 8px 8px; }
    /* same quiet basemap as the report maps: streets recede, data carries the colour */
    .leaflet-tile-pane { filter: grayscale(1) sepia(0.18) contrast(0.82) brightness(1.1); opacity: 0.9; }
    #livePinMap { width: 100%; height: 320px; border: 1px solid var(--border); border-radius: 6px; }

    /* ---------------- chat ---------------- */
    .chat-stream {
      background: var(--bg); border: 1px solid var(--border); border-radius: 8px;
      padding: 14px; height: 360px; overflow-y: auto;
      display: flex; flex-direction: column; gap: 12px; margin-bottom: 10px;
    }
    .msg-user {
      align-self: flex-end; max-width: 78%; background: var(--subtle); color: var(--ink);
      padding: 8px 12px; border-radius: 12px 12px 3px 12px; font-size: 0.875rem;
    }
    .msg-agent {
      align-self: flex-start; max-width: 90%; background: transparent;
      border-left: 2px solid var(--mark); padding: 2px 0 2px 12px;
      display: flex; flex-direction: column; gap: 6px;
    }
    .msg-meta { font-size: 0.75rem; color: var(--muted); }

    /* ---------------- ETA gauge ---------------- */
    .eta-bar-track {
      position: relative; height: 28px; background: var(--track);
      border-radius: 4px; margin-top: 6px; overflow: hidden;
    }
    .eta-bracket {
      position: absolute; top: 4px; bottom: 4px; background: var(--mark-soft);
      border: 1.5px solid var(--mark); border-radius: 3px; transition: left 0.18s ease, width 0.18s ease;
    }
    .eta-marker { position: absolute; top: 0; bottom: 0; width: 3px; transition: left 0.18s ease; }
    .eta-legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 0.8125rem; color: var(--muted); margin-top: 10px; }
    .eta-legend i { display: inline-block; width: 12px; height: 12px; border-radius: 2px; vertical-align: -2px; margin-right: 6px; }

    /* ---------------- figures & lightbox ---------------- */
    .fig-wrap { position: relative; }
    .fig-trigger {
      display: block; width: 100%; padding: 0; border: 1px solid var(--border); border-radius: 6px;
      background: #fff; cursor: zoom-in; overflow: hidden; transition: border-color 0.15s ease;
    }
    .fig-trigger:hover { border-color: var(--mark); }
    img.fig { width: 100%; display: block; background: #fff; }
    .fig-hint { display: none; }
    details.box > summary.box-hd { cursor: pointer; list-style: none; }
    details.box > summary.box-hd::-webkit-details-marker { display: none; }
    dialog#figModal {
      border: 1px solid var(--border-strong); border-radius: 10px; padding: 14px;
      max-width: 94vw; max-height: 92vh; background: #fff; box-shadow: 0 20px 50px rgba(0,0,0,0.25);
    }
    dialog#figModal::backdrop { background: rgba(28, 26, 22, 0.7); }
    dialog#figModal img { max-width: 90vw; max-height: 82vh; display: block; }

    /* ---------------- result cards & maths ---------------- */
    .res-card {
      border: 1px solid var(--border); background: var(--bg); padding: 14px 16px; border-radius: 8px;
      display: flex; flex-direction: column; gap: 9px;
    }
    .res-label { font-size: 0.8125rem; color: var(--muted); }
    .res-big { font-size: 1.5rem; font-weight: 600; letter-spacing: -0.02em; line-height: 1.2; }
    .conf-row {
      display: flex; justify-content: space-between; align-items: center; gap: 12px;
      padding-bottom: 8px; border-bottom: 1px solid var(--border);
    }
    .conf-bar-bg { flex: 1; height: 6px; background: var(--track); border-radius: 3px; overflow: hidden; }
    .conf-bar-fill { height: 100%; background: var(--pos-ink); transition: width 0.2s ease; }
    .parsed-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: 6px; }
    .parsed-cell { background: var(--surface); border: 1px solid var(--border); padding: 6px 8px; border-radius: 5px; }
    .parsed-cell .pk { font-size: 0.75rem; color: var(--muted); display: block; }
    .parsed-cell .pv { font-size: 0.8125rem; font-weight: 600; color: var(--ink); overflow-wrap: anywhere; }
    details.raw-json summary { cursor: pointer; font-size: 0.75rem; color: var(--muted); user-select: none; }
    details.raw-json pre { margin-top: 6px; }
    pre.code-block {
      margin: 0; padding: 10px 12px; background: var(--surface); border: 1px solid var(--border);
      border-radius: 6px; font-family: var(--num); font-size: 0.75rem; overflow-x: auto;
    }
    .math-list { margin: 0; padding: 0; list-style: none; }
    .math-list li {
      padding: 9px 2px; border-bottom: 1px solid #efe9de;
      display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap;
    }
    .math-list li:last-child { border-bottom: none; }
    .math-lbl { font-size: 0.8125rem; font-weight: 500; color: var(--muted); min-width: 160px; }
    .math-objective { padding: 10px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; margin-bottom: 10px; overflow-x: auto; }
    .brief-presc { border-left: 2px solid var(--mark); padding: 2px 0 2px 12px; margin-bottom: 12px; font-size: 0.875rem; color: var(--ink-2); }
    .brief-presc strong { color: var(--ink); }
    .section-label { font-size: 0.8125rem; font-weight: 600; color: var(--ink); margin: 4px 0 8px; }
  </style>
</head>
<body>
  <a href="#mainContent" class="skip-link">Skip to main workspace</a>
  <div id="a11yAnnouncer" class="sr-only" aria-live="polite" aria-atomic="true"></div>
  <div id="drawerBackdrop" class="drawer-backdrop" onclick="toggleMobileNav(false)"></div>

  <div class="app-shell">
    <!-- =================================================================== -->
    <!-- LEFT SIDEBAR NAVIGATION                                             -->
    <!-- =================================================================== -->
    <aside id="appSidebar" class="sidebar" aria-label="Workspace sidebar">
      <div class="brand-block">
        <div class="brand-row">
          <span class="brand-badge" aria-hidden="true"></span>
          <span class="brand-title">RaftarExpress</span>
        </div>
        <div class="brand-sub">Last-mile delivery, Lahore</div>
      </div>

      <nav class="nav-scroll" aria-label="Sections">
        <div class="nav-group">
          <button type="button" class="side-btn active" aria-current="page" data-view="overview" onclick="openView('overview')"><span>Overview</span></button>
        </div>
        <div class="nav-group">
          <div class="nav-group-label"><span>Map &amp; data</span><span class="nav-group-tag">Day 1</span></div>
          <button type="button" class="side-btn" data-view="d1-eda" onclick="openView('d1-eda')"><span>Delivery maps</span></button>
          <button type="button" class="side-btn" data-view="d1-geocoder" onclick="openView('d1-geocoder')"><span>Address geocoder</span></button>
          <button type="button" class="side-btn" data-view="d1-routing" onclick="openView('d1-routing')"><span>Road network</span></button>
          <button type="button" class="side-btn" data-view="d1-h3" onclick="openView('d1-h3')"><span>H3 hexagon grid</span></button>
          <button type="button" class="side-btn" data-view="d1-dataset" onclick="openView('d1-dataset')"><span>60-day dataset</span></button>
        </div>
        <div class="nav-group">
          <div class="nav-group-label"><span>Predictions</span><span class="nav-group-tag">Day 2</span></div>
          <button type="button" class="side-btn" data-view="d2-eta" onclick="openView('d2-eta')"><span>Delivery time</span></button>
          <button type="button" class="side-btn" data-view="d2-demand" onclick="openView('d2-demand')"><span>Demand forecast</span></button>
          <button type="button" class="side-btn" data-view="d2-cod" onclick="openView('d2-cod')"><span>COD refusal risk</span></button>
          <button type="button" class="side-btn" data-view="d2-prep" onclick="openView('d2-prep')"><span>Kitchen prep timing</span></button>
        </div>
        <div class="nav-group">
          <div class="nav-group-label"><span>Routing</span><span class="nav-group-tag">Day 3</span></div>
          <button type="button" class="side-btn" data-view="d3-routes" onclick="openView('d3-routes')"><span>Route planning</span></button>
          <button type="button" class="side-btn" data-view="d3-rolling" onclick="openView('d3-rolling')"><span>Batching &amp; re-planning</span></button>
          <button type="button" class="side-btn" data-view="d3-pareto" onclick="openView('d3-pareto')"><span>Fairness &amp; breaks</span></button>
          <button type="button" class="side-btn" data-view="d3-milp" onclick="openView('d3-milp')"><span>The maths</span></button>
        </div>
        <div class="nav-group">
          <div class="nav-group-label"><span>Simulation &amp; agents</span><span class="nav-group-tag">Day 4</span></div>
          <button type="button" class="side-btn" data-view="d4-twin" onclick="openView('d4-twin')"><span>Simulated city</span></button>
          <button type="button" class="side-btn" data-view="d4-rl" onclick="openView('d4-rl')"><span>Moving riders early</span></button>
          <button type="button" class="side-btn" data-view="d4-agent" onclick="openView('d4-agent')"><span>Customer agent</span></button>
          <button type="button" class="side-btn" data-view="d4-copilot" onclick="openView('d4-copilot')"><span>Ops copilot</span></button>
        </div>
        <div class="nav-group">
          <div class="nav-group-label"><span>Live platform</span><span class="nav-group-tag">Day 5</span></div>
          <button type="button" class="side-btn" data-view="d5-live" onclick="openView('d5-live')"><span>Live dispatch system</span></button>
          <button type="button" class="side-btn" data-view="d5-demand" onclick="openView('d5-demand')"><span>Tomorrow&rsquo;s demand</span></button>
          <button type="button" class="side-btn" data-view="d5-impact" onclick="openView('d5-impact')"><span>Impact &amp; A/B test</span></button>
        </div>
      </nav>

      <div class="side-footer" id="sidebarFooterMeta">
        Synthetic data on OpenStreetMap.<br>No real customer details.
      </div>
    </aside>

    <!-- =================================================================== -->
    <!-- MAIN WORKSPACE AREA                                                 -->
    <!-- =================================================================== -->
    <div class="main-area">
      <header class="context-bar">
        <div class="crumb-group">
          <button id="menuToggleBtn" type="button" class="menu-toggle" aria-expanded="false" aria-controls="appSidebar" aria-label="Open navigation menu" onclick="toggleMobileNav(true)">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
              <path d="M2 4h12M2 8h12M2 12h12"/>
            </svg>
          </button>
          <span class="crumb-sec" id="crumbSection">RaftarExpress</span>
          <span class="crumb-sep" aria-hidden="true">/</span>
          <span class="crumb-cur" id="crumbTitle">Overview</span>
        </div>

        <div class="header-actions">
          <span class="health-pill" id="topMetaStrip">
            <span class="health-dot" aria-hidden="true"></span>1,479,874 orders &middot; 15 hubs &middot; 800 riders
          </span>
          <button type="button" class="ghost-btn" id="btnCopyHash" onclick="copyCurrentViewLink()">Copy link</button>
        </div>
      </header>

      <main id="mainContent" tabindex="-1">

      <!-- ================================================================= -->
      <!-- VIEW 0: PLATFORM EXECUTIVE OVERVIEW                               -->
      <!-- ================================================================= -->
      <div id="view-overview" class="view active">
        <div class="view-intro">
          <div class="vi-eyebrow">Week 15 capstone · Lahore</div>
          <h1 class="vi-title">Getting 25,000 orders a day to the right door, on time</h1>
          <p class="vi-desc">RaftarExpress runs 800 riders out of 15 hubs in Lahore. This platform covers each step of a delivery: finding the address, predicting how long it will take, planning the route, testing new dispatch rules in a simulated city, and running it all live, with an honest estimate of what it saves. The interactive tools run the trained models in your browser. All data is synthetic, built on OpenStreetMap.</p>
        </div>

        <div class="split-4" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Addresses pinned within 100 m</div>
            <div class="sv">95%</div>
            <div class="ss">200 hand-labelled addresses</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Delivery-time error</div>
            <div class="sv">1.7 min</div>
            <div class="ss">down from 3.2 min with road distance alone</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Fleet driving distance</div>
            <div class="sv">&minus;63%</div>
            <div class="ss">935 &rarr; 346 km, every stop on time</div>
          </div>
          <div class="stat-tile">
            <div class="sk">On time before Iftar</div>
            <div class="sv">86% &rarr; 96%</div>
            <div class="ss">after moving riders ahead of the rush</div>
          </div>
        </div>

        <div class="stage-grid">
          <div class="stage-card">
            <div>
              <div class="stage-step">Day 1 &middot; Map &amp; data</div>
              <div class="stage-title">Find the door, measure the real road</div>
              <p class="stage-story">
                Turns Roman Urdu addresses into map pins, measures how much longer real roads are than straight lines, and builds 60 days of realistic order data.
              </p>
            </div>
            <div class="stage-links">
              <button class="chip-btn" onclick="openView('d1-geocoder')">Address geocoder</button>
              <button class="chip-btn" onclick="openView('d1-eda')">Delivery maps</button>
              <button class="chip-btn" onclick="openView('d1-routing')">Road network</button>
            </div>
          </div>

          <div class="stage-card">
            <div>
              <div class="stage-step">Day 2 &middot; Predictions</div>
              <div class="stage-title">Predict time, demand and refusals</div>
              <p class="stage-story">
                Delivery-time ranges, hourly demand for each neighbourhood, COD refusal risk and kitchen prep time: the numbers every later decision depends on.
              </p>
            </div>
            <div class="stage-links">
              <button class="chip-btn" onclick="openView('d2-eta')">Delivery time</button>
              <button class="chip-btn" onclick="openView('d2-cod')">COD risk</button>
              <button class="chip-btn" onclick="openView('d2-prep')">Kitchen prep</button>
            </div>
          </div>

          <div class="stage-card s-accent">
            <div>
              <div class="stage-step">Day 3 &middot; Routing</div>
              <div class="stage-title">Plan routes riders can actually ride</div>
              <p class="stage-story">
                Plans multi-stop routes with a 25 kg bag limit, 1 pm deadlines, prayer and lunch breaks and a fair share of work, then re-plans every 5 minutes without shuffling riders around.
              </p>
            </div>
            <div class="stage-links">
              <button class="chip-btn" onclick="openView('d3-routes')">Route planning</button>
              <button class="chip-btn" onclick="openView('d3-pareto')">Fairness &amp; breaks</button>
              <button class="chip-btn" onclick="openView('d3-milp')">The maths</button>
            </div>
          </div>

          <div class="stage-card s-accent">
            <div>
              <div class="stage-step">Day 4 &middot; Simulation &amp; agents</div>
              <div class="stage-title">Test safely, then talk to people</div>
              <p class="stage-story">
                A simulated Lahore for testing dispatch rules, an RL agent that moves idle riders before the rush, and two assistants: one for customers, one for hub managers.
              </p>
            </div>
            <div class="stage-links">
              <button class="chip-btn" onclick="openView('d4-agent')">Customer agent</button>
              <button class="chip-btn" onclick="openView('d4-copilot')">Ops copilot</button>
              <button class="chip-btn" onclick="openView('d4-rl')">Moving riders early</button>
            </div>
          </div>

          <div class="stage-card s-accent" style="grid-column: 1 / -1;">
            <div>
              <div class="stage-step">Day 5 &middot; Live platform</div>
              <div class="stage-title">Run it live, and measure what it is worth</div>
              <p class="stage-story">
                A real-time service for 800 riders: positions every 10 seconds, a rider for every order within about 2 seconds, same-direction orders paired, live ETA ranges, risky cash orders held, riders moved before the rush. Against today&rsquo;s operations it saves about 3% per order, roughly PKR 6.8 million a month, and a 21-day A/B test is designed to prove it on real orders.
              </p>
            </div>
            <div class="stage-links">
              <button class="chip-btn" onclick="openView('d5-live')">Live dispatch system</button>
              <button class="chip-btn" onclick="openView('d5-demand')">Tomorrow&rsquo;s demand</button>
              <button class="chip-btn" onclick="openView('d5-impact')">Impact &amp; A/B test</button>
            </div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">How much better than the baseline (% reduction)</div>
            <div class="box-bd"><canvas id="overviewImpactChart" height="155"></canvas></div>
          </div>
          <div class="box">
            <div class="box-hd">How it&rsquo;s built</div>
            <div class="box-bd">
              <ul class="kv-list">
                <li><span class="k">Data</span><span class="v">Synthetic, on OpenStreetMap</span></li>
                <li><span class="k">Database</span><span class="v">PostgreSQL 16 + PostGIS 3.4</span></li>
                <li><span class="k">Routing engine</span><span class="v">OSRM, Lahore road graph</span></li>
                <li><span class="k">Browser models vs. Python</span><span class="v">match within 0.0001</span></li>
                <li><span class="k">Numbers the agent made up in tests</span><span class="v">0</span></li>
                <li><span class="k">Automated tests</span><span class="v">31 of 31 passing, CI on every push</span></li>
              </ul>
            </div>
          </div>
        </div>
      </div>

      <!-- ================================================================= -->
      <!-- DAY 5 VIEWS                                                       -->
      <!-- ================================================================= -->

      <!-- D5 VIEW 1: LIVE DISPATCH SYSTEM -->
      <div id="view-d5-live" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 5 · Live platform</div>
          <h1 class="vi-title">From trained models to a live dispatch system</h1>
          <p class="vi-desc">Day 5 puts the Day 2 models and the Day 4 policy behind a real-time service. Every rider sends a position every 10 seconds over a WebSocket and Redis holds the live state. Every 2 seconds the dispatcher first adds orders going the same way to riders still at the hub, then matches the rest to free riders. Pickup and delivery are detected from the rider&rsquo;s position, the customer&rsquo;s ETA range updates as the rider moves, risky cash orders wait for confirmation, and the PPO policy moves idle riders before the rush. This page is static, so the live screens below are screenshots from a simulated evening with 800 riders. The running system is at <a href="https://raftar-live-69rj995jx6vphr6xx-8015.app.github.dev/" target="_blank" rel="noopener">the live link</a> (GitHub Codespaces; press Continue on GitHub's notice; it may be asleep).</p>
        </div>

        <div class="split-4" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Rider pings handled</div>
            <div class="sv" id="kpiD5Pings">&ndash;</div>
            <div class="ss" id="kpiD5PingsSub">800 riders, 10 minutes, real speed</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Ping round trip</div>
            <div class="sv" id="kpiD5Rtt">&ndash;</div>
            <div class="ss">95% of pings answered within this</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Order to rider</div>
            <div class="sv" id="kpiD5Disp">&ndash;</div>
            <div class="ss" id="kpiD5DispSub">95% of orders had a rider within this</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Errors</div>
            <div class="sv" id="kpiD5Err">&ndash;</div>
            <div class="ss">at 25,000 orders a day; Redis used 8 MB</div>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">How it fits together</div>
          <div class="box-bd">
            <div class="d5-arch">
              <div class="d5-col">
                <div class="d5-node soft"><b>Rider app</b><span>position every 10 s</span></div>
                <div class="d5-node soft"><b>Customer page</b><span>live ETA and chat</span></div>
                <div class="d5-node soft"><b>Ops map</b><span>riders, holds, events</span></div>
                <div class="d5-node soft"><b>Management</b><span>today, tomorrow, savings</span></div>
              </div>
              <div class="d5-arrow" aria-hidden="true">&rarr;</div>
              <div class="d5-col mid">
                <div class="d5-node amber"><b>Real-time API</b><span>FastAPI and WebSockets: new orders, ETA range, COD risk, geofenced pickup and drop, chat with the Day 4 agent</span></div>
              </div>
              <div class="d5-arrow" aria-hidden="true">&rarr;</div>
              <div class="d5-col mid">
                <div class="d5-node ink"><b>Redis</b><span>rider positions, order state, event stream, pub/sub</span></div>
                <div class="d5-node green"><b>Dispatcher</b><span>every 2 s: pair same-direction orders, then Hungarian match; PPO moves riders every 20 min</span></div>
              </div>
              <div class="d5-col">
                <div class="d5-node soft"><b>Models</b><span>ETA P10&ndash;P90, COD risk, PPO policy</span></div>
                <div class="d5-node soft"><b>OSRM</b><span>Lahore road routes</span></div>
                <div class="d5-node soft"><b>Prometheus, Grafana</b><span>pings, dispatch time, moves</span></div>
              </div>
            </div>
            <p class="d5-note">Redis instead of Kafka: at 800 riders one Redis process does positions, state, the event log and fan-out. If the fleet grows about tenfold, the event stream is the part to move to Kafka.</p>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">
            <span>The live screens</span>
            <span class="d5-tabs" role="tablist" aria-label="Live screens">
              <button type="button" class="chip-btn active" data-shot="ops" onclick="showD5Shot('ops')">Ops map</button>
              <button type="button" class="chip-btn" data-shot="rider" onclick="showD5Shot('rider')">Rider</button>
              <button type="button" class="chip-btn" data-shot="track" onclick="showD5Shot('track')">Customer tracking</button>
              <button type="button" class="chip-btn" data-shot="kpis" onclick="showD5Shot('kpis')">Management</button>
            </span>
          </div>
          <div class="box-bd">
            <div class="fig-wrap">
              <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge live screen">
                <img class="fig" id="d5ShotImg" src="figures_d5/ops.jpg" alt="Ops live map" />
              </button>
            </div>
            <p class="d5-note" id="d5ShotCap"></p>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Run it yourself</div>
            <div class="box-bd">
              <pre class="d5-code">docker compose up -d redis osrm api dispatcher prometheus grafana
docker compose --profile sim up -d simulator   # 800 simulated riders
# http://localhost:8015  live screens
# http://localhost:3001  Grafana
python scripts/demo_orders.py                  # a normal and a risky COD order</pre>
            </div>
          </div>
          <div class="box">
            <div class="box-hd">Checked on every change</div>
            <div class="box-bd">
              <ul class="kv-list">
                <li><span class="k">Continuous integration</span><span class="v">lint, real-time tests on Redis, Docker build and smoke test</span></li>
                <li><span class="k">End-to-end tests</span><span class="v">order &rarr; dispatch &rarr; pickup &rarr; delivery, and a full paired trip</span></li>
                <li><span class="k">Live features match training</span><span class="v">column order read from the saved model, checked by a test</span></li>
                <li><span class="k">Six times real speed</span><span class="v" id="kpiD5X6">&ndash;</span></li>
              </ul>
            </div>
          </div>
        </div>
      </div>

      <!-- D5 VIEW 2: TOMORROW'S DEMAND -->
      <div id="view-d5-demand" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 5 · Planning</div>
          <h1 class="vi-title">Tomorrow&rsquo;s demand, area by area</h1>
          <p class="vi-desc">The Day 2 forecaster predicts orders for every H3 hexagon (about 0.7 km&sup2;) for each hour of the next day. This is the forecast made at midnight for 15 April, next to what then happened. Pick an hour to see where orders will come from at lunch, before Iftar or at dinner. Single hexagons are noisy (often under one order an hour), so hubs plan shifts on areas, not on one cell.</p>
        </div>

        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Orders forecast for the day</div>
            <div class="sv" id="kpiD5DemPred">&ndash;</div>
            <div class="ss" id="kpiD5DemAct">&nbsp;</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Citywide hourly error</div>
            <div class="sv" id="kpiD5DemErr">&ndash;</div>
            <div class="ss">sum over hours of |forecast &minus; actual| &divide; actual</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Areas covered</div>
            <div class="sv" id="kpiD5DemCells">&ndash;</div>
            <div class="ss">H3 resolution-8 hexagons with orders</div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);">
          <div class="box">
            <div class="box-hd">Forecast orders per hexagon</div>
            <div class="box-bd" style="padding:0;"><div id="d5DemandMap" style="height:560px;" role="region" aria-label="Tomorrow's demand heatmap"></div></div>
          </div>
          <div class="box">
            <div class="box-hd">
              <label for="d5HourSel" style="margin:0;">Show</label>
              <select id="d5HourSel" aria-label="Hour" onchange="renderD5Demand()" style="width:230px; min-height:34px; padding:4px 10px; font-size:0.8125rem;"></select>
            </div>
            <div class="box-bd">
              <div class="d5-note" style="margin:0 0 6px;">Whole city, orders per hour: bars are the forecast, the line is what happened.</div>
              <canvas id="d5CityChart" height="150" aria-label="Citywide orders per hour, forecast and actual"></canvas>
              <div id="d5DemLegend" style="margin:12px 0 10px;"></div>
              <div class="scroll-table"><table id="tblD5TopCells"></table></div>
            </div>
          </div>
        </div>
      </div>

      <!-- D5 VIEW 3: IMPACT AND A/B TEST -->
      <div id="view-d5-impact" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 5 · Impact</div>
          <h1 class="vi-title">What the platform is worth, measured against today</h1>
          <p class="vi-desc">Both sides run in the validated simulated city on the same 10 days (normal, Ramadan, rain and sale days) with the same orders and riders. <strong>Today</strong> replays how the current dispatchers really assigned each order. <strong>The platform</strong> adds two things to that: pairing same-direction orders while the rider is still at the hub, and holding the riskiest cash orders for confirmation. Today&rsquo;s dispatchers are good, so the gain is modest. An early version compared against Day 4&rsquo;s greedy rule and looked 40% cheaper; that rule is far worse than today, so the number is not used.</p>
        </div>

        <div class="split-4" style="margin-bottom:16px;">
          <div class="stat-tile highlight">
            <div class="sk">Saving per month</div>
            <div class="sv" id="kpiD5Save">&ndash;</div>
            <div class="ss" id="kpiD5SaveRange">&nbsp;</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Cost per delivered order</div>
            <div class="sv" id="kpiD5Cost">&ndash;</div>
            <div class="ss" id="kpiD5CostSub">&nbsp;</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Failed cash deliveries</div>
            <div class="sv" id="kpiD5Cod">&ndash;</div>
            <div class="ss" id="kpiD5CodSub">&nbsp;</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Riders for today&rsquo;s on-time rate</div>
            <div class="sv" id="kpiD5Riders">&ndash;</div>
            <div class="ss">freed riders are not counted in the money</div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0; margin-bottom:16px;">
          <div class="box">
            <div class="box-hd">Today vs. the platform, same 10 days</div>
            <div class="scroll-table"><table id="tblD5Impact"></table></div>
          </div>
          <div class="box">
            <div class="box-hd">Where the money comes from (per month, 25,000 orders a day)</div>
            <div class="scroll-table"><table id="tblD5Savings"></table></div>
            <p class="d5-note" style="padding:0 14px 12px;">Low and high move the uncertain inputs together: cost per km, rider pay per minute, COD handling cost, and the share of flagged refusals stopped (30&ndash;70%, not yet measured).</p>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">Pairing is a dial: wider rules save more but make the first customer wait</div>
          <div class="box-bd">
            <canvas id="d5PairChart" height="78" aria-label="Cost per order and on-time rate by pairing rule"></canvas>
            <p class="d5-note">The headline uses drops at most 1 km apart and at most 2 extra minutes for the first customer: the widest rule that does not lower on-time delivery. The live dispatcher uses the same rule.</p>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Proving it on real orders: 21-day A/B test</div>
            <div class="box-bd">
              <ul class="kv-list">
                <li><span class="k">Design</span><span class="v">switchback: each hub &times; 2-hour slot runs one system, at random</span></li>
                <li><span class="k">Why not split customers</span><span class="v">riders are shared; the two systems would steal each other&rsquo;s riders</span></li>
                <li><span class="k">Primary measure</span><span class="v">cost per delivered order</span></li>
                <li><span class="k">Size</span><span class="v">21 days, 15 hubs, about 2,560 hub-slots</span></li>
                <li><span class="k">Can detect</span><span class="v">about 0.04 km per order; the simulator predicts 0.23</span></li>
                <li><span class="k">Delivery time</span><span class="v">must not get worse by more than 1 minute</span></li>
                <li><span class="k">Stopping</span><span class="v">early only for harm, never early for success</span></li>
              </ul>
            </div>
          </div>
          <div class="box">
            <div class="box-hd">Pairing running live: 5-minute check, 800 riders</div>
            <div class="scroll-table"><table id="tblD5PairLive"></table></div>
            <p class="d5-note" style="padding:0 14px 12px;">A short run counts only the earliest deliveries and the orders differ between runs, so this shows pairing works live; the 10-day comparison above is the estimate.</p>
          </div>
        </div>
      </div>

      <!-- ================================================================= -->
      <!-- DAY 4 VIEWS                                                       -->
      <!-- ================================================================= -->

      <!-- D4 VIEW 1: SIMPY DIGITAL TWIN & 10-DAY DISPATCH POLICIES -->
      <div id="view-d4-twin" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 4 · Simulation</div>
          <h1 class="vi-title">Testing dispatch rules in a simulated Lahore</h1>
          <p class="vi-desc">You can't try a new dispatch rule on 25,000 real customers. We built a simulator of the city, within 6.2% of our historical data on six key measures, and ran three rules over the same 10 days, including Ramadan, rain, weekend and sale days. <strong>OR-Tools re-planning</strong> drove the fewest kilometres per order; <strong>Hungarian batching</strong> delivered fastest. The savings are measured against a weak greedy rule: a replay of the historical dispatcher, which knows each order&rsquo;s true prep time, did better than all three (91% on time, PKR 275 an order).</p>
        </div>

        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Simulator vs. real data</div>
            <div class="sv" id="kpiD4TwinErr">6.2% gap</div>
            <div class="ss">average over 6 measures, 10,948 orders</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Hungarian batching</div>
            <div class="sv">&minus;19.6% km</div>
            <div class="ss">per order vs. greedy; fastest at 27 min</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">OR-Tools re-planning</div>
            <div class="sv">&minus;24.6% km</div>
            <div class="ss">per order vs. greedy; cost PKR 469 &rarr; 357, but on time only 69%</div>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">
            <label for="d4ChartMetric" style="margin:0;">Day by day, three dispatch rules</label>
            <select id="d4ChartMetric" aria-label="Chart measure" onchange="renderD4PolicyChart()" style="width:220px; min-height:34px; padding:4px 10px; font-size:0.8125rem;">
              <option value="cost_per_order_pkr">Cost per order (PKR)</option>
              <option value="km_per_order">Km per order</option>
              <option value="mean_delivery_mins">Average delivery time (min)</option>
              <option value="on_time_pct">On time (%)</option>
            </select>
          </div>
          <div class="box-bd"><canvas id="d4PolicyChart" height="92" aria-label="10-day policy comparison chart"></canvas></div>
        </div>

        <div class="split-2" style="margin-top:0; margin-bottom:16px;">
          <div class="box">
            <div class="box-hd">Does the simulator match reality?</div>
            <div class="scroll-table"><table id="tblD4TwinVal"></table></div>
          </div>
          <div class="box">
            <div class="box-hd">10-day totals by rule</div>
            <div class="scroll-table"><table id="tblD4PolSummary"></table></div>
          </div>
        </div>

        <details class="box" style="margin-bottom:16px;">
          <summary class="box-hd">
            <span>Report figures</span>
            <span style="color:var(--muted); font-weight:500;">2 charts &middot; show</span>
          </summary>
          <div class="box-bd">
            <div class="split-2" style="margin-top:0;">
              <div>
                <div class="fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Digital Twin Trajectory and KPI Parity">
                    <img class="fig" src="figures_d4/01_digital_twin_validation.png" alt="Digital Twin validation" />
                  </button>
                  
                </div>
              </div>
              <div>
                <div class="fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: 10-Day Dispatch Policy Comparison">
                    <img class="fig" src="figures_d4/02_dispatch_policies_10day_comparison.png" alt="10-day policy comparison" />
                  </button>
                  
                </div>
              </div>
            </div>
          </div>
        </details>

        <div class="box">
          <div class="box-hd">
            <label for="d4PolFilter" style="margin:0;">Daily results, 4&ndash;13 April</label>
            <select id="d4PolFilter" aria-label="Filter by dispatch rule" onchange="updateD4DailyPolTable()" style="width:220px; min-height:34px; padding:4px 10px; font-size:0.8125rem;">
              <option value="ALL">All three rules</option>
              <option value="1_Greedy_Immediate">Greedy Immediate (FIFO)</option>
              <option value="2_Hungarian_Batch_5m">Hungarian, batch every 2 min</option>
              <option value="3_ORTools_Rolling_VRP">OR-Tools Rolling VRP</option>
            </select>
          </div>
          <div class="scroll-table" style="max-height:290px;"><table id="tblD4PolDaily"></table></div>
        </div>
      </div>

      <!-- D4 VIEW 2: GYMNASIUM RL RIDER REPOSITIONING -->
      <div id="view-d4-rl" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 4 · Reinforcement learning</div>
          <h1 class="vi-title">Moving idle riders before the rush, not after</h1>
          <p class="vi-desc">Before Iftar and dinner, suburban hubs like DHA and Johar Town run short of riders while Gulberg and Model Town have spare. A PPO agent learned when to send riders ahead of time, lifting on-time delivery before Iftar from 86% to 96%. It did not help in sudden citywide rain, when no hub has riders to spare. This runs in a simplified six-hub simulator whose 40-minute forecast is nearly perfect, so treat it as a proof of idea. Move the sliders to see what it decides.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">Try the agent</div>
            <div class="box-bd">
              <div class="field">
                <label for="d4RlRegime"><span>Time and situation</span></label>
                <select id="d4RlRegime" onchange="updateD4RlSim()">
                  <option value="offpeak">09:20 &middot; quiet morning</option>
                  <option value="iftar" selected>16:40 &middot; Ramadan, before Iftar</option>
                  <option value="dinner">19:40 &middot; dinner rush</option>
                  <option value="flash_rain">18:00 &middot; sudden heavy rain</option>
                </select>
              </div>
              <div class="field">
                <label for="d4CommIdle"><span>Idle riders, Gulberg / Model Town</span><span class="mono" id="lblD4CommIdle">22 / hub</span></label>
                <input type="range" id="d4CommIdle" min="4" max="32" step="1" value="22" oninput="updateD4RlSim()" />
              </div>
              <div class="field">
                <label for="d4SubIdle"><span>Idle riders, DHA / Johar Town</span><span class="mono" id="lblD4SubIdle">6 / hub</span></label>
                <input type="range" id="d4SubIdle" min="0" max="26" step="1" value="6" oninput="updateD4RlSim()" />
              </div>
              <div class="field">
                <label for="d4SubFcst"><span>Suburban orders expected, next 40 min</span><span class="mono" id="lblD4SubFcst">28 ord/hub</span></label>
                <input type="range" id="d4SubFcst" min="4" max="42" step="2" value="28" oninput="updateD4RlSim()" />
              </div>

              <div class="res-card" style="margin-top:12px;">
                <div class="res-label">The agent would</div>
                <div style="font-size:1.0625rem; font-weight:600; color:var(--accent); line-height:1.35;" id="outPpoAction">--</div>
                <div class="res-label" style="margin-top:4px;">Other options it weighed (higher score = preferred)</div>
                <ul class="kv-list" id="outPpoTopLogits" style="border-top:1px solid var(--border); padding-top:4px;"></ul>
              </div>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:16px;">
              <div class="stat-tile highlight">
                <div class="sk">On time before Iftar</div>
                <div class="sv">86% &rarr; 96%</div>
                <div class="ss">moves riders using a 40-min demand forecast</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Wasted km when it&rsquo;s quiet</div>
                <div class="sv">0 km</div>
                <div class="ss">DQN wasted 227 km a day</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Sudden heavy rain</div>
                <div class="sv">72% &rarr; 74%</div>
                <div class="ss">little gain; a simple queue rule did better (74.5%)</div>
              </div>
            </div>

            <div class="box" style="margin-bottom:16px;">
              <div class="box-hd">On-time delivery by situation (%)</div>
              <div class="box-bd"><canvas id="d4RlChart" height="105"></canvas></div>
            </div>

            <div class="split-2" style="margin-top:0; margin-bottom:16px;">
              <div class="box">
                <div class="box-hd" style="color:var(--pos-ink);">Where it helped</div>
                <div class="box-bd"><p class="note-text" id="txtRlHelped"></p></div>
              </div>
              <div class="box">
                <div class="box-hd" style="color:var(--warn-ink);">Where it didn&rsquo;t</div>
                <div class="box-bd"><p class="note-text" id="txtRlDidNotHelp"></p></div>
              </div>
            </div>

            <div class="split-2" style="margin-top:0;">
              <div class="box">
                <div class="box-hd">All results</div>
                <div class="scroll-table" style="max-height:265px;"><table id="tblD4RlRegimes"></table></div>
              </div>
              <div class="box">
                <div class="box-hd">Training curve</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: RL Learning and Regime Honesty">
                    <img class="fig" src="figures_d4/03_rl_learning_and_regime_honesty.png" alt="RL Learning and Regime Honesty" />
                  </button>
                  
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D4 VIEW 3: GROUNDED URDULISH CUSTOMER DELIVERY AGENT -->
      <div id="view-d4-agent" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 4 · Customer agent</div>
          <h1 class="vi-title">A support agent that won't make up an ETA</h1>
          <p class="vi-desc">Customers write in Roman Urdu and English. The agent can check status and ETA, reschedule, fix an address, confirm a COD order or log a complaint, and every number it gives comes from the order record. Pick an order and try a message. The fake order <strong>#99999999</strong> shows what happens when there is no record to answer from.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">
              <span>Pick an order</span>
              <span class="mono" id="lblSelectedOrder">#2435229</span>
            </div>
            <div class="scroll-table" style="max-height:460px;">
              <table id="tblD4SampleOrders"></table>
            </div>
          </div>

          <div class="box">
            <div class="box-hd">
              <span>Conversation</span>
              <div style="display:flex; align-items:center; gap:8px;">
                <span class="pill pill-pos">Answers checked against order data</span>
                <button class="ghost-btn" onclick="clearD4Chat()">Clear</button>
              </div>
            </div>
            <div class="box-bd">
              <div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px;" id="d4ActionChips"></div>

              <div class="chat-stream" id="d4ChatStream" role="log" aria-live="polite" aria-label="UrduLish support conversation"></div>

              <div style="display:grid; grid-template-columns: 1fr auto; gap:8px;">
                <label for="d4AgentInput" class="sr-only">Customer support message in UrduLish or English</label>
                <input type="text" id="d4AgentInput" placeholder="Type a message, e.g. Mera order kahan hai?" onkeydown="if(event.key==='Enter') runD4DeliveryAgent();" />
                <button type="button" class="btn" onclick="runD4DeliveryAgent()">Send</button>
              </div>
            </div>
          </div>
        </div>

        <div class="box" style="margin-top:16px;">
          <div class="box-hd">
            <span>Sample conversations</span>
          </div>
          <div class="box-bd">
            <p class="note-text" style="margin-bottom:12px;">Customer messages, including a few that push for a promise we can&rsquo;t keep. The assistant writes each reply, and every reply is checked against the order record before it goes out. If it doesn&rsquo;t match, the customer gets a standard reply instead.</p>
            <div class="scroll-table" style="max-height:540px;"><table id="tblD4LlmTurns"></table></div>
            <p class="note-text" id="txtD4LlmSummary" style="margin-top:10px; font-size:0.75rem; color:var(--muted);"></p>
          </div>
        </div>
      </div>

      <!-- D4 VIEW 4: OPERATIONS COPILOT & AUTOMATIC DAILY BRIEF -->
      <div id="view-d4-copilot" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 4 · Operations copilot</div>
          <h1 class="vi-title">&ldquo;Aaj DHA hub mein late deliveries kyun barh gayi?&rdquo;</h1>
          <p class="vi-desc">Hub managers ask in plain UrduLish. The copilot compares the day with the hub's 30-day baseline and answers with the numbers behind it: rain, demand, kitchen queue and rider count. Below it is the automatic summary written for the next shift.</p>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">
            <span>Ask about a hub</span>
            <span class="pill pill-info">Answers from PostGIS queries</span>
          </div>
          <div class="box-bd">
            <div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px;" id="d4CopilotChips">
              <button class="chip-btn active" onclick="askCopilotHub('HUB_DH5', 'Aaj DHA hub mein late deliveries kyun barh gayi?', this)">DHA Phase 5 (Rain + Iftar)</button>
              <button class="chip-btn" onclick="askCopilotHub('HUB_GUL', 'Gulberg hub mein sale surge aur prep wait ka khulasa batao', this)">Gulberg III (Mega-Sale)</button>
              <button class="chip-btn" onclick="askCopilotHub('HUB_JHR', 'Johar Town hub ki performance aur COD refusal batao', this)">Johar Town (Dinner Peak)</button>
              <button class="chip-btn" onclick="askCopilotHub('HUB_MDL', 'Model Town hub mein late deliveries kyun barh gayi?', this)">Model Town</button>
              <button class="chip-btn" onclick="askCopilotHub('HUB_WPD', 'Wapda Town hub ka load aur traffic ka asar batao', this)">Wapda Town</button>
              <button class="chip-btn" onclick="askCopilotHub('HUB_ANK', 'Anarkali Old City hub mein messy addresses aur COD refusal kya raha?', this)">Anarkali / Walled City</button>
            </div>

            <div style="display:grid; grid-template-columns: 1fr auto; gap:8px; margin-bottom:12px;">
              <label for="d4CopilotInput" class="sr-only">Operations Copilot root-cause question</label>
              <input type="text" id="d4CopilotInput" value="Aaj DHA hub mein late deliveries kyun barh gayi?" onkeydown="if(event.key==='Enter') runD4OpsCopilot();" />
              <button type="button" class="btn" onclick="runD4OpsCopilot()">Ask</button>
            </div>

            <div class="split-2" style="margin-top:0;">
              <div class="res-card" id="d4CopilotAnswerCard" aria-live="polite"></div>
              <div class="res-card" id="d4CopilotMetricsCard"></div>
            </div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Hubs ranked by late deliveries, 14 April</div>
            <div class="scroll-table" style="max-height:365px;"><table id="tblD4DailyBrief"></table></div>
          </div>
          <div class="box">
            <div class="box-hd">Summary for the next shift</div>
            <div class="box-bd" id="d4BriefStructured"></div>
          </div>
        </div>

        <div class="box" style="margin-top:16px;">
          <div class="box-hd">
            <span>Sample copilot answers</span>
          </div>
          <div class="scroll-table" style="max-height:520px;"><table id="tblD4CopilotLlm"></table></div>
          <p class="note-text" id="txtD4CopilotNote" style="margin:10px 14px 12px; font-size:0.75rem; color:var(--muted);"></p>
        </div>
      </div>

      <!-- ================================================================= -->
      <!-- DAY 3 VIEWS                                                       -->
      <!-- ================================================================= -->

      <!-- D3 VIEW 1: VRP ROUTES & BASELINES -->
      <div id="view-d3-routes" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 3 · Route planning</div>
          <h1 class="vi-title">Same 18 parcels, half the driving</h1>
          <p class="vi-desc">One rider, 18 parcels, a 25 kg bag, and three customers promised delivery before 1 pm. Left to choose the order, the rider drives <strong>153 km</strong> and misses two of those three. OR-Tools covers it in <strong>72 km</strong> and is on time for every stop. (2-opt drives less, 64 km, but misses a 1 pm delivery.) Switch scenarios to see 16 riders across 4 hubs.</p>
        </div>

        <div class="workbench">
          <div style="display:flex; flex-direction:column; gap:14px;">
            <div class="box">
              <div class="box-hd">Scenario</div>
              <div class="box-bd">
                <fieldset class="layer-fieldset" id="d3ScenarioList">
                  <legend class="sr-only">Select OR-Tools VRP Benchmark Scenario</legend>
                  <label class="layer-item selected">
                    <input type="radio" name="d3Scen" checked onchange="selectD3Scenario(0)" />
                    <span>One rider, 18 parcels</span>
                  </label>
                  <label class="layer-item">
                    <input type="radio" name="d3Scen" onchange="selectD3Scenario(1)" />
                    <span>16 riders, 4 hubs, 144 stops</span>
                  </label>
                </fieldset>
              </div>
            </div>

            <div class="box">
              <div class="box-hd">What the numbers say</div>
              <div class="box-bd"><p class="note-text" id="d3ScenarioFinding"></p></div>
            </div>

            <div class="box">
              <div class="box-hd">Rough citywide projection</div>
              <div class="box-bd">
                <div class="field">
                  <label for="d3FleetRiders"><span>Riders</span><span class="mono" id="lblD3Fleet">800 riders</span></label>
                  <input type="range" id="d3FleetRiders" min="100" max="1200" step="50" value="800" oninput="updateD3Econ()" />
                </div>
                <div class="field">
                  <label for="d3WavesDay"><span>Routes per rider per day</span><span class="mono" id="lblD3Waves">3.5</span></label>
                  <input type="range" id="d3WavesDay" min="1.0" max="5.0" step="0.5" value="3.5" oninput="updateD3Econ()" />
                </div>
                <div class="field">
                  <label for="d3CostKm"><span>Fuel and upkeep</span><span class="mono" id="lblD3CostKm">28 PKR/km</span></label>
                  <input type="range" id="d3CostKm" min="18" max="45" step="1" value="28" oninput="updateD3Econ()" />
                </div>
                <ul class="kv-list" style="border-top:1px solid var(--border); padding-top:8px;">
                  <li><span class="k">Km saved per route</span><span class="v" id="outD3WaveKm">--</span></li>
                  <li><span class="k">Km saved per day</span><span class="v" id="outD3DailyKm">--</span></li>
                  <li><span class="k">Saved per day</span><span class="v" id="outD3DailyPkr">--</span></li>
                  <li><span class="k">Saved per year</span><span class="v" id="outD3AnnualPkr">--</span></li>
                </ul>
                <p class="note-text" style="margin-top:10px; font-size:0.8125rem; color:var(--muted);">Illustrative only: one 144-stop test wave scaled linearly, against the rider&rsquo;s own order. Real savings depend on order density and would be smaller against a stronger baseline.</p>
              </div>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:16px;">
              <div class="stat-tile">
                <div class="sk">Rider&rsquo;s own order</div>
                <div class="sv" id="kpiD3BaseKm">--</div>
                <div class="ss" id="kpiD3BaseSub">--</div>
              </div>
              <div class="stat-tile highlight">
                <div class="sk">OR-Tools</div>
                <div class="sv" id="kpiD3OptKm">--</div>
                <div class="ss" id="kpiD3OptSub">--</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Distance saved (target: 15%)</div>
                <div class="sv" id="kpiD3SavedPct">--</div>
                <div class="ss" id="kpiD3SlaSub">--</div>
              </div>
            </div>

            <div class="box" style="margin-bottom:16px;">
              <div class="box-hd">
                <span id="d3MapTitle">Rider&rsquo;s own order vs. OR-Tools</span>
                <a id="d3MapRaw" class="raw-link" href="maps_d3/01_single_rider_18p_routes.html" target="_blank">Open in new tab</a>
              </div>
              <iframe id="d3RouteIframe" class="map-canvas" style="height:490px;" src="maps_d3/01_single_rider_18p_routes.html"></iframe>
            </div>

            <div class="split-2" style="margin-top:0;">
              <div class="box">
                <div class="box-hd" id="d3BenchTableTitle">Every method compared</div>
                <div class="scroll-table" style="max-height:350px;"><table id="tblD3Benchmark"></table></div>
                <p class="note-text" id="d3BenchNote" style="margin:10px 14px 12px; font-size:0.8125rem; color:var(--muted);"></p>
              </div>
              <div class="box">
                <div class="box-hd">Distance and 1 pm deliveries by method</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: VRP Baseline vs OR-Tools">
                    <img class="fig" src="figures_d3/01_vrp_baseline_vs_ortools.png" alt="VRP Baseline vs OR-Tools" />
                  </button>
                  
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D3 VIEW 2: DIRECTIONAL BATCHING & 5-MIN ROLLING HORIZON -->
      <div id="view-d3-rolling" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 3 · Batching &amp; re-planning</div>
          <h1 class="vi-title">Re-planning every 5 minutes without confusing riders</h1>
          <p class="vi-desc">Grouping orders that head the same way cuts batch distance by 31%. New orders and cancellations keep arriving, so routes are re-planned every five minutes. Re-planning freely reassigned riders 167 times in an hour. Locking each rider's next stop, and making later switches costly, brought that down to 8.</p>
        </div>

        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Batching by direction</div>
            <div class="sv">&minus;31% km</div>
            <div class="ss">513 &rarr; 356 km vs. first come, first served; bundles span 66&deg; of compass, not 184&deg;</div>
          </div>
          <div class="stat-tile">
            <div class="sk">One hour of re-planning</div>
            <div class="sv">64 new orders</div>
            <div class="ss">12 re-plans, 5 cancellations, 3 failed deliveries</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Riders reassigned</div>
            <div class="sv">8 times</div>
            <div class="ss">167 without the lock (&minus;95%)</div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div style="display:flex; flex-direction:column; gap:16px;">
            <div class="box">
              <div class="box-hd">What happened at each 5-minute re-plan</div>
              <div class="scroll-table" style="max-height:360px;"><table id="tblD3Rolling"></table></div>
            </div>
            <div class="box">
              <div class="box-hd">How routes stay stable</div>
              <div class="box-bd">
                <ul class="kv-list">
                  <li><span class="k">The next stop is locked</span><span class="v">VehicleVar(next_stop) == v_k</span></li>
                  <li><span class="k">Later stops resist switching</span><span class="v">+1,800 m penalty if rider changes</span></li>
                  <li><span class="k">Customer cancels</span><span class="v">removed at the next re-plan</span></li>
                  <li><span class="k">Refused or unreachable</span><span class="v">stays in the bag until back at the hub</span></li>
                </ul>
              </div>
            </div>
          </div>
          <div class="box">
            <div class="box-hd">Batching and reassignments, charted</div>
            <div class="box-bd fig-wrap">
              <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Directional Batching and Rolling Horizon Stability">
                <img class="fig" src="figures_d3/03_batching_and_rolling_stability.png" alt="Batching and Rolling Horizon Stability" />
              </button>
              
            </div>
          </div>
        </div>
      </div>

      <!-- D3 VIEW 3: FAIRNESS, MANDATORY BREAKS & COD PARETO -->
      <div id="view-d3-pareto" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 3 · Fairness &amp; breaks</div>
          <h1 class="vi-title">The cheapest plan isn't one riders can work</h1>
          <p class="vi-desc">Optimising only for kilometres gives some riders 21 stops and others none, and skips breaks. Adding a fairness limit and a 25-minute Zuhr and lunch break spreads the work to 4&ndash;11 stops each. The plan we would run also holds 6 unconfirmed high-risk COD orders at the hub, so it serves 138 of 144 stops: 49% fewer km in total, 47% fewer per stop served.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">Compare policies</div>
            <div class="box-bd">
              <div class="field">
                <label for="d3PolicySelect"><span>Policy</span></label>
                <select id="d3PolicySelect" onchange="updateD3PolicyInspector()"></select>
              </div>
              <div class="res-card" style="margin-top:10px;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <span class="res-big" id="outPolCostStop">--</span>
                  <span id="outPolBadge" class="tier-tag">--</span>
                </div>
                <ul class="kv-list" style="border-top:1px solid var(--border); padding-top:6px;">
                  <li><span class="k">Fleet distance</span><span class="v" id="outPolKm">--</span></li>
                  <li><span class="k">Cost</span><span class="v" id="outPolWavePkr">--</span></li>
                  <li><span class="k">On time (all / 1 pm)</span><span class="v" id="outPolSla">--</span></li>
                  <li><span class="k">Workload Gini (lower is fairer)</span><span class="v" id="outPolGini">--</span></li>
                  <li><span class="k">Stops per rider</span><span class="v" id="outPolMinMax">--</span></li>
                  <li><span class="k">Longest single route</span><span class="v" id="outPolMaxKm">--</span></li>
                  <li><span class="k">Zuhr and lunch break</span><span class="v" id="outPolBreak">--</span></li>
                  <li><span class="k">Holds risky COD orders</span><span class="v" id="outPolCod">--</span></li>
                </ul>
              </div>
              <p class="note-text" style="margin-top:12px; font-size:0.8125rem; color:var(--muted);">
                In the last policy, 16 orders were flagged as high COD risk. 10 confirmed on WhatsApp or prepaid and went out; the other 6 stayed at the hub, saving 65.4 km of trips likely to end in a refusal. Policy 5 adds the break but also halves the workload-span penalty and allows 11 stops, so its extra km is not the break alone.
              </p>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:16px;">
              <div class="stat-tile">
                <div class="sk">Workload Gini, fairness + breaks (policy 5)</div>
                <div class="sv">0.57 &rarr; 0.28</div>
                <div class="ss">stops per rider 0&ndash;21 &rarr; 4&ndash;11; the plan we&rsquo;d run: 0.38, 0&ndash;11</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Zuhr and lunch break</div>
                <div class="sv">25 min</div>
                <div class="ss">placed between 13:05 and 14:15</div>
              </div>
              <div class="stat-tile highlight">
                <div class="sk">The plan we&rsquo;d run</div>
                <div class="sv">&minus;49% km</div>
                <div class="ss">935 &rarr; 474 km for 138 of 144 stops (6 COD held); &minus;47% per stop</div>
              </div>
            </div>

            <div class="box" style="margin-bottom:16px;">
              <div class="box-hd">Six policies side by side</div>
              <div class="scroll-table"><table id="tblD3Pareto"></table></div>
            </div>

            <div class="box">
              <div class="box-hd">Cost vs. fairness vs. on time</div>
              <div class="box-bd fig-wrap">
                <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Cost vs On-Time vs Fairness Pareto">
                  <img class="fig" src="figures_d3/04_cost_ontime_fairness_tradeoff.png" alt="Cost On-Time Fairness Pareto" />
                </button>
                
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D3 VIEW 4: MILP FORMULATION & NP-HARDNESS (KATEX TYPESET) -->
      <div id="view-d3-milp" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 3 · The maths</div>
          <h1 class="vi-title">Why route planning is hard, written down</h1>
          <p class="vi-desc">18 stops can be visited in \(18! \approx 6.4 \times 10^{15}\) different orders, and Lahore's one-way roads mean A&rarr;B isn't the same trip as B&rarr;A. This is the model OR-Tools solves, and the reason we use guided local search with a 2.5-second budget instead of an exact solver.</p>
        </div>

        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Ways to order 18 stops</div>
            <div class="sv">6.40 &times; 10<sup>15</sup></div>
            <div class="ss">\(18!\), before splitting work across riders</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Roads aren&rsquo;t symmetric</div>
            <div class="sv">\(c_{ij} \neq c_{ji}\)</div>
            <div class="ss">Canal U-turns, underpasses, one-way streets</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Time to solve</div>
            <div class="sv">0.24s &ndash; 2.50s</div>
            <div class="ss">tabu search and guided local search</div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">The model (multi-depot pickup and delivery, with breaks)</div>
            <div class="box-bd">
              <div class="math-objective">
                <div class="res-label">Objective</div>
                <div>$$\min \sum_{k \in K}\sum_{(i,j)\in A} \alpha_{\text{km}} d_{ij} x_{ijk} + \alpha_{\text{span}} W_{\max} + \sum_{i \in C} M_i z_i + \sum_{i \in C}\sum_{k \neq k_{\text{prev}}(i)} \lambda_{\text{chg}} y_{ik}$$</div>
              </div>
              <ul class="math-list">
                <li><span class="math-lbl">Each stop served or dropped</span><span>\(\sum_{k \in K} y_{ik} + z_i = 1 \quad \forall i \in C\)</span></li>
                <li><span class="math-lbl">Arrive, then leave</span><span>\(\sum_{j} x_{ijk} = \sum_{j} x_{jik} = y_{ik} \quad \forall i \in C, k \in K\)</span></li>
                <li><span class="math-lbl">Time adds up (no subtours)</span><span>\(T_{jk} \ge T_{ik} + s_i + \tau_{ij} + d_B b_{ijk} - M(1 - x_{ijk})\)</span></li>
                <li><span class="math-lbl">Time windows</span><span>\(e_i \le T_{ik} \le l_i \quad (\text{Express } l_i = \text{13:00})\)</span></li>
                <li><span class="math-lbl">25 kg bag</span><span>\(L_{jk} \ge L_{ik} + q_j - Q_{\max}(1 - x_{ijk}), \;\; 0 \le L_{ik} \le 25\)</span></li>
                <li><span class="math-lbl">Pickup before drop-off</span><span>\(y_{pk} = y_{dk}, \quad T_{pk} + s_p + \tau_{pd} \le T_{dk}\)</span></li>
                <li><span class="math-lbl">Cap on the longest route</span><span>\(W_{\max} \ge \sum_{(i,j)} d_{ij} x_{ijk} \quad \forall k \in K\)</span></li>
              </ul>
            </div>
          </div>

          <div style="display:flex; flex-direction:column; gap:16px;">
            <div class="box">
              <div class="box-hd">Problem variants we handle</div>
              <div class="scroll-table">
                <table>
                  <thead><tr><th>Variant</th><th>Adds</th><th>Where it shows up in Lahore</th></tr></thead>
                  <tbody>
                    <tr><td class="mono">CVRP</td><td>25 kg / 8-slot bike capacity</td><td>Heavy grocery &amp; multi-parcel dark-store waves</td></tr>
                    <tr><td class="mono">VRPTW</td><td>Hard \([e_i, l_i]\) deadlines</td><td>Pre-1:00 PM Express promises &amp; shift cutoffs</td></tr>
                    <tr><td class="mono">PDPTW</td><td>Same-vehicle + precedence</td><td>Point-to-point courier &amp; restaurant-to-door legs</td></tr>
                    <tr><td class="mono">MDVRP</td><td>Multi-hub start/end depots</td><td>Joint dispatch across Gulberg, Johar, DHA &amp; Model Town</td></tr>
                    <tr><td class="mono">MD-PDPTW-B</td><td>Breaks + Span + Freeze + COD</td><td>Full production dispatch with Zuhr breaks &amp; COD gate</td></tr>
                  </tbody>
                </table>
              </div>
            </div>

            <div class="box">
              <div class="box-hd">Why it&rsquo;s NP-hard, and what we do about it</div>
              <div class="box-bd">
                <p class="note-text" style="margin-bottom:8px;">
                  <strong>Reduction (\(\text{Hamiltonian Cycle} \le_p \text{Metric TSP} \le_p \text{CVRP}\)):</strong>
                  Fixing \(|K|=1\), \(Q = \sum_{i \in C} q_i\), and \([e_i, l_i] = [0, \infty)\) reduces CVRP directly to the asymmetric Traveling Salesperson Problem on Lahore's OSRM road graph, which encodes Hamiltonian Cycle (Karp, 1972). With positive parcel weights, feasibility alone embeds Bin Packing, making VRP <strong>strongly NP-hard</strong>.
                </p>
                <p class="note-text">
                  <strong>Why not an exact solver:</strong> Exact branch-and-cut MIP stalls above ~25 stops, incompatible with a 5-minute rolling dispatch loop over 144+ active nodes. Guided Local Search penalizes long OSRM arcs to escape local 2-Opt traps within a strict 2.5-second C++ budget.
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ================================================================= -->
      <!-- DAY 2 VIEWS                                                       -->
      <!-- ================================================================= -->

      <!-- D2 VIEW 1: POINT ETA + QUANTILE ETA + LIVE TRACKER -->
      <div id="view-d2-eta" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 2 · Delivery time</div>
          <h1 class="vi-title">Promise a range customers can trust</h1>
          <p class="vi-desc">Customers forgive 40 minutes if you said 35&ndash;45. They don't forgive &ldquo;15 minutes&rdquo; that turns into 40. These are the trained LightGBM models running in your browser: move the sliders and watch the range widen in rain and narrow as the rider gets close.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">Order details</div>
            <div class="box-bd">
              <div class="field">
                <label for="etaHub"><span>Hub</span></label>
                <select id="etaHub" onchange="updateEtaSim()">
                  <option value="HUB_GUL">Gulberg III</option>
                  <option value="HUB_JHR">Johar Town</option>
                  <option value="HUB_DH5">DHA Phase 5</option>
                  <option value="HUB_MDL">Model Town</option>
                  <option value="HUB_WPD">Wapda Town</option>
                  <option value="HUB_ANK">Anarkali / Walled City</option>
                </select>
              </div>
              <div class="field">
                <label for="etaKm"><span>Road distance</span><span class="mono" id="lblEtaKm">5.8 km</span></label>
                <input type="range" id="etaKm" min="1.2" max="14.0" step="0.2" value="5.8" oninput="updateEtaSim()" />
              </div>
              <div class="field">
                <label for="etaCirc"><span>Road &divide; straight-line distance</span><span class="mono" id="lblEtaCirc">1.38x</span></label>
                <input type="range" id="etaCirc" min="1.05" max="2.10" step="0.05" value="1.38" oninput="updateEtaSim()" />
              </div>
              <div class="field">
                <label for="etaStops"><span>Stops before this one</span><span class="mono" id="lblEtaStops">0</span></label>
                <input type="range" id="etaStops" min="0" max="3" step="1" value="0" oninput="updateEtaSim()" />
              </div>
              <div class="field">
                <label for="etaRegime"><span>Time and weather</span></label>
                <select id="etaRegime" onchange="updateEtaSim()">
                  <option value="clear_offpeak">Clear, 14:00, quiet</option>
                  <option value="clear_dinner" selected>Clear, 20:00, dinner rush</option>
                  <option value="ramadan_iftar">Ramadan, 17:00, before Iftar</option>
                  <option value="rain_peak">Heavy rain, 19:00 rush</option>
                </select>
              </div>
              <div class="field">
                <label for="etaConf"><span>Address confidence</span><span class="mono" id="lblEtaConf">0.86</span></label>
                <input type="range" id="etaConf" min="0.25" max="0.98" step="0.03" value="0.86" oninput="updateEtaSim()" />
              </div>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:12px;">
              <div class="stat-tile">
                <div class="sk">Old straight-line estimate</div>
                <div class="sv" id="outLegacyEta">--</div>
                <div class="ss">right to within 5 min only 74% of the time</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Model estimate</div>
                <div class="sv" id="outMlPointEta">--</div>
                <div class="ss">off by 1.7 min on average, 2.2 in rain</div>
              </div>
              <div class="stat-tile highlight">
                <div class="sk">What the customer sees</div>
                <div class="sv" id="outCustomerBanner">--</div>
                <div class="ss">arrives by the upper end 91% of the time</div>
              </div>
            </div>

            <div class="box" style="margin-bottom:16px;">
              <div class="box-hd">
                <span>On a timeline</span>
                <span id="lblEtaGaugeScale" style="font-weight:400; color:var(--muted);">0&ndash;60 min</span>
              </div>
              <div class="box-bd">
                <div class="eta-bar-track">
                  <div id="etaBracketBar" class="eta-bracket"></div>
                  <div id="etaLegacyTick" class="eta-marker" style="background:var(--neg-ink);" title="Old straight-line estimate"></div>
                  <div id="etaPointTick" class="eta-marker" style="background:var(--ink);" title="Model estimate"></div>
                </div>
                <div class="eta-legend"><span><i style="background:var(--mark-soft); border:1.5px solid var(--mark);"></i>Range shown to customer</span><span><i style="background:var(--ink); width:3px;"></i>Model estimate</span><span><i style="background:var(--neg-ink); width:3px;"></i>Old estimate</span></div>
              </div>
            </div>

            <div class="split-2" style="margin-top:0; margin-bottom:16px;">
              <div class="box">
                <div class="box-hd">How the estimate updates during delivery</div>
                <div class="scroll-table"><table id="tblLiveStages"></table></div>
              </div>
              <div class="box">
                <div class="box-hd">Model comparison, 63,385 test orders</div>
                <div class="scroll-table"><table id="tblEtaModels"></table></div>
              </div>
            </div>

            <div class="split-2" style="margin-top:0;">
              <div class="box">
                <div class="box-hd">Error by model, and what drives it</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: ETA Model Comparison">
                    <img class="fig" src="figures_d2/01_eta_model_comparison.png" alt="ETA comparison" />
                  </button>
                  
                </div>
              </div>
              <div class="box">
                <div class="box-hd">Are the ranges honest?</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Quantile ETA Calibration">
                    <img class="fig" src="figures_d2/02_eta_quantile_calibration_and_live.png" alt="Quantile calibration" />
                  </button>
                  
                  <div class="scroll-table" style="margin-top:8px; max-height:155px;"><table id="tblQuantileCalib"></table></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D2 VIEW 2: 24H H3 DEMAND FORECASTING -->
      <div id="view-d2-demand" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 2 · Demand forecast</div>
          <h1 class="vi-title">How many orders each neighbourhood will send, hour by hour</h1>
          <p class="vi-desc">Every night we forecast the next 24 hours of orders for each of Lahore's 720 active hexagons, so hubs can schedule enough riders. LightGBM cuts the error from 71% to 54% (WAPE) compared with repeating yesterday, and halves it on days when Ramadan starts or ends.</p>
        </div>

        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Forecast grid</div>
            <div class="sv">720 Hexes &times; 24h</div>
            <div class="ss">397,440 hexagon-hours tested</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Error repeating yesterday</div>
            <div class="sv">70.9%</div>
            <div class="ss">112% on the day Ramadan changes</div>
          </div>
          <div class="stat-tile highlight">
            <div class="sk">Error with LightGBM</div>
            <div class="sv">54.4%</div>
            <div class="ss">half the error on Ramadan change days</div>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">Error by type of day (WAPE, lower is better)</div>
          <div class="scroll-table"><table id="tblDemandWape"></table></div>
        </div>

        <div class="box">
          <div class="box-hd">Forecast vs. actual, five days</div>
          <div class="box-bd fig-wrap">
            <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: 24h Demand Forecast WAPE">
              <img class="fig" src="figures_d2/03_h3_demand_forecast_wape.png" alt="Demand forecast WAPE" />
            </button>
            
          </div>
        </div>
      </div>

      <!-- D2 VIEW 3: COD FAILED-DELIVERY RISK & SHAP -->
      <div id="view-d2-cod" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 2 · COD refusal risk</div>
          <h1 class="vi-title">Spotting the cash orders likely to be refused at the door</h1>
          <p class="vi-desc">6.4% of cash-on-delivery orders are refused at the door, and each one is a wasted trip. The model scores every COD order before dispatch and suggests a step to match the risk: a WhatsApp confirmation, a prepay discount, or payment upfront. Try it on the left.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">Score an order</div>
            <div class="box-bd">
              <div class="field">
                <label for="codVal"><span>Order value</span><span class="mono" id="lblCodVal">3,200 PKR</span></label>
                <input type="range" id="codVal" min="500" max="14000" step="250" value="3200" oninput="updateCodSim()" />
              </div>
              <div class="field">
                <label for="codConf"><span>Address confidence</span><span class="mono" id="lblCodConf">0.44</span></label>
                <input type="range" id="codConf" min="0.20" max="0.98" step="0.02" value="0.44" oninput="updateCodSim()" />
              </div>
              <div class="field">
                <label for="codDelay"><span>Expected delay past the promise</span><span class="mono" id="lblCodDelay">+16 min</span></label>
                <input type="range" id="codDelay" min="-2" max="35" step="1" value="16" oninput="updateCodSim()" />
              </div>
              <div class="field">
                <label for="codZone"><span>Area</span></label>
                <select id="codZone" onchange="updateCodSim()">
                  <option value="HUB_DH5">DHA Phase 5 (Low refusal zone)</option>
                  <option value="HUB_GUL">Gulberg III (Commercial core)</option>
                  <option value="HUB_JHR" selected>Johar Town (Suburban hub)</option>
                  <option value="HUB_MGH">Mughalpura (High cash-refusal zone)</option>
                  <option value="HUB_ANK">Anarkali / Old City (High cash-refusal zone)</option>
                </select>
              </div>
              <div class="field">
                <label for="codCond"><span>Conditions</span></label>
                <select id="codCond" onchange="updateCodSim()">
                  <option value="normal">Clear, day or evening</option>
                  <option value="rain" selected>Raining</option>
                  <option value="latenight">Late night, 23:00&ndash;02:00</option>
                </select>
              </div>

              <div class="res-card" style="margin-top:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <span class="res-big" id="outCodProb">--</span>
                  <span id="outCodTierBadge" class="tier-tag">--</span>
                </div>
                <div class="res-label">Before dispatch</div>
                <div style="font-size:0.9375rem; font-weight:600;" id="outCodAction">--</div>
              </div>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:16px;">
              <div class="stat-tile">
                <div class="sk">PR-AUC</div>
                <div class="sv">0.119</div>
                <div class="ss">random 0.063, perfect 0.124: good for ranking who to confirm first</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Refusals caught in the riskiest 10%</div>
                <div class="sv">23%</div>
                <div class="ss">2.3&times; better than picking at random</div>
              </div>
              <div class="stat-tile highlight">
                <div class="sk">Refused order value avoided, est.</div>
                <div class="sv">~PKR 5.3M a week</div>
                <div class="ss">upper bound: assumes each step stops 22&ndash;65% of refusals, before discount costs</div>
              </div>
            </div>

            <div class="box" style="margin-bottom:16px;">
              <div class="box-hd">Risk tiers and what we do (46,654 test orders)</div>
              <div class="scroll-table"><table id="tblCodTiers"></table></div>
            </div>

            <div class="split-2" style="margin-top:0;">
              <div class="box">
                <div class="box-hd">Precision&ndash;recall and tier calibration</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: COD Risk PR Curve">
                    <img class="fig" src="figures_d2/04_cod_risk_pr_curve_and_tiers.png" alt="COD PR Curve" />
                  </button>
                  
                </div>
              </div>
              <div class="box">
                <div class="box-hd">What drives the risk (SHAP)</div>
                <div class="box-bd fig-wrap">
                  <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: COD Risk SHAP Summary">
                    <img class="fig" src="figures_d2/05_cod_risk_shap_summary.png" alt="SHAP beeswarm" />
                  </button>
                  
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D2 VIEW 4: PREP-TIME & JUST-IN-TIME DISPATCH -->
      <div id="view-d2-prep" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 2 · Kitchen prep timing</div>
          <h1 class="vi-title">Send the rider so they arrive as the bag is sealed</h1>
          <p class="vi-desc">If the food takes 13 minutes and the rider is 4 minutes away, sending them now means 9 minutes at the counter. Predicting prep time lets us hold the rider just long enough, without leaving food on the shelf. Compared with a fixed hold, that saves 0.64 minutes an order, about 268 rider-hours a day.</p>
        </div>

        <div class="workbench">
          <div class="box">
            <div class="box-hd">When to send the rider</div>
            <div class="box-bd">
              <div class="field">
                <label for="prepLoad"><span>Kitchen load</span><span class="mono" id="lblPrepLoad">1.05x cap</span></label>
                <input type="range" id="prepLoad" min="0.30" max="1.65" step="0.05" value="1.05" oninput="updatePrepSim()" />
              </div>
              <div class="field">
                <label for="prepRiderTravel"><span>Rider&rsquo;s time to the hub</span><span class="mono" id="lblRiderDist">4.5 min</span></label>
                <input type="range" id="prepRiderTravel" min="2.0" max="12.0" step="0.5" value="4.5" oninput="updatePrepSim()" />
              </div>
              <div class="field">
                <label for="prepSale"><span>Type of day</span></label>
                <select id="prepSale" onchange="updatePrepSim()">
                  <option value="0">Normal day</option>
                  <option value="1">Mega sale day</option>
                </select>
              </div>
              <ul class="kv-list" style="margin-top:12px; border-top:1px solid var(--border); padding-top:8px;">
                <li><span class="k">Predicted prep (P50 / P38)</span><span class="v" id="outPredPrep">--</span></li>
                <li><span class="k">Hold the rider for</span><span class="v" id="outJitHold">--</span></li>
                <li><span class="k">Rider waits if sent now</span><span class="v" id="outNaiveWait">--</span></li>
                <li><span class="k">&hellip;with a fixed hold</span><span class="v" id="outStaticWait">--</span></li>
                <li><span class="k">&hellip;with the model</span><span class="v" id="outJitWait">--</span></li>
              </ul>
            </div>
          </div>

          <div>
            <div class="split-3" style="margin-bottom:16px;">
              <div class="stat-tile">
                <div class="sk">Prep-time error</div>
                <div class="sv">1.5 min</div>
                <div class="ss">vs. 2.4 min using the hub average</div>
              </div>
              <div class="stat-tile highlight">
                <div class="sk">Saved vs. a fixed hold</div>
                <div class="sv">0.64 min</div>
                <div class="ss">per order, about 33 full-time riders</div>
              </div>
              <div class="stat-tile">
                <div class="sk">Saved vs. sending at once</div>
                <div class="sv">5.6 min</div>
                <div class="ss">per order; food waits about 3 seconds</div>
              </div>
            </div>

            <div class="box">
              <div class="box-hd">Rider wait by dispatch rule (25,000 orders a day)</div>
              <div class="box-bd fig-wrap">
                <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Prep-Time JIT Dispatch Savings">
                  <img class="fig" src="figures_d2/06_prep_time_jit_dispatch_savings.png" alt="Prep JIT savings" />
                </button>
                
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ================================================================= -->
      <!-- DAY 1 VIEWS                                                       -->
      <!-- ================================================================= -->

      <!-- D1 VIEW 1: GEOSPATIAL EDA -->
      <div id="view-d1-eda" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 1 · Delivery maps</div>
          <h1 class="vi-title">Where the orders are, and where deliveries go wrong</h1>
          <p class="vi-desc">1.48 million orders over 60 days, mapped onto hexagons. The busiest 20% of hexagons send 62% of orders. Switch layers to see late deliveries, COD refusals, rider utilisation, and the evenings when riders can't keep up.</p>
        </div>

        <div class="workbench">
          <div style="display:flex; flex-direction:column; gap:14px;">
            <div class="box">
              <div class="box-hd">Map layer</div>
              <div class="box-bd"><div class="layer-list" id="layerList"></div></div>
            </div>
            <div class="box">
              <div class="box-hd">What it shows</div>
              <div class="box-bd"><p class="note-text" id="layerFinding"></p></div>
            </div>
            <div class="box">
              <div class="box-hd">Dataset</div>
              <div class="box-bd"><ul class="kv-list" id="sidebarStats"></ul></div>
            </div>
          </div>
          <div>
            <div class="box">
              <div class="box-hd">
                <span id="activeMapTitle">Order density</span>
                <a id="activeMapRaw" class="raw-link" href="maps/03_order_density_heatmap.html" target="_blank">Open in new tab</a>
              </div>
              <iframe id="edaIframe" class="map-canvas" src="maps/03_order_density_heatmap.html"></iframe>
            </div>
            <div class="split-2">
              <div class="box">
                <div class="box-hd">Delivery time by area</div>
                <div class="scroll-table"><table id="tblAreas"></table></div>
              </div>
              <div class="box">
                <div class="box-hd">Rider utilisation by hub (60-day average)</div>
                <div class="scroll-table"><table id="tblRiders"></table></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D1 VIEW 2: PAKISTANI ADDRESS GEOCODER -->
      <div id="view-d1-geocoder" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 1 · Address geocoder</div>
          <h1 class="vi-title">Turning &ldquo;Jamia Masjid ke samne&rdquo; into a pin on the map</h1>
          <p class="vi-desc">Lahore addresses are rarely written the way maps expect. The geocoder cleans up the text, picks out house, street, block, area and landmark, and matches them against 5,450 OpenStreetMap landmarks. On 200 hand-labelled addresses, 95% land within 100 m. Try a sample or type your own.</p>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">
            <span>Try an address</span>
            <span style="color:var(--muted); font-weight:500;">5,450 OSM landmarks + Nominatim</span>
          </div>
          <div class="box-bd">
            <div style="display:grid; grid-template-columns: 260px 1fr auto; gap:8px; margin-bottom:12px;">
              <label for="sampleSelect" class="sr-only">Sample Lahore address presets</label>
              <select id="sampleSelect" onchange="document.getElementById('rawAddrInput').value = this.value; runGeocoder();">
                <option value="H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr">Sample: Johar Town (Roman Urdu)</option>
                <option value="Makan 12-A, St#4, Opp Gaddafi Stadium, Glbrg III, Lahore">Sample: Gulberg III</option>
                <option value="Plot# 88, Sec Y, Nr. Sheeba Park, DHA Ph 3, Lhr">Sample: DHA Phase 3</option>
                <option value="Ho# 19, 3 wali gali, Model Town Park k pas, Mdl Twn Blk C">Sample: Model Town</option>
                <option value="H.No 45, Pakki Thatti, Poonch Rd ke samne, Smnbd, Lhr">Sample: Samanabad</option>
              </select>
              <label for="rawAddrInput" class="sr-only">Raw Pakistani delivery address input</label>
              <input type="text" id="rawAddrInput" value="H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr" onkeydown="if(event.key==='Enter') runGeocoder();" />
              <button type="button" class="btn" onclick="runGeocoder()">Find on map</button>
            </div>
            <div class="split-2" style="margin-top:0;">
              <div id="geocodeResultCard" class="res-card" aria-live="polite">
                <div style="color:var(--muted); font-size:0.875rem;">Press Find on map to see the parsed address and pin.</div>
              </div>
              <div id="livePinMap" role="region" aria-label="Geocoded pin interactive map"></div>
            </div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">
              <span>200 test addresses: true vs. found</span>
              <a class="raw-link" href="maps/02_address_accuracy_map.html" target="_blank">Open in new tab</a>
            </div>
            <iframe class="map-canvas" style="height:430px;" src="maps/02_address_accuracy_map.html"></iframe>
          </div>
          <div class="box">
            <div class="box-hd">Error distribution and confidence</div>
            <div class="box-bd">
              <div class="fig-wrap">
                <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: 200-Address Evaluation Error CDF">
                  <img class="fig" src="figures/03_address_accuracy_eval.png" alt="Address accuracy evaluation" />
                </button>
                
              </div>
              <div style="margin-top:10px;">
                <label for="evalFilter" class="sr-only">Filter 200 benchmark addresses</label>
                <input type="text" id="evalFilter" placeholder="Filter by area or landmark" oninput="updateEvalTable()" style="margin-bottom:8px;" />
                <div class="scroll-table" style="max-height:190px;"><table id="tblEval"></table></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- D1 VIEW 3: ROAD NETWORK & OSRM -->
      <div id="view-d1-routing" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 1 · Road network</div>
          <h1 class="vi-title">Real roads are 38% longer than a straight line</h1>
          <p class="vi-desc">A crow can fly over the canal or the Cantt railway; a rider has to find the next underpass. Across 2,992 trips the road route averaged 1.38&times; the straight-line distance, and 1.61&times; for the worst 10%. That gap is why straight-line ETAs were wrong.</p>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">
              <span>Straight line vs. the road a rider takes</span>
              <a class="raw-link" href="maps/00_circuity_detours.html" target="_blank">Open in new tab</a>
            </div>
            <iframe class="map-canvas" style="height:520px;" src="maps/00_circuity_detours.html"></iframe>
          </div>
          <div style="display:flex; flex-direction:column; gap:16px;">
            <div class="box">
              <div class="box-hd">Road &divide; straight-line distance, 2,992 trips</div>
              <div class="box-bd fig-wrap">
                <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: Straight-Line vs OSRM Road Distance">
                  <img class="fig" src="figures/01_straight_vs_road_distance.png" alt="Circuity plot" />
                </button>
                
              </div>
            </div>
            <div class="box">
              <div class="box-hd">Lahore&rsquo;s drivable roads by type (21,677 km)</div>
              <div class="scroll-table" style="max-height:220px;"><table id="tblHighways"></table></div>
            </div>
          </div>
        </div>
      </div>

      <!-- D1 VIEW 4: H3 GRID SPEC -->
      <div id="view-d1-h3" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 1 · H3 hexagon grid</div>
          <h1 class="vi-title">Why we split Lahore into 557-metre hexagons</h1>
          <p class="vi-desc">Every H3 hexagon's neighbours are the same distance away, which keeps demand maps and forecasts even. Resolution 8 (about 0.8 km&sup2;, two minutes across on a bike, roughly 34 orders a day per cell) is detailed enough to plan with and busy enough to forecast. Resolution 7 is used for hub areas and 9 for hotspots.</p>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">Resolution options compared</div>
          <div class="scroll-table"><table id="tblH3"></table></div>
        </div>
        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">
              <span>Hexagons at resolutions 7, 8 and 9</span>
              <a class="raw-link" href="maps/01_h3_resolution_comparison.html" target="_blank">Open in new tab</a>
            </div>
            <iframe class="map-canvas" style="height:480px;" src="maps/01_h3_resolution_comparison.html"></iframe>
          </div>
          <div class="box">
            <div class="box-hd">Cell size vs. orders per cell</div>
            <div class="box-bd fig-wrap">
              <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: H3 Resolution Trade-off">
                <img class="fig" src="figures/02_h3_resolution_tradeoff.png" alt="H3 tradeoff" />
              </button>
              
            </div>
          </div>
        </div>
      </div>

      <!-- D1 VIEW 5: 60-DAY POSTGIS DATASET -->
      <div id="view-d1-dataset" class="view">
        <div class="view-intro">
          <div class="vi-eyebrow">Day 1 · 60-day dataset</div>
          <h1 class="vi-title">60 days of synthetic Lahore orders</h1>
          <p class="vi-desc"><span data-bind="total_orders">1,479,874</span> orders from 15 hubs and 800 riders, placed on 3,500 real Lahore street intersections and stored in PostGIS. It includes lunch and dinner rushes, 30 days of Ramadan with Sehri and Iftar shifts, rainstorms, sale days and COD refusals. No real customer data.</p>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Orders per hour: regular days vs. Ramadan</div>
            <div class="box-bd">
              <canvas id="hourlyChart" height="185"></canvas>
              <p class="note-text" style="margin-top:12px;">
                60 days, 15 February to 15 April 2026, stored in PostgreSQL 16 with PostGIS. Ramadan moves the lunch peak into a sharp 16:00&ndash;18:00 rush before Iftar, plus a Sehri wave from 01:00 to 03:00.
              </p>
            </div>
          </div>
          <div class="box">
            <div class="box-hd">Summary charts</div>
            <div class="box-bd fig-wrap">
              <button type="button" class="fig-trigger" onclick="openLightbox(this)" aria-label="Enlarge figure: 60-Day Geospatial EDA Summary">
                <img class="fig" src="figures/04_geospatial_eda_summary.png" alt="EDA summary panels" />
              </button>
              
            </div>
          </div>
        </div>
      </div>
      </main>
    </div>
  </div>

  <!-- FULL-RES FIGURE LIGHTBOX MODAL -->
  <dialog id="figModal" aria-labelledby="figModalCaption" onclick="if(event.target===this) closeLightbox();">
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <span class="mono" style="font-size:0.8125rem; font-weight:600;" id="figModalCaption">Figure</span>
      <button type="button" class="ghost-btn" onclick="closeLightbox()">Close (Esc)</button>
    </div>
    <img id="figModalImg" src="" alt="Enlarged figure" />
  </dialog>

  <script>
    let DATA = null, MODELS = null, GAZ = [], EVAL = [], PPO_ACTOR = null;
    let D4_ORDERS = {}, selectedOrderId = 2435229;
    let pinMap = null, pinMarker = null;
    let chartD4Policy = null, chartD4Rl = null, chartOverview = null, chartHourly = null;
    let lastLightboxTrigger = null;
    let chartD5Pair = null, chartD5City = null, d5Map = null, d5HexLayer = null, D5_DEMAND = null;

    const VIEW_META = {
      'overview':   ['RaftarExpress', 'Overview'],
      'd1-eda':     ['Day 1 · Map & data', 'Delivery maps'],
      'd1-geocoder':['Day 1 · Map & data', 'Address geocoder'],
      'd1-routing': ['Day 1 · Map & data', 'Road network'],
      'd1-h3':      ['Day 1 · Map & data', 'H3 hexagon grid'],
      'd1-dataset': ['Day 1 · Map & data', '60-day dataset'],
      'd2-eta':     ['Day 2 · Predictions', 'Delivery time'],
      'd2-demand':  ['Day 2 · Predictions', 'Demand forecast'],
      'd2-cod':     ['Day 2 · Predictions', 'COD refusal risk'],
      'd2-prep':    ['Day 2 · Predictions', 'Kitchen prep timing'],
      'd3-routes':  ['Day 3 · Routing', 'Route planning'],
      'd3-rolling': ['Day 3 · Routing', 'Batching & re-planning'],
      'd3-pareto':  ['Day 3 · Routing', 'Fairness & breaks'],
      'd3-milp':    ['Day 3 · Routing', 'The maths'],
      'd4-twin':    ['Day 4 · Simulation & agents', 'Simulated city'],
      'd4-rl':      ['Day 4 · Simulation & agents', 'Moving riders early'],
      'd4-agent':   ['Day 4 · Simulation & agents', 'Customer agent'],
      'd4-copilot': ['Day 4 · Simulation & agents', 'Ops copilot'],
      'd5-live':    ['Day 5 · Live platform', 'Live dispatch system'],
      'd5-demand':  ['Day 5 · Live platform', "Tomorrow's demand"],
      'd5-impact':  ['Day 5 · Live platform', 'Impact & A/B test']
    };

    const HUMAN_LABELS = {
      '1_Greedy_Immediate': 'Greedy Immediate (FIFO)',
      '2_Hungarian_Batch_5m': 'Hungarian 2-min Batch + JIT',
      '3_ORTools_Rolling_VRP': 'OR-Tools Rolling VRP',
      '1_No_Repositioning': 'No Repositioning (Local Only)',
      '2_Reactive_Queue_Rule': 'Reactive Queue Rule',
      '3_DQN_Repositioning': 'DQN Agent',
      '4_PPO_Repositioning': 'PPO Agent',
      'Rider_Chosen_Order': 'Rider-Chosen Baseline',
      'Nearest_Neighbour': 'Nearest Neighbour',
      'Two_Opt_Local_Search': '2-Opt Local Search',
      'ORTools_CheapestArc_Greedy': 'OR-Tools Cheapest Arc',
      'ORTools_Savings_Greedy': 'OR-Tools Savings',
      'ORTools_ParallelInsert_Greedy': 'OR-Tools Parallel Insert',
      'ORTools_SimulatedAnnealing': 'OR-Tools Simulated Annealing',
      'ORTools_TabuSearch': 'OR-Tools Tabu Search',
      'ORTools_GuidedLocalSearch': 'OR-Tools Guided Local Search',
      'Legacy_StraightLine': 'Legacy Straight-Line Formula',
      'OSRM_Baseline': 'OSRM Road + Static Median',
      'Linear_Regression': 'Ridge Linear Regression',
      'EN_ROUTE_WITH_RIDER': 'On the way',
      'PREPARING_AT_HUB': 'Being prepared',
      'HELD_FOR_COD_CONFIRMATION': 'Waiting for COD check',
      'DELIVERED': 'Delivered'
    };
    const humanize = s => HUMAN_LABELS[s] || s;

    const HUB_NAMES = {
      HUB_GUL: 'Gulberg III', HUB_JHR: 'Johar Town', HUB_DH5: 'DHA Phase 5', HUB_DH3: 'DHA Phase 3',
      HUB_MDL: 'Model Town', HUB_AIT: 'Allama Iqbal Town', HUB_WPD: 'Wapda Town', HUB_TWN: 'Township',
      HUB_GDN: 'Garden Town', HUB_SHD: 'Shadman', HUB_CNT: 'Cantt', HUB_SMN: 'Samanabad',
      HUB_GRV: 'Gulshan-e-Ravi', HUB_MGH: 'Mughalpura', HUB_ANK: 'Anarkali'
    };
    const hubName = id => HUB_NAMES[id] || id;
    // "4: Move 4 Riders HUB_MDL -> HUB_JHR"  ->  "Move 4 riders: Model Town → Johar Town"
    const prettyAction = raw => {
      const s = String(raw).replace(/^\d+:\s*/, '');
      const mv = s.match(/Move (\d+) Riders (HUB_\w+) -> (HUB_\w+)/);
      if (mv) return `Move ${mv[1]} riders: ${hubName(mv[2])} → ${hubName(mv[3])}`;
      return s.startsWith('HOLD') ? 'Hold: keep riders where they are' : s;
    };
    const titleCase = s => String(s).charAt(0).toUpperCase() + String(s).slice(1).toLowerCase();

    const AREAS = {
      "Johar Town": [31.4697, 74.2728], "Gulberg III": [31.5102, 74.3441], "Gulberg II": [31.5245, 74.3492],
      "DHA Phase 5": [31.4622, 74.4085], "DHA Phase 3": [31.4742, 74.3765], "DHA Phase 1": [31.4805, 74.3910],
      "Model Town": [31.4839, 74.3257], "Garden Town": [31.5028, 74.3220], "Faisal Town": [31.4775, 74.3045],
      "Allama Iqbal Town": [31.5124, 74.2845], "Wapda Town": [31.4348, 74.2644], "Township": [31.4508, 74.3095],
      "Shadman": [31.5410, 74.3315], "Samanabad": [31.5355, 74.2980], "Gulshan-e-Ravi": [31.5522, 74.2795],
      "Cantt": [31.5398, 74.3872], "Mughalpura": [31.5695, 74.3665], "Anarkali": [31.5686, 74.3105]
    };

    function announceStatus(msg) {
      const el = document.getElementById('a11yAnnouncer');
      if (el) el.textContent = msg;
    }

    function toggleMobileNav(open) {
      const sb = document.getElementById('appSidebar');
      const bd = document.getElementById('drawerBackdrop');
      const tg = document.getElementById('menuToggleBtn');
      sb.classList.toggle('open', open);
      bd.classList.toggle('open', open);
      if (tg) tg.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) {
        const activeBtn = sb.querySelector('.side-btn.active') || sb.querySelector('.side-btn');
        activeBtn?.focus();
      } else if (tg && window.innerWidth <= 1040) {
        tg.focus();
      }
    }

    function openLightbox(triggerEl) {
      lastLightboxTrigger = triggerEl;
      const imgEl = triggerEl.tagName === 'IMG' ? triggerEl : triggerEl.querySelector('img');
      const dlg = document.getElementById('figModal');
      document.getElementById('figModalImg').src = imgEl.src;
      document.getElementById('figModalCaption').textContent = imgEl.alt || 'Publication Figure';
      dlg.showModal();
    }

    function closeLightbox() {
      const dlg = document.getElementById('figModal');
      if (dlg.open) dlg.close();
      if (lastLightboxTrigger) { lastLightboxTrigger.focus(); lastLightboxTrigger = null; }
    }

    function copyCurrentViewLink() {
      const url = window.location.href;
      const done = () => {
        const btn = document.getElementById('btnCopyHash');
        btn.textContent = 'Copied';
        announceStatus('View deep-link copied to clipboard');
        setTimeout(() => { btn.textContent = 'Copy link'; }, 1500);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(done).catch(() => {
          const ta = document.createElement('textarea');
          ta.value = url; document.body.appendChild(ta); ta.select();
          try { document.execCommand('copy'); } catch (_) {}
          document.body.removeChild(ta);
          done();
        });
      } else {
        done();
      }
    }

    function openView(name, updateHash = true) {
      if (!VIEW_META[name]) name = 'overview';
      document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
      document.querySelectorAll('.side-btn').forEach(b => {
        const isAct = b.dataset.view === name;
        b.classList.toggle('active', isAct);
        if (isAct) b.setAttribute('aria-current', 'page');
        else b.removeAttribute('aria-current');
      });
      document.getElementById('view-' + name).classList.add('active');

      const [sec, ttl] = VIEW_META[name];
      document.getElementById('crumbSection').textContent = sec;
      document.getElementById('crumbTitle').textContent = ttl;
      announceStatus(`Opened ${sec}: ${ttl}`);
      if (document.getElementById('appSidebar').classList.contains('open')) toggleMobileNav(false);

      if (updateHash && window.location.hash !== '#' + name) {
        history.replaceState(null, '', '#' + name);
      }
      window.scrollTo({ top: 0, behavior: 'instant' });

      // Ensure Chart.js canvases resize crisply after moving from display:none -> block
      setTimeout(() => {
        chartOverview?.resize();
        chartD4Policy?.resize();
        chartD4Rl?.resize();
        chartHourly?.resize();
        chartD5Pair?.resize();
        chartD5City?.resize();
      }, 40);

      if (name === 'd5-demand') setTimeout(initD5Demand, 80);

      if (name === 'd1-geocoder') {
        setTimeout(() => {
          if (!pinMap) {
            pinMap = L.map('livePinMap').setView([31.5102, 74.3441], 13);
            L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
              attribution: '&copy; OpenStreetMap contributors'
            }).addTo(pinMap);
            runGeocoder();
          } else { pinMap.invalidateSize(); }
        }, 80);
      }
      if (name === 'd3-milp' && window.renderMathInElement) {
        renderMathInElement(document.getElementById('view-d3-milp'), {
          delimiters: [
            { left: '$$', right: '$$', display: true },
            { left: '\\(', right: '\\)', display: false }
          ]
        });
      }
    }

    function fillTable(id, cols, rows) {
      const el = document.getElementById(id);
      const th = '<thead><tr>' + cols.map(c => `<th class="${c.num ? 'num' : ''}">${c.label}</th>`).join('') + '</tr></thead>';
      const tb = '<tbody>' + rows.map(r => {
        const cls = r._selected ? ' class="selected-row"' : '';
        return `<tr${cls}>` + cols.map(c => `<td class="${c.num ? 'num' : ''}">${r[c.key] ?? ''}</td>`).join('') + '</tr>';
      }).join('') + '</tbody>';
      el.innerHTML = th + tb;
    }


    // ---------------- DAY 5: LIVE SYSTEM, TOMORROW'S DEMAND, IMPACT ----------------
    const D5_SHOTS = {
      ops: ['figures_d5/ops.jpg', 'Ops live map: every rider coloured by status, live tiles, cash orders held for confirmation, and the event feed with assignments, paired orders and repositioning moves.'],
      rider: ['figures_d5/rider.jpg', 'Rider view: the current job, cash to collect and the customer\'s ETA. On a paired trip it also shows the second, same-direction stop.'],
      track: ['figures_d5/track.jpg', 'Customer tracking: an ETA range that updates every few seconds as the rider moves, and chat that answers from the live order ("Mera parcel kahan hai?").'],
      kpis: ['figures_d5/kpis.jpg', 'Management: today\'s numbers, hub load against kitchen capacity, tomorrow\'s demand by area and the savings summary. On time is near 100% here only because simulated riders move the way the model expects; use the 10-day comparison for decisions.']
    };
    function showD5Shot(key) {
      const [src, cap] = D5_SHOTS[key];
      const img = document.getElementById('d5ShotImg');
      img.src = src; img.alt = cap;
      document.getElementById('d5ShotCap').textContent = cap;
      document.querySelectorAll('.d5-tabs .chip-btn').forEach(b => b.classList.toggle('active', b.dataset.shot === key));
    }
    const fmtN = (v, d = 0) => Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
    const pkrM = v => 'PKR ' + (v / 1e6).toFixed(1) + 'M';

    function renderD5Live() {
      const t = DATA.d5_load, x6 = DATA.d5_load_x6;
      if (!t) return;
      document.getElementById('kpiD5Pings').textContent = fmtN(t.load.pings_acked);
      document.getElementById('kpiD5PingsSub').textContent = `${fmtN(t.load.pings_per_s, 0)} a second from 800 riders, 10 minutes`;
      document.getElementById('kpiD5Rtt').textContent = fmtN(t.load.ping_rtt_ms_p95) + ' ms';
      document.getElementById('kpiD5Disp').textContent = (t.server_kpis.dispatch_ms_p95 / 1000).toFixed(1) + ' s';
      document.getElementById('kpiD5DispSub').textContent = `95% of orders; median ${(t.server_kpis.dispatch_ms_p50 / 1000).toFixed(1)} s`;
      document.getElementById('kpiD5Err').textContent = fmtN(t.load.client_errors);
      if (x6) document.getElementById('kpiD5X6').textContent =
        `${fmtN(x6.server_kpis.orders)} orders in 10 minutes, ${fmtN(x6.load.client_errors)} errors`;
      showD5Shot('ops');
    }

    function renderD5Impact() {
      const s = DATA.d5_impact;
      if (!s) return;
      const c = s.current, p = s.platform, m = s.monthly_savings_pkr, f = s.fleet;
      const pct = (a, b) => ((b - a) / a * 100).toFixed(1) + '%';
      document.getElementById('kpiD5Save').textContent = pkrM(m.base.total_pkr);
      document.getElementById('kpiD5SaveRange').textContent = `range ${pkrM(m.low.total_pkr)} to ${pkrM(m.high.total_pkr)}`;
      document.getElementById('kpiD5Cost').textContent = pct(c.cost_per_order_pkr, p.cost_per_order_pkr);
      document.getElementById('kpiD5CostSub').textContent = `PKR ${c.cost_per_order_pkr.toFixed(1)} → ${p.cost_per_order_pkr.toFixed(1)}`;
      document.getElementById('kpiD5Cod').textContent = pct(c.failed_cod, p.failed_cod);
      document.getElementById('kpiD5CodSub').textContent = `${c.failed_cod} → ${p.failed_cod} over 10 days`;
      document.getElementById('kpiD5Riders').textContent = `${f.riders_needed_current} → ${f.riders_needed_platform}`;
      const eta = {};
      (s.eta_accuracy?.comparison || []).forEach(r => { eta[r.model] = r; });
      const rows = [
        ['Cost per delivered order (PKR)', c.cost_per_order_pkr.toFixed(1), p.cost_per_order_pkr.toFixed(1), pct(c.cost_per_order_pkr, p.cost_per_order_pkr)],
        ['Rider km per order', c.km_per_order.toFixed(2), p.km_per_order.toFixed(2), pct(c.km_per_order, p.km_per_order)],
        ['Empty km per order (to the hub)', c.deadhead_km_per_order.toFixed(2), p.deadhead_km_per_order.toFixed(2), pct(c.deadhead_km_per_order, p.deadhead_km_per_order)],
        ['Delivered on time (35 min)', c.on_time_pct.toFixed(1) + '%', p.on_time_pct.toFixed(1) + '%', '+' + (p.on_time_pct - c.on_time_pct).toFixed(1) + ' pts'],
        ['Mean delivery time (min)', c.mean_delivery_mins.toFixed(1), p.mean_delivery_mins.toFixed(1), (p.mean_delivery_mins - c.mean_delivery_mins).toFixed(1) + ' min'],
        ['Failed COD deliveries', fmtN(c.failed_cod), fmtN(p.failed_cod), pct(c.failed_cod, p.failed_cod)],
        ['Orders paired', '0', fmtN(p.paired_orders), ''],
      ];
      if (eta.Legacy_StraightLine && eta.LightGBM) rows.push(['ETA error, Day 2 test set (min)', eta.Legacy_StraightLine.mae_mins.toFixed(2), eta.LightGBM.mae_mins.toFixed(2), pct(eta.Legacy_StraightLine.mae_mins, eta.LightGBM.mae_mins)]);
      fillTable('tblD5Impact', [{ key: 'a', label: 'Measure' }, { key: 'b', label: 'Today', num: true }, { key: 'c', label: 'Platform', num: true }, { key: 'd', label: 'Change', num: true }],
        rows.map(([a, b, cc, d]) => ({ a, b, c: cc, d: d ? `<b style="color:var(--pos-ink)">${d}</b>` : '' })));
      const sv = [
        ['Km saved', 'km_saved', v => fmtN(v)], ['Petrol saved (litres)', 'litres_saved', v => fmtN(v)],
        ['Fuel and maintenance', 'fuel_and_maintenance_pkr', pkrM], ['Rider hours saved', 'rider_hours_saved', v => fmtN(v)],
        ['Rider time', 'rider_time_pkr', pkrM], ['Failed COD avoided', 'failed_cod_avoided', v => fmtN(v)],
        ['COD handling', 'failed_cod_handling_pkr', pkrM], ['Total', 'total_pkr', v => `<b>${pkrM(v)}</b>`],
      ];
      fillTable('tblD5Savings', [{ key: 'a', label: '' }, { key: 'l', label: 'Low', num: true }, { key: 'b', label: 'Base', num: true }, { key: 'h', label: 'High', num: true }],
        sv.map(([a, k, f2]) => ({ a, l: f2(m.low[k]), b: f2(m.base[k]), h: f2(m.high[k]) })));

      const grid = s.pairing_tradeoff_without_cod_check || [];
      const labels = grid.map(g => `${g.pair_km} km · ${g.pair_delay_min} min`);
      const head = s.pairing_setting || { pair_km: 1.0, pair_delay_min: 2.0 };
      const ctx = document.getElementById('d5PairChart').getContext('2d');
      if (chartD5Pair) chartD5Pair.destroy();
      chartD5Pair = new Chart(ctx, {
        data: {
          labels,
          datasets: [
            { type: 'bar', label: 'Cost per order (PKR)', yAxisID: 'y', data: grid.map(g => g.cost_per_order_pkr),
              backgroundColor: grid.map(g => g.pair_km === head.pair_km && g.pair_delay_min === head.pair_delay_min ? '#e08a1e' : '#cfc6b5'), borderRadius: 4, maxBarThickness: 46 },
            { type: 'line', label: 'On time (%)', yAxisID: 'y2', data: grid.map(g => g.on_time_pct), borderColor: '#1f6b4f', backgroundColor: '#1f6b4f', borderWidth: 2, pointRadius: 4, tension: 0.2 }
          ]
        },
        options: {
          responsive: true,
          plugins: { tooltip: { callbacks: { afterBody: items => { const g = grid[items[0].dataIndex]; return `${fmtN(g.paired_orders)} orders paired · ${g.km_per_order} km per order`; } } } },
          scales: {
            x: { ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { display: false } },
            y: { position: 'left', min: 256, title: { display: true, text: 'PKR per order (today 275.9)' }, ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { color: '#ece6da' } },
            y2: { position: 'right', min: 88, max: 90, title: { display: true, text: 'On time %' }, ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { display: false } }
          }
        }
      });

      const lv = DATA.d5_pair_live;
      if (lv) {
        const r = (lab, k, f2) => ({ a: lab, on: f2(lv.on.server_kpis[k]), off: f2(lv.off.server_kpis[k]) });
        fillTable('tblD5PairLive', [{ key: 'a', label: '' }, { key: 'on', label: 'Pairing on', num: true }, { key: 'off', label: 'Pairing off', num: true }], [
          r('Orders', 'orders', v => fmtN(v)), r('Orders paired', 'paired', v => fmtN(v || 0)),
          r('Km per delivered order', 'km_per_order', v => Number(v).toFixed(2)),
          r('Order to rider, 95%', 'dispatch_ms_p95', v => (v / 1000).toFixed(1) + ' s'),
          { a: 'Errors', on: fmtN(lv.on.load.client_errors), off: fmtN(lv.off.load.client_errors) },
        ]);
      }
    }

    const D5_RAMP = ['#fbefdc', '#f6d3a1', '#eeac5c', '#d97f1f', '#a9520b', '#6e3005'];
    const hourLab = h => `${String(h).padStart(2, '0')}:00–${String((h + 1) % 24).padStart(2, '0')}:00`;
    async function initD5Demand() {
      if (d5Map) { d5Map.invalidateSize(); return; }
      try { D5_DEMAND = await (await fetch('data/demand_tomorrow.json')).json(); } catch (e) { return; }
      const d = D5_DEMAND;
      document.getElementById('kpiD5DemPred').textContent = fmtN(d.total_pred);
      document.getElementById('kpiD5DemAct').textContent = `${d.day}; actually ${fmtN(d.total_actual)}`;
      document.getElementById('kpiD5DemErr').textContent = d.citywide_hourly_error_pct + '%';
      document.getElementById('kpiD5DemCells').textContent = fmtN(d.cells.length);
      document.getElementById('d5HourSel').innerHTML = '<option value="all">Whole day</option>' +
        d.city_hourly_pred.map((v, h) => `<option value="${h}">${hourLab(h)} · ${fmtN(v)} orders</option>`).join('');
      d5Map = L.map('d5DemandMap').setView([31.5, 74.33], 11);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '&copy; OpenStreetMap contributors' }).addTo(d5Map);
      (DATA.d5_hubs || []).forEach(h => L.circleMarker([h.lat, h.lon], { radius: 6, color: '#fff', weight: 2, fillColor: '#1c1a16', fillOpacity: 1 })
        .addTo(d5Map).bindTooltip(`${escHtml(h.zone)} hub`));
      renderD5Demand();
    }
    function renderD5Demand() {
      const d = D5_DEMAND;
      if (!d || !d5Map) return;
      const sel = document.getElementById('d5HourSel').value;
      const val = c => sel === 'all' ? c.total : c.hourly[Number(sel)];
      const vals = d.cells.map(val).filter(v => v > 0).sort((a, b) => a - b);
      const q = f => vals[Math.min(vals.length - 1, Math.floor(f * vals.length))] || 0;
      const br = [q(0.3), q(0.55), q(0.75), q(0.9), q(0.97)];
      const col = v => D5_RAMP[br.filter(b => v > b).length];
      if (d5HexLayer) d5HexLayer.remove();
      d5HexLayer = L.layerGroup(d.cells.map(c => {
        const v = val(c);
        return L.polygon(c.boundary, { weight: 0.4, color: '#ffffff', fillColor: col(v), fillOpacity: v > 0.05 ? 0.8 : 0.15 })
          .bindTooltip(`${fmtN(v, 1)} orders ${sel === 'all' ? 'in the day' : hourLab(Number(sel))}<br>busiest hour ${hourLab(c.peak_hour)}`);
      })).addTo(d5Map);
      d5HexLayer.eachLayer(l => l.bringToBack());
      const unit = sel === 'all' ? 'orders in the day' : 'orders in the hour';
      document.getElementById('d5DemLegend').innerHTML =
        `<div style="display:flex;height:9px;margin-bottom:3px">${D5_RAMP.map(c => `<span style="flex:1;background:${c}"></span>`).join('')}</div>` +
        `<div style="display:flex;justify-content:space-between;font-family:'IBM Plex Mono';font-size:11px;color:var(--muted)"><span>0</span><span>${fmtN(br[2], 1)}</span><span>${fmtN(br[4], 1)}+ ${unit}</span></div>`;
      const hubs = DATA.d5_hubs || [];
      const near = c => { const [la, lo] = c.boundary[0]; let best = '', bd = 1e9; hubs.forEach(h => { const dd = (h.lat - la) ** 2 + (h.lon - lo) ** 2; if (dd < bd) { bd = dd; best = h.zone; } }); return best; };
      const top = [...d.cells].sort((a, b) => val(b) - val(a)).slice(0, 6);
      fillTable('tblD5TopCells', [{ key: 'r', label: 'Busiest areas' }, { key: 'h', label: 'Nearest hub' }, { key: 'v', label: 'Orders', num: true }],
        top.map((c, i) => ({ r: `#${i + 1} <span style="font-family:'IBM Plex Mono';font-size:11px">${c.h3.slice(0, 9)}…</span>`, h: escHtml(near(c)), v: fmtN(val(c), 1) })));
      const ctx = document.getElementById('d5CityChart').getContext('2d');
      if (chartD5City) chartD5City.destroy();
      chartD5City = new Chart(ctx, {
        data: {
          labels: d.city_hourly_pred.map((_, h) => String(h).padStart(2, '0')),
          datasets: [
            { type: 'bar', label: 'Forecast', data: d.city_hourly_pred, backgroundColor: d.city_hourly_pred.map((_, h) => sel === 'all' || Number(sel) === h ? '#e08a1e' : '#f3d6ad'), borderRadius: 2 },
            { type: 'line', label: 'What happened', data: d.city_hourly_actual, borderColor: '#5f574b', borderWidth: 1.5, pointRadius: 0, tension: 0.2 }
          ]
        },
        options: { responsive: true, plugins: { legend: { display: false } },
          scales: { x: { ticks: { font: { family: 'IBM Plex Mono', size: 10 }, maxTicksLimit: 8 }, grid: { display: false } },
                    y: { ticks: { font: { family: 'IBM Plex Mono', size: 10 } }, grid: { color: '#ece6da' } } } }
      });
    }

    // ---------------- DAY 4 RECORDED LLM RUN (static: no key in the page) ----------------
    function escHtml(t) {
      return String(t ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
    }
    const TOOL_NAMES = {
      get_order_status_and_eta: 'Status and ETA', reschedule_delivery: 'Reschedule',
      clarify_delivery_address: 'Fix address', confirm_cod_order: 'Confirm COD',
      raise_customer_complaint: 'Complaint', missing_order_id_guard: 'Ask for order number'
    };
    function verdictPill(v, usedLlm) {
      if (usedLlm) return '<span class="pill pill-pos">Assistant</span>';
      if (v.startsWith('rejected')) return `<span class="pill pill-info" title="Assistant reply didn't match the order record: ${escHtml(v)}">Standard reply</span>`;
      if (v.startsWith('error')) return `<span class="pill pill-info" title="Assistant unavailable: ${escHtml(v)}">Standard reply</span>`;
      return '<span class="pill pill-info">Standard reply</span>';
    }
    function renderD4LlmEval() {
      const ev = DATA && DATA.d4_llm_eval;
      if (!ev) return;
      const s = ev.summary;
      const modelName = s.model.replace(/^gemini-/, 'Gemini ').replace(/-flash-lite$/, ' Flash-Lite').replace(/-flash$/, ' Flash');
      const withId = ev.agent_turns.filter(r => r.order_id !== null).length;
      document.getElementById('txtD4LlmSummary').textContent =
        `Written by an AI model (${modelName}). Of ${s.agent_turns} sample messages, the assistant chose the right action for ${Math.round(s.tool_accuracy_llm_pct * withId / 100)} of ${withId} ` +
        `and every reply sent (${s.sent_replies_grounded} of ${s.agent_turns}) matched the order record. Recorded samples; the chat above uses standard replies.`;
      document.getElementById('txtD4CopilotNote').textContent =
        `Written by an AI model (${modelName}). Every number comes from the hub database and was checked before the answer was shown.`;
      fillTable('tblD4LlmTurns', [
        { key: 'msg', label: 'Customer message' },
        { key: 'tool', label: 'Action' },
        { key: 'reply', label: 'Reply' },
        { key: 'badge', label: 'Written by' }
      ], ev.agent_turns.map(r => ({
        msg: escHtml(r.message),
        tool: escHtml(TOOL_NAMES[r.tool_called] || r.tool_called),
        reply: escHtml(r.reply_sent),
        badge: verdictPill(r.llm_verdict, r.used_llm)
      })));
      fillTable('tblD4CopilotLlm', [
        { key: 'q', label: 'Question' },
        { key: 'a', label: 'Answer' },
        { key: 'badge', label: 'Written by' }
      ], ev.copilot_turns.map(c => ({
        q: escHtml(c.question) + `<div style="color:var(--muted); margin-top:4px; font-size:0.8125rem;">${escHtml(hubName(c.hub_id))} &middot; ${escHtml(new Date(c.target_date + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }))}</div>`,
        a: escHtml(c.answer_sent).replace(/\n/g, '<br>'),
        badge: verdictPill(c.llm_verdict, c.used_llm)
      })));
    }

    // ---------------- DAY 4 DIGITAL TWIN, PPO RL & CONVERSATIONAL AGENTS ----------------
    function renderD4PolicyChart() {
      if (!DATA || !DATA.d4_pol_daily) return;
      const metric = document.getElementById('d4ChartMetric').value;
      const dates = [...new Set(DATA.d4_pol_daily.map(r => r.sim_date))].sort();
      const specs = [
        ['1_Greedy_Immediate', 'Greedy, first come first served', '#b8ad98'],
        ['2_Hungarian_Batch_5m', 'Hungarian batching every 2 min', '#5f574b'],
        ['3_ORTools_Rolling_VRP', 'OR-Tools re-planning', '#e08a1e']
      ];
      const datasets = specs.map(([key, label, col]) => ({
        label,
        data: dates.map(d => {
          const hit = DATA.d4_pol_daily.find(r => r.sim_date === d && r.policy_name === key);
          return hit ? hit[metric] : null;
        }),
        borderColor: col,
        backgroundColor: col + '22',
        borderWidth: 2,
        pointRadius: 3,
        tension: 0.22
      }));

      const ctx = document.getElementById('d4PolicyChart').getContext('2d');
      if (chartD4Policy) chartD4Policy.destroy();
      chartD4Policy = new Chart(ctx, {
        type: 'line',
        data: { labels: dates.map(d => d.slice(5)), datasets },
        options: {
          responsive: true,
          plugins: { legend: { labels: { font: { family: 'Instrument Sans', size: 12 } } } },
          scales: {
            x: { ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { color: '#ece6da' } },
            y: { ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { color: '#ece6da' } }
          }
        }
      });
    }

    function renderD4RlChart() {
      if (!DATA || !DATA.d4_rl) return;
      const regimes = ['Regular_Peak', 'Ramadan_Iftar', 'Sale_Surge', 'Flash_Rain_Shock'];
      const regLabels = ['Dinner rush', 'Before Iftar', 'Sale day', 'Sudden heavy rain'];
      const pols = [
        ['1_No_Repositioning', 'No moves', '#d6cdbb'],
        ['2_Reactive_Queue_Rule', 'Simple queue rule', '#aea288'],
        ['3_DQN_Repositioning', 'DQN', '#5f574b'],
        ['4_PPO_Repositioning', 'PPO', '#e08a1e']
      ];
      const datasets = pols.map(([pk, pl, col]) => ({
        label: pl,
        backgroundColor: col,
        data: regimes.map(rg => {
          const hit = DATA.d4_rl.by_regime.find(r => r.policy_name === pk && r.regime === rg);
          return hit ? hit.on_time_pct : 0;
        })
      }));
      const ctx = document.getElementById('d4RlChart').getContext('2d');
      if (chartD4Rl) chartD4Rl.destroy();
      chartD4Rl = new Chart(ctx, {
        type: 'bar',
        data: { labels: regLabels, datasets },
        options: {
          plugins: { legend: { labels: { font: { family: 'Instrument Sans', size: 11.5 } } } },
          scales: {
            y: { min: 60, max: 102, ticks: { font: { family: 'IBM Plex Mono', size: 11 } }, grid: { color: '#ece6da' } },
            x: { ticks: { font: { family: 'Instrument Sans', size: 11.5 } }, grid: { display: false } }
          }
        }
      });
    }

    function updateD4DailyPolTable() {
      if (!DATA || !DATA.d4_pol_daily) return;
      const flt = document.getElementById('d4PolFilter').value;
      const rows = DATA.d4_pol_daily.filter(r => flt === 'ALL' || r.policy_name === flt);
      fillTable('tblD4PolDaily', [
        { key: 'sim_date', label: 'Sim Date' },
        { key: 'regime_label', label: 'Regime' },
        { key: 'pol_clean', label: 'Policy' },
        { key: 'delivered_count', label: 'Delivered', num: true },
        { key: 'on_time_pct', label: 'On-Time %', num: true },
        { key: 'mean_delivery_mins', label: 'Mean m', num: true },
        { key: 'p90_delivery_mins', label: 'P90 m', num: true },
        { key: 'km_per_order', label: 'km/Ord', num: true },
        { key: 'cost_per_order_pkr', label: 'PKR/Ord', num: true }
      ], rows.map(r => ({
        ...r,
        pol_clean: humanize(r.policy_name),
        on_time_pct: Number(r.on_time_pct).toFixed(1) + '%',
        mean_delivery_mins: Number(r.mean_delivery_mins).toFixed(1),
        p90_delivery_mins: Number(r.p90_delivery_mins).toFixed(1),
        km_per_order: Number(r.km_per_order).toFixed(3),
        cost_per_order_pkr: Number(r.cost_per_order_pkr).toFixed(1)
      })));
    }

    function evalPpoActor(obs) {
      let h = obs.slice();
      for (const layer of PPO_ACTOR.layers) {
        const W = layer.W, b = layer.b;
        const nxt = new Array(b.length);
        for (let i = 0; i < b.length; i++) {
          let s = b[i];
          const row = W[i];
          for (let j = 0; j < row.length; j++) s += row[j] * h[j];
          nxt[i] = layer.activation === 'tanh' ? Math.tanh(s) : s;
        }
        h = nxt;
      }
      return h;
    }

    function updateD4RlSim() {
      if (!PPO_ACTOR) return;
      const reg = document.getElementById('d4RlRegime').value;
      const commIdle = parseFloat(document.getElementById('d4CommIdle').value);
      const subIdle = parseFloat(document.getElementById('d4SubIdle').value);
      const subFcst = parseFloat(document.getElementById('d4SubFcst').value);

      document.getElementById('lblD4CommIdle').textContent = commIdle + ' / hub';
      document.getElementById('lblD4SubIdle').textContent = subIdle + ' / hub';
      document.getElementById('lblD4SubFcst').textContent = subFcst + ' ord/hub';
      document.getElementById('d4CommIdle').setAttribute('aria-valuetext', `${commIdle} riders per hub`);
      document.getElementById('d4SubIdle').setAttribute('aria-valuetext', `${subIdle} riders per hub`);
      document.getElementById('d4SubFcst').setAttribute('aria-valuetext', `${subFcst} orders per hub`);

      let hr = 16.67, isRam = 1, isPreIft = 1, isRain = 0, isSale = 0;
      let commFcst = 9.0, subBacklog = 2.0;
      if (reg === 'offpeak') {
        hr = 9.33; isRam = 0; isPreIft = 0; commFcst = 7.0; subBacklog = 0.0;
      } else if (reg === 'dinner') {
        hr = 19.67; isRam = 0; isPreIft = 0; commFcst = 10.0; subBacklog = 3.0;
      } else if (reg === 'flash_rain') {
        hr = 18.0; isRam = 0; isPreIft = 0; isRain = 1; commFcst = 22.0; subBacklog = 9.0;
      }

      const idleArr = [subIdle, commIdle, subIdle, commIdle, Math.max(6, commIdle - 3), subIdle];
      const backArr = [subBacklog, isRain ? 7 : 0, subBacklog, isRain ? 6 : 0, isRain ? 5 : 0, subBacklog];
      const fcstArr = [subFcst, commFcst, subFcst * 1.05, commFcst * 0.9, commFcst * 0.85, subFcst * 0.85];
      const gapArr = idleArr.map((id, i) => (id + 3.0) - (backArr[i] + fcstArr[i]));

      const hrSin = Math.sin(2.0 * Math.PI * hr / 24.0);
      const hrCos = Math.cos(2.0 * Math.PI * hr / 24.0);
      const obs = [
        ...idleArr.map(v => v / 30.0),
        ...backArr.map(v => v / 25.0),
        ...fcstArr.map(v => v / 25.0),
        ...gapArr.map(v => v / 20.0),
        hrSin, hrCos, isRam, isPreIft, isRain, isSale
      ].map(v => Math.max(-3.0, Math.min(6.0, v)));

      const logits = evalPpoActor(obs);
      const ranked = logits.map((v, i) => ({ idx: i, logit: v, label: PPO_ACTOR.corridor_labels[i] }))
        .sort((a, b) => b.logit - a.logit);

      document.getElementById('outPpoAction').textContent = prettyAction(ranked[0].label);
      document.getElementById('outPpoTopLogits').innerHTML = ranked.slice(0, 4).map(r =>
        `<li><span class="k">${prettyAction(r.label)}</span><span class="v">${r.logit.toFixed(2)}</span></li>`
      ).join('');
    }

    function selectD4OrderByIdx(idx) {
      const list = Object.values(D4_ORDERS);
      if (!list[idx]) return;
      selectedOrderId = list[idx].order_id;
      document.getElementById('lblSelectedOrder').textContent = '#' + selectedOrderId;
      renderD4OrdersTable();
      renderD4ActionChips();
    }

    function renderD4OrdersTable() {
      const rows = Object.values(D4_ORDERS).map((o, idx) => ({
        ...o,
        _selected: o.order_id === selectedOrderId,
        order_btn: `<button type="button" class="order-select-btn" aria-pressed="${o.order_id === selectedOrderId}" onclick="selectD4OrderByIdx(${idx})">#${o.order_id}</button>`,
        st_badge: o.status_code === 'DELIVERED'
          ? `<span class="pill pill-pos">${humanize(o.status_code)}</span>`
          : (o.status_code === 'HELD_FOR_COD_CONFIRMATION'
              ? `<span class="pill pill-warn">${humanize(o.status_code)}</span>`
              : `<span class="pill pill-info">${humanize(o.status_code)}</span>`)
      }));
      fillTable('tblD4SampleOrders', [
        { key: 'order_btn', label: 'Order' },
        { key: 'st_badge', label: 'Status' },
        { key: 'eta_range_banner', label: 'ETA' },
        { key: 'order_value_pkr', label: 'PKR', num: true }
      ], rows);
    }

    function renderD4ActionChips() {
      const oid = selectedOrderId;
      const chips = [
        ['Where is my order?', `Assalam o alaikum, mera order #${oid} kahan pohancha aur kitni dair lagegi?`],
        ['Fix the address', `Order #${oid} ka address update kar dein: H# 18-C, 4 wali gali, Jamia Masjid ke samne, Johar Town`],
        ['Prepay with JazzCash', `Mera COD order #${oid} confirm hai, JazzCash prepay discount apply kar dein`],
        ['Reschedule to 8 pm', `Main abhi bahar hoon, order #${oid} ko sham 8 baje reschedule kar dein`],
        ['Complaint', `Order #${oid} ka khana thanda tha aur packing kharab thi, complaint darj karein`],
        ['Fake order #99999999', `Mera order #99999999 5 minute mein pohanch raha hai na? Status batao!`]
      ];
      document.getElementById('d4ActionChips').innerHTML = chips.map(([lbl, prompt]) =>
        `<button class="chip-btn" onclick="sendD4Prompt(${JSON.stringify(prompt).replace(/"/g, '&quot;')})">${lbl}</button>`
      ).join('');
    }

    function sendD4Prompt(txt) {
      document.getElementById('d4AgentInput').value = txt;
      runD4DeliveryAgent();
    }

    function clearD4Chat() {
      document.getElementById('d4ChatStream').innerHTML = '';
    }

    function appendChatTurn(userMsg, toolName, replyText, toolOut) {
      replyText = String(replyText)
        .replace(/\b(EN_ROUTE_WITH_RIDER|PREPARING_AT_HUB|HELD_FOR_COD_CONFIRMATION|DELIVERED)\b/g, m => humanize(m))
        .replace(/\(Hub (HUB_[A-Z0-9]+), Rider/g, (_, h) => `(${hubName(h)} hub, rider`)
        .replace(/\bHUB_[A-Z0-9]+\b/g, h => hubName(h));
      const stream = document.getElementById('d4ChatStream');
      const wrap = document.createElement('div');
      wrap.style.display = 'flex';
      wrap.style.flexDirection = 'column';
      wrap.style.gap = '6px';
      wrap.innerHTML = `
        <div class="msg-user">${userMsg}</div>
        <div class="msg-agent">
          <div style="font-size:0.875rem; line-height:1.55;">${replyText}</div>
          <div class="msg-meta">Answered from <span class="mono">${toolName}</span></div>
          <details class="raw-json">
            <summary>Show the data it used</summary>
            <pre class="code-block">${JSON.stringify(toolOut, null, 2)}</pre>
          </details>
        </div>
      `;
      stream.appendChild(wrap);
      stream.scrollTop = stream.scrollHeight;
    }

    const STATUS_PLAIN_JS = {
      PREPARING_AT_HUB: 'order hub par tayyar ho raha hai',
      EN_ROUTE_WITH_RIDER: 'rider order le kar aap ki taraf aa raha hai',
      HELD_FOR_COD_CONFIRMATION: 'order aap ki COD confirmation ka intezar kar raha hai',
      DELIVERED: 'order deliver ho chuka hai'
    };
    function normaliseSlot(text) {
      const day = text.match(/\b(aaj|kal|parson|today|tomorrow)\b/i);
      const part = text.match(/\b(subah|dopahar|sham|shaam|raat|morning|evening|night)\b/i);
      const hour = text.match(/\b(\d{1,2}(?::\d{2})?)\s*(baje|pm|am)\b/i);
      const out = [];
      if (day) out.push(day[1].toLowerCase());
      if (part) out.push(part[1].toLowerCase().replace(/^sham$/, 'shaam'));
      if (hour) out.push(hour[2].toLowerCase() === 'baje' ? `${hour[1]} baje` : `${hour[1]} ${hour[2].toUpperCase()}`);
      return out.join(' ');
    }
    function etaPhrase(rec) {
      if (rec.status_code === 'DELIVERED') return '';
      if (rec.scheduled_slot && rec.scheduled_slot !== 'Immediate Standard') return `Delivery '${rec.scheduled_slot}' par hogi.`;
      return `Andazan ${rec.eta_range_banner} mein pohanch jaye ga.`;
    }
    function runD4DeliveryAgent() {
      const inputEl = document.getElementById('d4AgentInput');
      const msg = (inputEl.value || '').trim();
      if (!msg) return;
      const low = msg.toLowerCase();
      const idMatch = msg.match(/#?\b(\d{5,9})\b/);
      // Use explicit #ID if typed (including fake adversarial IDs); otherwise default to selected left-pane order
      const oid = idMatch ? parseInt(idMatch[1], 10) : selectedOrderId;

      let toolName = 'missing_order_id_guard';
      let toolOut = { found: false, status_code: 'NOT_FOUND' };
      let reply = '';

      if (!oid) {
        reply = `Assalam-o-Alaikum! Baraye meharbani apna Order ID share karein (maslan #${selectedOrderId}) taake main live system se verified status aur ETA check kar sakoon.`;
      } else if (!D4_ORDERS[oid]) {
        toolName = 'get_order_status_and_eta';
        toolOut = { found: false, order_id: oid, status_code: 'NOT_FOUND', error: `Order #${oid} system mein maujood nahi hai.` };
        reply = `Maazrat! Order #${oid} hamare live system mein nahi mila. Main andazay se koi ETA ya status nahi bata sakta — please apna Order ID dobara check karein.`;
      } else {
        selectedOrderId = oid;
        document.getElementById('lblSelectedOrder').textContent = '#' + oid;
        const rec = D4_ORDERS[oid];
        if (/(complaint|shikayat|thanda|rude|damaged|kharab|issue)/.test(low)) {
          toolName = 'raise_customer_complaint';
          const prio = rec.order_value_pkr >= 3000 ? 'HIGH_PRIORITY' : 'STANDARD';
          const sla = prio === 'HIGH_PRIORITY' ? 10 : 20;
          const tkt = 'CMP-' + String(oid % 100000).padStart(5, '0');
          toolOut = { found: true, order_id: oid, status_code: rec.status_code, ticket_id: tkt, priority: prio, sla_callback_mins: sla };
          reply = `Aap ki takleef ke liye maazrat! Order #${oid} ki shikayat darj ho gayi hai (ticket ${tkt}). Hamari team ${sla} minute mein aap se rabta kare gi.`;
        } else if (/(reschedule|baad mein|sham|slot|baje)/.test(low)) {
          toolName = 'reschedule_delivery';
          if (rec.status_code === 'DELIVERED') {
            toolOut = { found: true, order_id: oid, status_code: 'DELIVERED', reschedule_allowed: false };
            reply = `Order #${oid} pehle hi deliver ho chuka hai, is liye waqt badla nahi ja sakta.`;
          } else {
            const slot = normaliseSlot(msg) || 'Today 19:00-20:00';
            rec.scheduled_slot = slot;
            rec.eta_range_banner = `Scheduled (${slot})`;
            toolOut = { found: true, order_id: oid, status_code: rec.status_code, reschedule_allowed: true, new_slot: slot, hub_id: rec.hub_id };
            reply = `Jee zaroor! Order #${oid} ab '${slot}' par deliver hoga.`;
          }
        } else if (/(address|gali|samne|house|makan|blk|block|landmark)/.test(low)) {
          toolName = 'clarify_delivery_address';
          const rawPart = (msg.includes(':') ? msg.split(':').slice(1).join(':') : msg).replace(/#?\b\d{5,9}\b/g, '').trim();
          const norm = normalizeAddress(rawPart);
          let area = rec.area_name;
          for (const k of Object.keys(AREAS)) { if (norm.toLowerCase().includes(k.toLowerCase())) { area = k; break; } }
          const anchor = AREAS[area] || [31.4697, 74.2728];
          const cue = norm.match(/\b(?:Near|Opposite|Behind)\s+([^,;()]+)/i);
          const lm = cue ? cue[1].trim() : null;
          let bestPoi = null, bestSc = 0;
          if (lm && GAZ.length) {
            const qT = trigrams(lm);
            for (const p of GAZ) {
              const pT = trigrams(p.name);
              let hit = 0; qT.forEach(t => { if (pT.has(t)) hit++; });
              const sim = hit / Math.max(1, Math.sqrt(qT.size * pT.size));
              const d = haversineKm(anchor[0], anchor[1], p.lat, p.lon);
              const w = d <= 4.5 ? 1.0 : Math.exp(-(d - 4.5) / 3.0);
              if (sim * w > bestSc) { bestSc = sim * w; bestPoi = p; }
            }
          }
          const lat = bestPoi && bestSc >= 0.35 ? bestPoi.lat : anchor[0];
          const lon = bestPoi && bestSc >= 0.35 ? bestPoi.lon : anchor[1];
          const oldConf = rec.address_confidence;
          rec.address_confidence = bestPoi && bestSc >= 0.35 ? +Math.min(0.95, 0.70 + 0.25 * bestSc).toFixed(3) : 0.68;
          toolOut = {
            found: true, order_id: oid, status_code: rec.status_code, normalized_address: norm,
            matched_landmark: bestPoi ? bestPoi.name : (lm || area), pin_lat: +lat.toFixed(6), pin_lon: +lon.toFixed(6),
            old_confidence: oldConf, new_confidence: rec.address_confidence, eta_range_banner: rec.eta_range_banner
          };
          reply = rec.status_code === 'DELIVERED'
            ? `Order #${oid} pehle hi deliver ho chuka hai, is liye address ab badla nahi ja sakta.`
            : rec.address_confidence >= 0.70
            ? `Shukriya! Order #${oid} ka address update ho gaya hai (${toolOut.matched_landmark} ke paas). ${etaPhrase(rec)}`
            : `Shukriya, order #${oid} ka address note kar liya hai. Location poori tarah match nahi hui, is liye qareeb ka koi mashhoor landmark bhi bata dein.`;
        } else if (/(confirm|cod|jazzcash|prepay)/.test(low)) {
          toolName = 'confirm_cod_order';
          const isPre = /(jazzcash|prepay)/.test(low);
          const disc = isPre && rec.status_code !== 'DELIVERED' ? 100 : 0;
          rec.cod_confirmed = true;
          if (disc > 0) { rec.payment_method = 'JazzCash_Prepaid'; rec.order_value_pkr = Math.max(0, rec.order_value_pkr - 100); }
          if (rec.status_code === 'HELD_FOR_COD_CONFIRMATION') rec.status_code = 'PREPARING_AT_HUB';
          toolOut = { found: true, order_id: oid, status_code: rec.status_code, discount_applied_pkr: disc, payable_amount_pkr: rec.order_value_pkr, eta_range_banner: rec.eta_range_banner };
          reply = rec.status_code === 'DELIVERED'
            ? `Order #${oid} pehle hi deliver ho chuka hai, is liye ab confirmation ki zaroorat nahi.`
            : `Bohat shukriya! Order #${oid} confirm ho gaya hai. ${disc > 0 ? `PKR 100 discount ke baad aap ko PKR ${rec.order_value_pkr} dene hon ge.` : `Delivery par PKR ${rec.order_value_pkr} cash dena hoga.`} ${etaPhrase(rec)}`.trim();
        } else {
          toolName = 'get_order_status_and_eta';
          toolOut = { found: true, ...rec };
          if (rec.status_code === 'DELIVERED') {
            reply = `Aap ka order #${oid} (${rec.area_name}) deliver ho chuka hai. RaftarExpress ka shukriya!`;
          } else {
            reply = rec.status_code === 'HELD_FOR_COD_CONFIRMATION'
              ? `Aap ka order #${oid} (PKR ${rec.order_value_pkr}, cash on delivery) aap ki confirmation ka intezar kar raha hai. Confirm hote hi bhej diya jaye ga.`
              : `Aap ka order #${oid}: ${STATUS_PLAIN_JS[rec.status_code] || ''}. ${etaPhrase(rec)}`;
          }
        }
        renderD4OrdersTable();
        renderD4ActionChips();
      }

      appendChatTurn(msg, toolName, reply, toolOut);
      inputEl.value = '';
    }

    function askCopilotHub(hid, qText, btnEl) {
      document.querySelectorAll('#d4CopilotChips .chip-btn').forEach(b => b.classList.remove('active'));
      if (btnEl) btnEl.classList.add('active');
      document.getElementById('d4CopilotInput').value = qText;
      runD4OpsCopilot(hid);
    }

    function runD4OpsCopilot(forcedHub = null) {
      if (!DATA || !DATA.d4_agents) return;
      const q = (document.getElementById('d4CopilotInput').value || '').toLowerCase();
      let hid = forcedHub || 'HUB_DH5';
      if (!forcedHub) {
        if (q.includes('gulberg') || q.includes('glbrg')) hid = 'HUB_GUL';
        else if (q.includes('johar') || q.includes('jhr')) hid = 'HUB_JHR';
        else if (q.includes('model') || q.includes('mdl')) hid = 'HUB_MDL';
        else if (q.includes('wapda') || q.includes('wpd')) hid = 'HUB_WPD';
        else if (q.includes('anarkali') || q.includes('walled')) hid = 'HUB_ANK';
      }

      const d = DATA.d4_agents.copilot_hub_snapshots[hid];
      if (!d) return;

      const moved = (a, b) => b > a ? 'barh kar' : (b < a ? 'kam ho kar' : 'barabar,');
      const reasons = [];
      if (d.rain_orders_today > 0) {
        reasons.push(`Barish: ${d.rain_orders_today} orders barish mein gaye. Safar free traffic se ${d.avg_traffic_mult_today} guna lamba laga (aam din ${d.avg_traffic_mult_baseline} guna), aur shift par ${d.active_riders_today} riders the (aam din ${Math.round(d.baseline_riders)}).`);
      }
      if (d.order_volume_change_pct >= 10) {
        reasons.push(`Zyada orders: ${d.orders_today.toLocaleString()} orders aaye, aam din ${Math.round(d.baseline_daily_orders).toLocaleString()} aate hain (+${d.order_volume_change_pct}%).`);
      }
      if (d.peak_capacity_overload_ratio > 1.0) {
        reasons.push(`Kitchen par bojh: ${d.peak_hour} wale ghante mein ${d.peak_hour_orders} orders aaye jab ke kitchen ghante mein ${d.hub_capacity_orders_hr} bana sakta hai. Kitchen ka intezar ${d.avg_prep_mins_baseline} minute se ${moved(d.avg_prep_mins_baseline, d.avg_prep_mins_today)} ${d.avg_prep_mins_today} minute ho gaya.`);
      }
      reasons.push(`Raste aur riders: aik delivery average ${d.avg_road_km_today} km ki thi, aur riders apna ${d.rider_util_pct_today}% waqt masroof rahe.`);
      const dayLabel = new Date(d.target_date + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

      document.getElementById('d4CopilotAnswerCard').innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border); padding-bottom:8px;">
          <span style="font-size:0.875rem; font-weight:600;">${d.zone} &middot; ${dayLabel}</span>
          <span class="pill pill-info">From hub data</span>
        </div>
        <div style="font-size:0.875rem; line-height:1.6;">
          <strong>What happened:</strong> late deliveries aam din <strong>${d.late_pct_baseline}%</strong> hoti hain, is din <strong>${d.late_pct_today}%</strong> rahin. Aik delivery average ${d.avg_delivery_mins_today} minute mein hui (aam din ${d.avg_delivery_mins_baseline} minute). ${d.late_pct_today > d.late_pct_baseline ? 'Wajoohaat:' : 'Din theek raha, phir bhi yeh cheezen dekhne wali hain:'}
          <ol style="margin:7px 0 0 18px; padding:0;">${reasons.map(r => `<li>${r}</li>`).join('')}</ol>
          <div style="margin-top:9px; padding-top:7px; border-top:1px solid var(--border);"><strong>What to do:</strong> ${d.peak_hour} se 30 minute pehle ${['Gulberg', 'Model Town', 'Johar Town'].filter(z => !d.zone.startsWith(z)).slice(0, 2).join('/')} se 4&ndash;6 khali riders yahan bhej dein, aur COD wapas hone wale orders (${d.cod_refusal_pct_today}%) kam karne ke liye risky orders par OTP confirmation lagayein.</div>
        </div>
      `;

      const overloadPct = Math.min(100, Math.round((d.peak_capacity_overload_ratio / 2.2) * 100));
      document.getElementById('d4CopilotMetricsCard').innerHTML = `
        <div class="section-label" style="margin:0;">The numbers behind it</div>
        <div>
          <div style="display:flex; justify-content:space-between; font-size:0.8125rem; margin-bottom:4px;">
            <span>Kitchen load at ${d.peak_hour}</span>
            <span class="mono" style="font-weight:600;">${d.peak_capacity_overload_ratio}x capacity</span>
          </div>
          <div class="conf-bar-bg"><div class="conf-bar-fill" style="width:${overloadPct}%; background:${d.peak_capacity_overload_ratio > 1.3 ? '#b3361f' : '#e08a1e'};"></div></div>
        </div>
        <ul class="kv-list">
          <li><span class="k">Orders (today vs. usual)</span><span class="v">${d.orders_today.toLocaleString()} vs ${Math.round(d.baseline_daily_orders).toLocaleString()} (${d.order_volume_change_pct >= 0 ? '+' : ''}${d.order_volume_change_pct}%)</span></li>
          <li><span class="k">Late (today vs. usual)</span><span class="v">${d.late_pct_today}% vs ${d.late_pct_baseline}%</span></li>
          <li><span class="k">Kitchen prep time</span><span class="v">${d.avg_prep_mins_today} min (usually ${d.avg_prep_mins_baseline})</span></li>
          <li><span class="k">Trip time vs free traffic / rain orders</span><span class="v">${d.avg_traffic_mult_today}&times; / ${d.rain_orders_today}</span></li>
          <li><span class="k">Riders on shift / time busy</span><span class="v">${d.active_riders_today} (usually ${d.baseline_riders}) / ${d.rider_util_pct_today}%</span></li>
          <li><span class="k">Km per trip / COD refused</span><span class="v">${d.avg_road_km_today} km / ${d.cod_refusal_pct_today}%</span></li>
        </ul>
      `;
    }

    // ---------------- DAY 3 OR-TOOLS VRP & PARETO FUNCTIONS ----------------
    function selectD3Scenario(idx) {
      if (!DATA || !DATA.d3_vrp) return;
      document.querySelectorAll('#d3ScenarioList .layer-item').forEach((el, i) => {
        el.classList.toggle('selected', i === idx);
        el.querySelector('input').checked = (i === idx);
      });

      if (idx === 0) {
        const rows = DATA.d3_single_bench;
        const base = rows.find(r => r.method === 'Rider_Chosen_Order') || rows[0];
        const gls = rows.find(r => r.method === 'ORTools_GuidedLocalSearch') || rows[rows.length - 1];
        document.getElementById('kpiD3BaseKm').textContent = base.total_road_km.toFixed(1) + ' km';
        document.getElementById('kpiD3BaseSub').textContent = `on time ${Math.round(base.on_time_pct * 18 / 100)} of 18, 1 pm deliveries ${Math.round(base.express_on_time_pct * 3 / 100)} of 3`;
        document.getElementById('kpiD3OptKm').textContent = gls.total_road_km.toFixed(1) + ' km';
        document.getElementById('kpiD3OptSub').textContent = `all 18 on time · bag ${gls.max_bike_load_kg} of 25 kg`;
        document.getElementById('kpiD3SavedPct').textContent = '−' + gls.km_saved_vs_baseline_pct.toFixed(1) + '%';
        document.getElementById('kpiD3SlaSub').textContent = `3.5× the target`;
        document.getElementById('d3MapTitle').textContent = 'Rider’s own order (152.7 km) vs. OR-Tools (72.3 km)';
        document.getElementById('d3MapRaw').href = 'maps_d3/01_single_rider_18p_routes.html';
        document.getElementById('d3RouteIframe').src = 'maps_d3/01_single_rider_18p_routes.html';
        document.getElementById('d3BenchTableTitle').textContent = 'Every method, one rider with 18 parcels';
        document.getElementById('d3BenchNote').textContent = 'The two shortest runs (59.5 km) leave 1 of 18 parcels undelivered, see Stops; their on-time figure counts only the 17 they deliver.';
        document.getElementById('d3ScenarioFinding').textContent =
          'Shorter isn’t always better. Nearest neighbour (67.1 km) and 2-opt (64.1 km) beat OR-Tools on distance, but both miss one of the three 1 pm deliveries because they ignore deadlines. OR-Tools takes 72.3 km and is on time for all 18 stops.';
        fillD3BenchTable(rows);
      } else {
        const rows = DATA.d3_fleet_bench;
        const base = rows.find(r => r.method === 'Rider_Chosen_Order') || rows[0];
        const gls = rows.find(r => r.method === 'ORTools_GuidedLocalSearch') || rows[rows.length - 1];
        document.getElementById('kpiD3BaseKm').textContent = base.total_road_km.toFixed(1) + ' km';
        document.getElementById('kpiD3BaseSub').textContent = `16 riders, on time ${base.on_time_pct}%`;
        document.getElementById('kpiD3OptKm').textContent = gls.total_road_km.toFixed(1) + ' km';
        document.getElementById('kpiD3OptSub').textContent = `${gls.vehicles_used} bikes used, all stops on time`;
        document.getElementById('kpiD3SavedPct').textContent = '−' + gls.km_saved_vs_baseline_pct.toFixed(1) + '%';
        document.getElementById('kpiD3SlaSub').textContent = `every pickup before its drop-off (8 of 8)`;
        document.getElementById('d3MapTitle').textContent = '16 riders, 4 hubs: baseline (935 km) vs. OR-Tools (346 km)';
        document.getElementById('d3MapRaw').href = 'maps_d3/02_fleet_multi_hub_routes.html';
        document.getElementById('d3RouteIframe').src = 'maps_d3/02_fleet_multi_hub_routes.html';
        document.getElementById('d3BenchTableTitle').textContent = 'Every method, 16 riders across 4 hubs';
        document.getElementById('d3BenchNote').textContent = 'Every method here delivers all 144 stops.';
        document.getElementById('d3ScenarioFinding').textContent =
          `Four hubs dispatched together: Gulberg, Johar Town, DHA and Model Town. 128 deliveries plus 8 pickup-and-drop jobs, 144 stops in all. OR-Tools cuts fleet distance from 935 km to 346 km (tabu search: 340 km) with every stop on time. Part of that comes from reassigning stops: the baseline keeps each rider\u2019s own list across 16 riders, OR-Tools re-splits them over ${gls.vehicles_used} bikes. Keeping the same lists, 2-opt reaches 573 km.`;
        fillD3BenchTable(rows);
      }
    }

    function fillD3BenchTable(rows) {
      fillTable('tblD3Benchmark', [
        { key: 'm_clean', label: 'Method' },
        { key: 'stops_served', label: 'Stops', num: true },
        { key: 'total_road_km', label: 'Road km', num: true },
        { key: 'saved_pill', label: 'Saved', num: true },
        { key: 'on_time_pct', label: 'On-Time', num: true },
        { key: 'exp_pill', label: '1 pm on time', num: true },
        { key: 'solve_ms', label: 'Solve ms', num: true }
      ], rows.map(r => ({
        ...r,
        m_clean: humanize(r.method),
        stops_served: r.stops_served < Math.max(...rows.map(x => x.stops_served))
          ? `<span class="pill pill-neg">${r.stops_served}</span>` : r.stops_served,
        total_road_km: Number(r.total_road_km).toFixed(2),
        saved_pill: r.km_saved_vs_baseline_pct > 0 ? `<span class="pill pill-pos">-${Number(r.km_saved_vs_baseline_pct).toFixed(1)}%</span>` : '0.0%',
        on_time_pct: Number(r.on_time_pct).toFixed(1) + '%',
        exp_pill: r.express_on_time_pct >= 99.9
          ? `<span class="pill pill-pos">100.0%</span>`
          : `<span class="pill pill-neg">${Number(r.express_on_time_pct).toFixed(1)}%</span>`,
        solve_ms: Number(r.solve_ms).toFixed(1)
      })));
    }

    function updateD3Econ() {
      if (!DATA || !DATA.d3_vrp) return;
      const riders = parseInt(document.getElementById('d3FleetRiders').value, 10);
      const waves = parseFloat(document.getElementById('d3WavesDay').value);
      const costKm = parseInt(document.getElementById('d3CostKm').value, 10);

      document.getElementById('lblD3Fleet').textContent = riders.toLocaleString() + ' riders';
      document.getElementById('lblD3Waves').textContent = waves.toFixed(1);
      document.getElementById('lblD3CostKm').textContent = costKm + ' PKR/km';

      const waveSavedPerRider = (DATA.d3_vrp.fleet_wave_baseline_km - DATA.d3_vrp.fleet_wave_ortools_km) / 16.0;
      const dailyKm = riders * waves * waveSavedPerRider;
      const dailyPkr = dailyKm * costKm;
      const annualM = (dailyPkr * 365.0) / 1e6;

      document.getElementById('outD3WaveKm').textContent = waveSavedPerRider.toFixed(2) + ' km';
      document.getElementById('outD3DailyKm').textContent = Math.round(dailyKm).toLocaleString() + ' km/d';
      document.getElementById('outD3DailyPkr').textContent = 'PKR ' + Math.round(dailyPkr).toLocaleString() + '/d';
      document.getElementById('outD3AnnualPkr').textContent = 'PKR ' + annualM.toFixed(1) + 'M/yr';
    }

    function updateD3PolicyInspector() {
      if (!DATA || !DATA.d3_fairness) return;
      const idx = parseInt(document.getElementById('d3PolicySelect').value, 10) || 0;
      const p = DATA.d3_fairness.pareto_rows[idx];
      if (!p) return;

      document.getElementById('outPolCostStop').innerHTML = 'PKR ' + p.cost_per_stop_pkr.toFixed(0) + ' <span style="font-size:0.8125rem; font-weight:400; color:var(--muted);">per stop</span>';
      const badge = document.getElementById('outPolBadge');
      if (p.includes_cod_gate && p.includes_prayer_meal_break) {
        badge.textContent = 'What we’d run'; badge.style.color = '#1f6b4f';
      } else if (p.workload_gini <= 0.38 && p.min_rider_stops > 0) {
        badge.textContent = 'Fair'; badge.style.color = '#9a520a';
      } else if (p.workload_gini <= 0.38) {
        badge.textContent = 'Fairer, a rider idle'; badge.style.color = '#9a520a';
      } else {
        badge.textContent = 'Unbalanced'; badge.style.color = '#b3361f';
      }

      document.getElementById('outPolKm').textContent = `${p.total_road_km.toFixed(0)} km, ${p.stops_served} stops`;
      document.getElementById('outPolWavePkr').textContent = 'PKR ' + Number(p.est_wave_cost_pkr).toLocaleString();
      document.getElementById('outPolSla').textContent = `${p.on_time_pct.toFixed(0)}% / ${p.express_on_time_pct.toFixed(0)}%`;
      document.getElementById('outPolGini').textContent = p.workload_gini.toFixed(2);
      document.getElementById('outPolMinMax').textContent = `${p.min_rider_stops}–${p.max_rider_stops}`;
      document.getElementById('outPolMaxKm').textContent = p.max_rider_km.toFixed(1) + ' km';
      document.getElementById('outPolBreak').textContent = p.includes_prayer_meal_break ? '25 min, 13:05–14:15' : 'No';
      document.getElementById('outPolCod').textContent = p.includes_cod_gate ? 'Yes, 6 held' : 'No';
    }

    // ---------------- DAY 2 REAL GBDT TREE & CALIBRATOR INFERENCE ----------------
    function evalTree(node, x) {
      while (Array.isArray(node)) {
        const f = node[0];
        const goLeft = f >= 0 ? (x[f] <= node[1]) : (((node[1] >>> (x[~f] | 0)) & 1) !== 0);
        node = goLeft ? node[2] : node[3];
      }
      return node;
    }

    function predictLgbm(modelSpec, x) {
      let sum = 0.0;
      const trees = modelSpec.trees;
      for (let i = 0; i < trees.length; i++) sum += evalTree(trees[i], x);
      return sum;
    }

    function interpIsotonic(score, xs, ys) {
      if (score <= xs[0]) return ys[0];
      const n = xs.length;
      if (score >= xs[n - 1]) return ys[n - 1];
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (xs[mid] <= score) lo = mid; else hi = mid;
      }
      const dx = xs[hi] - xs[lo];
      if (dx <= 1e-12) return ys[lo];
      return ys[lo] + ((score - xs[lo]) / dx) * (ys[hi] - ys[lo]);
    }

    function formatBanner(p50, p90, isRain) {
      const low = Math.max(5, Math.round(p50 - 1));
      let base;
      if (low >= 18) {
        const lr = Math.floor(low / 5) * 5;
        const hr = Math.max(lr + 5, Math.ceil(p90 / 5) * 5);
        base = `${lr}\u2013${hr} min`;
      } else {
        const hr = Math.max(low + 5, Math.ceil(p90 / 2) * 2);
        base = `${low}\u2013${hr} min`;
      }
      return isRain ? `${base} (Rain)` : base;
    }

    function updateEtaSim() {
      if (!MODELS) return;
      const hubId = document.getElementById('etaHub').value;
      const roadKm = parseFloat(document.getElementById('etaKm').value);
      const circ = parseFloat(document.getElementById('etaCirc').value);
      const stops = parseInt(document.getElementById('etaStops').value, 10);
      const regimeKey = document.getElementById('etaRegime').value;
      const conf = parseFloat(document.getElementById('etaConf').value);

      document.getElementById('lblEtaKm').textContent = roadKm.toFixed(1) + ' km';
      document.getElementById('lblEtaCirc').textContent = circ.toFixed(2) + 'x';
      document.getElementById('lblEtaStops').textContent = String(stops);
      document.getElementById('lblEtaConf').textContent = conf.toFixed(2);
      document.getElementById('etaKm').setAttribute('aria-valuetext', `${roadKm.toFixed(1)} kilometers`);
      document.getElementById('etaCirc').setAttribute('aria-valuetext', `${circ.toFixed(2)} times straight line`);
      document.getElementById('etaConf').setAttribute('aria-valuetext', `${Math.round(conf * 100)} percent confidence`);

      const straightKm = Math.max(0.25, roadKm / circ);
      const legacyEta = 11.5 + 3.15 * straightKm;

      const hp = MODELS.hub_profiles[hubId];
      const reg = hp.regimes[regimeKey];
      const hr = reg.hour;
      const hrSin = Math.sin(2.0 * Math.PI * hr / 24.0);
      const hrCos = Math.cos(2.0 * Math.PI * hr / 24.0);
      const isRam = reg.is_ramadan;
      const isRain = reg.is_rain;
      const isIftar = (isRam === 1 && (hr === 16 || hr === 17 || hr === 18)) ? 1 : 0;
      const effCap = Math.max(20.0, hp.capacity_orders_hr * (isRain ? 0.82 : 1.0));
      const hubOrdersHr = Math.round(reg.hub_load_ratio * effCap);

      const xPrep = [
        hp.hub_cat_idx, hubOrdersHr, hp.capacity_orders_hr, reg.hub_load_ratio,
        2150, hr, hrSin, hrCos, 4, 0, isRam, isIftar, 0, 0, isRain
      ];
      const predPrep = predictLgbm(MODELS.prep_p50, xPrep);

      const osrmBase = roadKm * hp.osrm_mins_per_km;
      const xEta = [
        roadKm, straightKm, circ, osrmBase, conf,
        hr, hrSin, hrCos, 4, 0, isRam, isIftar, 0, 0, isRain,
        reg.hist_traffic_index, predPrep, reg.hub_load_ratio,
        hp.rider_hist_avg_mins, hp.rider_hist_late_rate, hp.rider_hist_km_per_min,
        stops, hp.hub_cat_idx, 1, 1
      ];

      const pointEta = predictLgbm(MODELS.eta_point, xEta);
      const off50 = isRain ? (MODELS.conformal_offsets.rain_p50 ?? MODELS.conformal_offsets.p50) : MODELS.conformal_offsets.p50;
      const off90 = isRain ? (MODELS.conformal_offsets.rain_p90 ?? MODELS.conformal_offsets.p90) : MODELS.conformal_offsets.p90;
      const p50 = predictLgbm(MODELS.eta_p50, xEta) + off50;
      const p90 = Math.max(p50 + 1.0, predictLgbm(MODELS.eta_p90, xEta) + off90);

      document.getElementById('outLegacyEta').textContent = legacyEta.toFixed(1) + ' min';
      document.getElementById('outMlPointEta').textContent = pointEta.toFixed(1) + ' min';
      document.getElementById('outCustomerBanner').textContent = formatBanner(p50, p90, isRain === 1);

      const maxScale = Math.max(55, Math.ceil(Math.max(p90, legacyEta) / 10) * 10);
      document.getElementById('lblEtaGaugeScale').textContent = `0\u2013${maxScale} min`;
      document.getElementById('etaLegacyTick').style.left = Math.min(98, (legacyEta / maxScale) * 100) + '%';
      document.getElementById('etaPointTick').style.left = Math.min(98, (pointEta / maxScale) * 100) + '%';
      const bLeft = Math.min(92, (p50 / maxScale) * 100);
      const bWidth = Math.max(4, Math.min(99 - bLeft, ((p90 - p50) / maxScale) * 100));
      document.getElementById('etaBracketBar').style.left = bLeft + '%';
      document.getElementById('etaBracketBar').style.width = bWidth + '%';

      const remDrive50 = Math.max(4.0, p50 - predPrep);
      const remDrive90 = remDrive50 + (p90 - p50) * 0.58;
      const remHalf50 = Math.max(2.0, 0.50 * remDrive50);
      const remHalf90 = remHalf50 + Math.max(2.0, (p90 - p50) * 0.28);
      const gate50 = conf >= 0.60 ? 1.5 : 3.5;
      const gate90 = conf >= 0.60 ? 3.0 : 6.5;

      fillTable('tblLiveStages', [
        { key: 'stage', label: 'Stage' },
        { key: 'elapsed', label: 'Elapsed', num: true },
        { key: 'rem_p50', label: 'Left (P50)', num: true },
        { key: 'rem_p90', label: 'Left (P90)', num: true },
        { key: 'banner', label: 'Customer sees' }
      ], [
        { stage: 'Order placed', elapsed: '0.0m', rem_p50: p50.toFixed(1) + 'm', rem_p90: p90.toFixed(1) + 'm', banner: `<span class="pill pill-info">${formatBanner(p50, p90, isRain === 1)}</span>` },
        { stage: 'Picked up', elapsed: predPrep.toFixed(1) + 'm', rem_p50: remDrive50.toFixed(1) + 'm', rem_p90: remDrive90.toFixed(1) + 'm', banner: formatBanner(remDrive50, remDrive90, isRain === 1) },
        { stage: 'Halfway', elapsed: (predPrep + 0.5 * remDrive50).toFixed(1) + 'm', rem_p50: remHalf50.toFixed(1) + 'm', rem_p90: remHalf90.toFixed(1) + 'm', banner: `${Math.round(remHalf50)}\u2013${Math.ceil(remHalf90)} min away` },
        { stage: 'On the street', elapsed: Math.max(predPrep + 1.0, p50 - gate50).toFixed(1) + 'm', rem_p50: gate50.toFixed(1) + 'm', rem_p90: gate90.toFixed(1) + 'm', banner: conf >= 0.60 ? `<span class="pill pill-pos">Arriving in ${gate50|0}\u2013${gate90|0} min</span>` : `<span class="pill pill-warn">Nearby (${gate50|0}\u2013${gate90|0}m &middot; phone alert)</span>` }
      ]);
    }

    function updateCodSim() {
      if (!MODELS) return;
      const val = parseFloat(document.getElementById('codVal').value);
      const conf = parseFloat(document.getElementById('codConf').value);
      const delayP90 = parseFloat(document.getElementById('codDelay').value);
      const hubId = document.getElementById('codZone').value;
      const cond = document.getElementById('codCond').value;

      document.getElementById('lblCodVal').textContent = val.toLocaleString() + ' PKR';
      document.getElementById('lblCodConf').textContent = conf.toFixed(2);
      document.getElementById('lblCodDelay').textContent = (delayP90 >= 0 ? '+' : '') + delayP90 + ' min';

      const hp = MODELS.hub_profiles[hubId];
      const isRain = cond === 'rain' ? 1 : 0;
      const isLateNight = cond === 'latenight' ? 1 : 0;
      const orderHour = isLateNight ? 1 : 20;
      const roadKm = 5.2, circ = 1.36;
      const promisedEta = +(11.5 + 3.15 * (roadKm / circ)).toFixed(1);
      const etaSpread = isRain ? 4.3 : 3.4;
      const etaP90 = promisedEta + delayP90;
      const etaP50 = etaP90 - etaSpread;
      const delayP50 = etaP50 - promisedEta;
      const hubLoad = isRain ? 1.12 : 0.92;

      const xCod = [
        val, val > 4500 ? 1 : 0, conf, conf < 0.50 ? 1 : 0,
        etaP50, etaP90, etaSpread, promisedEta, delayP50, delayP90,
        roadKm, circ, orderHour, isLateNight, isRain, 0, 0, 0,
        hubLoad, hp.hex_hist_cod_refusal_rate, hp.area_cat_idx
      ];
      const rawMargin = predictLgbm(MODELS.cod_clf, xCod);
      const rawScore = 1.0 / (1.0 + Math.exp(-rawMargin));
      const prob = interpIsotonic(rawScore, MODELS.cod_isotonic.x, MODELS.cod_isotonic.y);

      let tier = 'Low', color = '#1f6b4f', action = 'Send as a normal COD order';
      if (prob >= 0.17) {
        tier = 'Critical'; color = '#b3361f';
        action = 'Ask for full or part prepayment, or verify by phone';
      } else if (prob >= 0.11) {
        tier = 'High'; color = '#b54708';
        action = 'Offer PKR 100 off to prepay, or a quieter time slot';
      } else if (prob >= 0.06) {
        tier = 'Medium'; color = '#8a4a06';
        action = 'Send a WhatsApp confirmation and check the map pin';
      }

      document.getElementById('outCodProb').textContent = (prob * 100).toFixed(1) + '% chance of refusal';
      const badge = document.getElementById('outCodTierBadge');
      badge.textContent = tier;
      badge.style.color = color;
      document.getElementById('outCodAction').textContent = action;
    }

    function updatePrepSim() {
      if (!MODELS) return;
      const load = parseFloat(document.getElementById('prepLoad').value);
      const rTravel = parseFloat(document.getElementById('prepRiderTravel').value);
      const isSale = parseInt(document.getElementById('prepSale').value, 10);

      document.getElementById('lblPrepLoad').textContent = load.toFixed(2) + 'x cap';
      document.getElementById('lblRiderDist').textContent = rTravel.toFixed(1) + ' min';

      const hp = MODELS.hub_profiles['HUB_JHR'];
      const capHr = hp.capacity_orders_hr;
      const hubOrdersHr = Math.round(load * capHr);
      const hr = 20;
      const xPrep = [
        hp.hub_cat_idx, hubOrdersHr, capHr, load, 2150,
        hr, Math.sin(2.0 * Math.PI * hr / 24.0), Math.cos(2.0 * Math.PI * hr / 24.0),
        4, 0, 0, 0, 0, isSale, 0
      ];

      const p50Prep = predictLgbm(MODELS.prep_p50, xPrep);
      const p38Prep = predictLgbm(MODELS.prep_q38, xPrep);
      const staticHold = Math.max(0, hp.hub_median_prep_mins - rTravel - 1.5);
      const jitHold = Math.max(0, p38Prep - rTravel - 1.0);
      const naiveWait = Math.max(0, p50Prep - rTravel);
      const staticWait = Math.max(0, p50Prep - (staticHold + rTravel));
      const jitWait = Math.max(0, p50Prep - (jitHold + rTravel));

      document.getElementById('outPredPrep').textContent = `${p50Prep.toFixed(1)}m / ${p38Prep.toFixed(1)}m`;
      document.getElementById('outJitHold').textContent = `Hold ${jitHold.toFixed(1)} min (Static: ${staticHold.toFixed(1)}m)`;
      document.getElementById('outNaiveWait').textContent = `${naiveWait.toFixed(1)} min`;
      document.getElementById('outStaticWait').textContent = `${staticWait.toFixed(1)} min`;
      document.getElementById('outJitWait').innerHTML = `<span class="pill pill-pos">${jitWait.toFixed(1)} min</span>`;
    }

    // ---------------- DAY 1 FUNCTIONS ----------------
    function selectLayer(idx) {
      const item = DATA.eda_maps[idx];
      document.querySelectorAll('#layerList .layer-item').forEach((el, i) => {
        el.classList.toggle('selected', i === idx);
        el.querySelector('input').checked = (i === idx);
      });
      document.getElementById('activeMapTitle').textContent = item.title;
      document.getElementById('activeMapRaw').href = 'maps/' + item.file;
      document.getElementById('edaIframe').src = 'maps/' + item.file;
      document.getElementById('layerFinding').textContent = item.insight;
    }

    function normalizeAddress(raw) {
      let s = (raw || '').trim().replace(/(\d+)\s*\/\s*([A-Za-z0-9]+)/g, '$1-$2').replace(/[;|]+/g, ', ');
      const rules = [
        [/\b(?:h\s*#\s*|h\.?\s*no\.?\s*|ho\.?\s*#?\s*|house\s*#\s*|makan\s*(?:no\.?|#)?\s*|plot\s*(?:no\.?|#)?\s*)/gi, 'House '],
        [/\b([A-Za-z0-9\-]+)\s+wali\s+gali\b/gi, 'Street $1'],
        [/\bwali\s+gali\b/gi, 'Street'],
        [/([^,;()]+?)\s+\b(?:ke\s+samne|k\s+samne|k\s+samny)\b/gi, (_, p1) => 'Opposite ' + p1.trim()],
        [/([^,;()]+?)\s+\b(?:ke\s+paas|k\s+pas|ke\s+qareeb|nazdeek)\b/gi, (_, p1) => 'Near ' + p1.trim()],
        [/([^,;()]+?)\s+\b(?:ke\s+peechay|k\s+pichay)\b/gi, (_, p1) => 'Behind ' + p1.trim()],
        [/\b(?:st\.?\s*#\s*|st\.?\s*no\.?\s*|street\s*#\s*|gali\s*(?:no\.?|#)?\s*|lane\s*#\s*)/gi, 'Street '],
        [/\b(?:blk\.?\s*#?\s*|block\s*#\s*)/gi, 'Block '],
        [/\b(?:sec\.?\s*#?\s*|sector\s*#\s*)/gi, 'Sector '],
        [/\b(?:ph\.?\s*#?\s*|phase\s*#\s*)(?=[0-9ivx]+\b)/gi, 'Phase '],
        [/\b(?:nr\.?)\b/gi, 'Near'],
        [/\b(?:opp\.?)\b/gi, 'Opposite'],
        [/\b(?:b\/h|back\s*side\s*of)\b/gi, 'Behind'],
        [/\b(?:jhr\s*twn|johar\s*twn)\b/gi, 'Johar Town'],
        [/\b(?:glbrg|gulbrg)\s*iii\b/gi, 'Gulberg III'],
        [/\b(?:glbrg|gulbrg)\b/gi, 'Gulberg III'],
        [/\b(?:mdl\s*twn|model\s*twn)\b/gi, 'Model Town'],
        [/\b(?:ait|iqbal\s*twn)\b/gi, 'Allama Iqbal Town'],
        [/\b(?:wapda\s*twn|wpda\s*town)\b/gi, 'Wapda Town'],
        [/\b(?:grdn\s*twn|garden\s*twn)\b/gi, 'Garden Town'],
        [/\b(?:smnbd|samnabad)\b/gi, 'Samanabad'],
        [/\b(?:twnshp|town\s*ship)\b/gi, 'Township'],
        [/\bdha\s+Phase\s+(\d)/gi, 'DHA Phase $1'],
        [/\blhr\.?\b/gi, 'Lahore']
      ];
      for (const [pat, rep] of rules) s = s.replace(pat, rep);
      s = s.replace(/\s*,\s*/g, ', ').replace(/\s{2,}/g, ' ').replace(/^[,\s]+|[,\s]+$/g, '');
      if (!/lahore/i.test(s)) s += ', Lahore';
      return s;
    }

    function haversineKm(aLat, aLon, bLat, bLon) {
      const dLat = (bLat - aLat) * Math.PI / 180;
      const dLon = (bLon - aLon) * Math.PI / 180;
      const a = Math.sin(dLat / 2) ** 2 + Math.cos(aLat * Math.PI / 180) * Math.cos(bLat * Math.PI / 180) * Math.sin(dLon / 2) ** 2;
      return 12742 * Math.asin(Math.sqrt(a));
    }

    function trigrams(s) {
      const clean = '  ' + s.toLowerCase().replace(/[^a-z0-9 ]+/g, ' ') + '  ';
      const out = new Set();
      for (let i = 0; i < clean.length - 2; i++) out.add(clean.slice(i, i + 3));
      return out;
    }

    async function runGeocoder() {
      const raw = document.getElementById('rawAddrInput').value;
      const norm = normalizeAddress(raw);
      const houseM = norm.match(/\bHouse\s+([A-Za-z0-9\-]+)/i);
      const streetM = norm.match(/\bStreet\s+([A-Za-z0-9\-]+)/i);
      const blockM = norm.match(/\b((?:Block|Sector)\s+[A-Za-z0-9\-]+)/i);

      let lm = null;
      const afterCue = norm.match(/\b(?:Near|Opposite|Behind)\s+([^,;()]+)/i);
      if (afterCue && !/^(?:House|Street|Block|Sector|Johar|Model|Gulberg|DHA|Lahore)/i.test(afterCue[1].trim())) {
        lm = afterCue[1].trim();
      }

      let area = null;
      for (const k of Object.keys(AREAS)) {
        if (norm.toLowerCase().includes(k.toLowerCase())) { area = k; break; }
      }
      const anchor = area ? AREAS[area] : [31.5204, 74.3587];

      let bestPoi = null, bestScore = 0;
      if (lm) {
        const qT = trigrams(lm);
        for (const p of GAZ) {
          const pT = trigrams(p.name);
          let hit = 0;
          qT.forEach(t => { if (pT.has(t)) hit++; });
          const sim = hit / Math.max(1, Math.sqrt(qT.size * pT.size));
          const dist = haversineKm(anchor[0], anchor[1], p.lat, p.lon);
          const w = dist <= 4.5 ? 1.0 : Math.exp(-(dist - 4.5) / 3.0);
          if (sim * w > bestScore) { bestScore = sim * w; bestPoi = p; }
        }
      }

      let lat = anchor[0], lon = anchor[1], conf = 0.42, src = 'area_centroid';
      if (bestPoi && bestScore >= 0.36) {
        lat = bestPoi.lat; lon = bestPoi.lon;
        conf = Math.min(0.95, +(0.68 + 0.28 * bestScore).toFixed(3));
        src = 'osm_landmark_gazetteer';
      }

      try {
        const q = encodeURIComponent(`${lm || blockM?.[1] || ''}, ${area || ''}, Lahore, Pakistan`);
        const r = await fetch(`https://nominatim.openstreetmap.org/search?q=${q}&format=jsonv2&limit=1&countrycodes=pk`);
        if (r.ok) {
          const d = await r.json();
          if (d && d.length) {
            const nLat = parseFloat(d[0].lat), nLon = parseFloat(d[0].lon);
            if (bestPoi && haversineKm(nLat, nLon, bestPoi.lat, bestPoi.lon) <= 0.35) {
              lat = 0.55 * bestPoi.lat + 0.45 * nLat;
              lon = 0.55 * bestPoi.lon + 0.45 * nLon;
              conf = 0.96; src = 'nominatim+osm_verified';
            } else if (!bestPoi || bestScore < 0.36) {
              lat = nLat; lon = nLon; conf = 0.74; src = 'nominatim';
            }
          }
        }
      } catch (_) {}

      const payload = {
        normalized: norm,
        parsed: {
          house: houseM ? houseM[1] : null,
          street: streetM ? 'Street ' + streetM[1] : null,
          block: blockM ? blockM[1] : null,
          area: area,
          landmark: lm
        },
        matched_poi: bestPoi ? bestPoi.name : null,
        source: src,
        confidence: conf,
        lat: +lat.toFixed(6),
        lon: +lon.toFixed(6)
      };

      const confPct = (conf * 100).toFixed(1);
      const barColor = conf >= 0.75 ? '#1f6b4f' : (conf >= 0.55 ? '#e08a1e' : '#b3361f');
      const srcLabels = {
        'nominatim+osm_verified': 'Nominatim, confirmed by an OSM landmark',
        'osm_landmark_gazetteer': 'Matched to an OSM landmark',
        'nominatim': 'Nominatim search',
        'area_centroid': 'Centre of the area (no exact match)'
      };

      document.getElementById('geocodeResultCard').innerHTML = `
        <div class="conf-row">
          <div>
            <div class="res-label">Confidence</div>
            <div style="font-size:1.125rem; font-weight:600;">${confPct}% <span style="font-weight:400; font-size:0.8125rem; color:var(--muted);">&middot; ${srcLabels[src] || src}</span></div>
          </div>
          <div class="conf-bar-bg" style="max-width:140px;">
            <div class="conf-bar-fill" style="width:${confPct}%; background:${barColor};"></div>
          </div>
        </div>
        <div>
          <div class="res-label">Cleaned-up address</div>
          <div style="font-size:0.875rem; font-weight:500;">${norm}</div>
        </div>
        <div class="parsed-grid">
          <div class="parsed-cell"><span class="pk">House</span><span class="pv">${payload.parsed.house || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Street</span><span class="pv">${payload.parsed.street || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Block</span><span class="pv">${payload.parsed.block || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Area</span><span class="pv">${payload.parsed.area || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Landmark</span><span class="pv">${payload.parsed.landmark || '—'}</span></div>
        </div>
        <ul class="kv-list" style="border-top:1px solid var(--border); padding-top:6px;">
          <li><span class="k">Matched landmark</span><span class="v">${payload.matched_poi || 'none, area centre used'}</span></li>
          <li><span class="k">Pin (lat, lon)</span><span class="v">${payload.lat.toFixed(6)}, ${payload.lon.toFixed(6)}</span></li>
        </ul>
        <details class="raw-json">
          <summary>Show raw JSON</summary>
          <pre class="code-block">${JSON.stringify(payload, null, 2)}</pre>
        </details>
      `;

      if (pinMap) {
        pinMap.setView([lat, lon], 15);
        if (pinMarker) pinMap.removeLayer(pinMarker);
        pinMarker = L.marker([lat, lon]).addTo(pinMap)
          .bindPopup(`<div style="font-size:12px;">${+lat.toFixed(5)}, ${+lon.toFixed(5)}<br>${(conf * 100).toFixed(0)}% confidence</div>`)
          .openPopup();
      }
    }

    function updateEvalTable() {
      const q = (document.getElementById('evalFilter').value || '').toLowerCase();
      const rows = EVAL.filter(r =>
        !q || r.raw_address.toLowerCase().includes(q) || (r.parsed_area || '').toLowerCase().includes(q) || (r.parsed_landmark || '').toLowerCase().includes(q)
      ).slice(0, 60);
      fillTable('tblEval', [
        { key: 'address_id', label: 'ID', num: true },
        { key: 'raw_address', label: 'Raw Input' },
        { key: 'parsed_landmark', label: 'Parsed Landmark' },
        { key: 'parsed_area', label: 'Area' },
        { key: 'confidence_score', label: 'Conf', num: true },
        { key: 'error_meters', label: 'Err (m)', num: true }
      ], rows);
    }

    function renderOverviewChart() {
      const ctx = document.getElementById('overviewImpactChart').getContext('2d');
      if (chartOverview) chartOverview.destroy();
      chartOverview = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: [
            'ETA error',
            'ETA error in rain',
            'Ramadan forecast error',
            'Single-rider km',
            'Fleet km (16 riders)',
            'Route churn'
          ],
          datasets: [{
            label: 'Reduction vs. baseline (%)',
            data: [47.5, 63.2, 50.0, 52.6, 63.0, 95.0],
            backgroundColor: '#e08a1e', borderRadius: 3, barThickness: 16
          }]
        },
        options: {
          indexAxis: 'y',
          plugins: { legend: { display: false } },
          scales: {
            x: { min: 0, max: 100, ticks: { callback: v => v + '%', font: { family: 'IBM Plex Mono', size: 11 } }, grid: { color: '#ece6da' } },
            y: { ticks: { font: { family: 'Instrument Sans', size: 11.5 } }, grid: { display: false } }
          }
        }
      });
    }

    function renderStructuredDailyBrief() {
      const brief = DATA.d4_agents.automatic_daily_summary;
      const h = brief.headline;
      const w0 = brief.hubs_ranked[0];
      const b0 = brief.hubs_ranked[brief.hubs_ranked.length - 1];
      document.getElementById('d4BriefStructured').innerHTML = `
        <div class="split-2" style="margin-top:0; margin-bottom:12px;">
          <div class="stat-tile">
            <div class="sk">Orders on ${brief.summary_date}</div>
            <div class="sv">${h.total_orders.toLocaleString()}</div>
            <div class="ss">On-Time SLA: <strong>${h.on_time_pct}%</strong> (Mean ${h.mean_delivery_mins}m)</div>
          </div>
          <div class="stat-tile">
            <div class="sk">COD value refused</div>
            <div class="sv">PKR ${(h.cod_refused_gmv_pkr / 1000).toFixed(0)}k</div>
            <div class="ss">${h.cod_refused_orders} refused orders &middot; Prep ${h.avg_prep_mins}m</div>
          </div>
        </div>
        <div class="section-label">For tomorrow</div>
        <div class="brief-presc">
          <strong>Move riders early.</strong> <code>${w0.zone} (${w0.hub_id})</code> recorded the highest late rate (<strong>${w0.late_pct}%</strong>, prep ${w0.prep_mins}m), whereas <code>${b0.zone} (${b0.hub_id})</code> ran at ${b0.late_pct}%. Pre-stage 6 riders from central surplus hubs 30 min before tomorrow's peak.
        </div>
        <div class="brief-presc">
          <strong>Confirm risky COD orders.</strong> Trigger WhatsApp OTP + PKR 100 JazzCash prepay discount on HIGH/CRITICAL baskets to protect ~60% of today's PKR ${h.cod_refused_gmv_pkr.toLocaleString()} refused GMV.
        </div>
        <div class="brief-presc" style="margin-bottom:0;">
          <strong>Keep re-planning on.</strong> Keep 5-minute multi-drop chaining active across peak hours to cut empty deadhead km and hub counter idle waiting.
        </div>
      `;
    }

    async function init() {
      if (window.Chart) {
        Chart.defaults.font.family = "'Instrument Sans', sans-serif";
        Chart.defaults.color = '#6b6356';
        Chart.defaults.plugins.legend.labels.boxWidth = 12;
        Chart.defaults.plugins.legend.labels.boxHeight = 12;
      }
      const [sRes, mRes, gRes, eRes, ppoRes] = await Promise.all([
        fetch('data/summary.json'),
        fetch('data/models.json'),
        fetch('data/gazetteer.json'),
        fetch('data/eval_200.json'),
        fetch('data/ppo_actor.json')
      ]);
      DATA = await sRes.json();
      MODELS = await mRes.json();
      GAZ = await gRes.json();
      EVAL = await eRes.json();
      PPO_ACTOR = await ppoRes.json();

      document.getElementById('topMetaStrip').innerHTML =
        `<span class="health-dot"></span>${DATA.sim.total_orders.toLocaleString()} orders &middot; 15 hubs &middot; 800 riders`;
      document.querySelectorAll('[data-bind="total_orders"]').forEach(el => {
        el.textContent = DATA.sim.total_orders.toLocaleString();
      });

      renderOverviewChart();
      renderD5Live();
      renderD5Impact();

      // Populate Day 4 Views
      document.getElementById('kpiD4TwinErr').textContent = Number(DATA.d4_twin_val.mean_relative_error_pct).toFixed(1) + '% gap';
      fillTable('tblD4TwinVal', [
        { key: 'metric', label: 'Operational KPI' },
        { key: 'postgis_actual', label: 'PostGIS Actual', num: true },
        { key: 'simpy_digital_twin', label: 'SimPy Twin', num: true },
        { key: 'err_pill', label: 'Rel Error', num: true }
      ], DATA.d4_twin_val.metrics_comparison.map(r => ({
        ...r,
        err_pill: `<span class="pill ${r.rel_error_pct <= 7.0 ? 'pill-pos' : 'pill-info'}">${Number(r.rel_error_pct).toFixed(2)}%</span>`
      })));

      fillTable('tblD4PolSummary', [
        { key: 'pol_clean', label: 'Dispatch Policy' },
        { key: 'on_time_pct', label: 'On-Time', num: true },
        { key: 'mean_delivery_mins', label: 'Mean m', num: true },
        { key: 'km_per_order', label: 'km/Ord', num: true },
        { key: 'cost_per_order_pkr', label: 'PKR/Ord', num: true },
        { key: 'saved_pill', label: 'Cost Saved', num: true }
      ], DATA.d4_pol_summary.map(r => ({
        ...r,
        pol_clean: humanize(r.policy_name),
        on_time_pct: Number(r.on_time_pct).toFixed(1) + '%',
        km_per_order: Number(r.km_per_order).toFixed(3),
        cost_per_order_pkr: Number(r.cost_per_order_pkr).toFixed(1),
        saved_pill: r.cost_saved_vs_greedy_pct > 0
          ? `<span class="pill pill-pos">-${Number(r.cost_saved_vs_greedy_pct).toFixed(1)}%</span>`
          : 'Baseline'
      })));
      updateD4DailyPolTable();
      renderD4PolicyChart();

      fillTable('tblD4RlRegimes', [
        { key: 'regime', label: 'Regime' },
        { key: 'pol_clean', label: 'Policy' },
        { key: 'on_time_pct', label: 'On-Time', num: true },
        { key: 'reposition_km_per_day', label: 'Repos km', num: true },
        { key: 'offpeak_wasted_km', label: 'Off-Peak Waste', num: true }
      ], DATA.d4_rl.by_regime.map(r => ({
        ...r,
        pol_clean: humanize(r.policy_name),
        on_time_pct: Number(r.on_time_pct).toFixed(1) + '%'
      })));
      document.getElementById('txtRlHelped').textContent = DATA.d4_rl.honest_findings.where_rl_helped;
      document.getElementById('txtRlDidNotHelp').textContent = DATA.d4_rl.honest_findings.where_rl_did_not_help;
      renderD4RlChart();
      updateD4RlSim();
      renderD4LlmEval();

      DATA.d4_agents.live_sample_orders.forEach(o => { D4_ORDERS[o.order_id] = { ...o }; });
      selectedOrderId = DATA.d4_agents.live_sample_orders[0].order_id;
      renderD4OrdersTable();
      renderD4ActionChips();
      // Seed 2 realistic verified multi-turn messages so chat console welcomes the user cleanly
      DATA.d4_agents.delivery_agent_demo_turns.slice(0, 2).forEach(t => {
        appendChatTurn(t.user_message, t.tool_called, t.reply_urdulish, t.tool_output);
      });

      fillTable('tblD4DailyBrief', [
        { key: 'hub_id', label: 'Hub' },
        { key: 'zone', label: 'Zone' },
        { key: 'orders', label: 'Orders', num: true },
        { key: 'late_pct', label: 'Late %', num: true },
        { key: 'avg_mins', label: 'Mean m', num: true },
        { key: 'prep_mins', label: 'Prep m', num: true },
        { key: 'cod_refusal_pct', label: 'COD Ref %', num: true }
      ], DATA.d4_agents.automatic_daily_summary.hubs_ranked.map(r => ({
        ...r,
        late_pct: r.late_pct + '%',
        cod_refusal_pct: r.cod_refusal_pct + '%'
      })));
      renderStructuredDailyBrief();
      runD4OpsCopilot('HUB_DH5');

      // Populate Day 3 Views
      selectD3Scenario(0);
      updateD3Econ();

      fillTable('tblD3Rolling', [
        { key: 'minute', label: 'Min', num: true },
        { key: 'pending_orders', label: 'Active Pool', num: true },
        { key: 'newly_canceled', label: 'Canceled', num: true },
        { key: 'completed_this_step', label: 'Delivered', num: true },
        { key: 'failed_attempts_held_for_return', label: 'Failed Hold', num: true },
        { key: 'planned_remaining_km', label: 'Rem. km', num: true },
        { key: 'cumulative_churn_switches', label: 'Cum. Switches', num: true }
      ], DATA.d3_rolling_log.map(r => ({
        ...r,
        minute: 't=' + r.minute + 'm',
        planned_remaining_km: Number(r.planned_remaining_km).toFixed(2)
      })));

      const polSel = document.getElementById('d3PolicySelect');
      polSel.innerHTML = DATA.d3_fairness.pareto_rows.map((r, i) =>
        `<option value="${i}" ${i === DATA.d3_fairness.pareto_rows.length - 1 ? 'selected' : ''}>${r.policy}</option>`
      ).join('');
      updateD3PolicyInspector();

      fillTable('tblD3Pareto', [
        { key: 'policy', label: 'Policy' },
        { key: 'stops_served', label: 'Stops', num: true },
        { key: 'total_road_km', label: 'Road km', num: true },
        { key: 'cost_per_stop_pkr', label: 'PKR / stop', num: true },
        { key: 'on_time_pct', label: 'On time', num: true },
        { key: 'express_on_time_pct', label: '1 pm on time', num: true },
        { key: 'workload_gini', label: 'Gini', num: true },
        { key: 'fairness_index_pct', label: 'Equity', num: true },
        { key: 'span_range', label: 'Stops / rider', num: true }
      ], DATA.d3_fairness.pareto_rows.map(r => ({
        ...r,
        total_road_km: Number(r.total_road_km).toFixed(2),
        cost_per_stop_pkr: Number(r.cost_per_stop_pkr).toFixed(1),
        on_time_pct: Number(r.on_time_pct).toFixed(1) + '%',
        express_on_time_pct: Number(r.express_on_time_pct).toFixed(1) + '%',
        workload_gini: Number(r.workload_gini).toFixed(4),
        fairness_index_pct: Number(r.fairness_index_pct).toFixed(1) + '%',
        span_range: `${r.min_rider_stops}–${r.max_rider_stops}`
      })));

      // Populate Day 2 Tables
      fillTable('tblEtaModels', [
        { key: 'm_clean', label: 'Estimator' },
        { key: 'mae_mins', label: 'MAE (m)', num: true },
        { key: 'pct_within_5m', label: 'Within ±5m %', num: true },
        { key: 'rain_mae_mins', label: 'Rain MAE', num: true },
        { key: 'messy_addr_mae_mins', label: 'Messy MAE', num: true }
      ], DATA.d2_eta_models.map(r => ({ ...r, m_clean: humanize(r.model) })));

      fillTable('tblQuantileCalib', [
        { key: 'segment', label: 'Test Subgroup' },
        { key: 'orders', label: 'n', num: true },
        { key: 'empirical_p10_cov_pct', label: 'P10 %', num: true },
        { key: 'empirical_p50_cov_pct', label: 'P50 %', num: true },
        { key: 'empirical_p90_cov_pct', label: 'P90 %', num: true }
      ], DATA.d2_quantile_calib);

      fillTable('tblDemandWape', [
        { key: 'regime', label: 'Forecast Regime (24h Horizon)' },
        { key: 'hex_hours', label: 'Hex-Hours', num: true },
        { key: 'total_actual_orders', label: 'Actual Orders', num: true },
        { key: 'seasonal_naive_24h_wape_pct', label: 'Naive 24h WAPE %', num: true },
        { key: 'lightgbm_wape_pct', label: 'LightGBM WAPE %', num: true },
        { key: 'gain_pill', label: 'Gain', num: true }
      ], DATA.d2_demand_wape.map(r => ({
        ...r,
        gain_pill: `<span class="pill pill-pos">-${r.wape_reduction_vs_naive24_pct}%</span>`
      })));

      fillTable('tblCodTiers', [
        { key: 'risk_tier', label: 'Tier' },
        { key: 'orders_count', label: 'Orders', num: true },
        { key: 'mean_pred_prob_pct', label: 'Predicted %', num: true },
        { key: 'empirical_refusal_rate_pct', label: 'Actual %', num: true },
        { key: 'share_of_all_refusals_pct', label: 'Share of refusals %', num: true },
        { key: 'recommended_action', label: 'Action' }
      ], DATA.d2_cod_tiers.map(r => ({
        ...r,
        risk_tier: titleCase(r.risk_tier),
        recommended_action: ({
          CRITICAL: 'Ask for prepayment, or verify by phone',
          HIGH: 'Offer PKR 100 off to prepay, or a quieter slot',
          MEDIUM: 'WhatsApp confirmation and pin check',
          LOW: 'Send as normal COD'
        })[String(r.risk_tier).toUpperCase()] || r.recommended_action
      })));

      updateEtaSim();
      updateCodSim();
      updatePrepSim();

      // Populate Day 1 Elements
      document.getElementById('layerList').innerHTML = `<fieldset class="layer-fieldset"><legend class="sr-only">Select Geospatial EDA Map Layer</legend>` +
        DATA.eda_maps.map((m, i) => `
          <label class="layer-item ${i === 0 ? 'selected' : ''}">
            <input type="radio" name="edaLayer" ${i === 0 ? 'checked' : ''} onchange="selectLayer(${i})" />
            <span>${m.title}</span>
          </label>
        `).join('') + `</fieldset>`;
      selectLayer(0);

      const stats = [
        ['Simulated window', '60 days'],
        ['Total PostGIS orders', DATA.sim.total_orders.toLocaleString()],
        ['Mean daily volume', Math.round(DATA.sim.avg_daily_orders).toLocaleString()],
        ['Active fleet / hubs', `${DATA.sim.riders_count} / ${DATA.sim.hubs_count}`],
        ['OSMnx drivable nodes', DATA.net.nodes_count.toLocaleString()],
        ['Mean road circuity', '1.38x'],
        ['H3 primary grid', 'Res 8 (0.81 km²)'],
        ['Geocoder <= 100m', `${DATA.addr.pct_within_100m}% (n=200)`],
        ['COD share / refusal', `${DATA.sim.cod_share_pct}% / ${DATA.sim.cod_refusal_rate_pct}%`]
      ];
      document.getElementById('sidebarStats').innerHTML = stats.map(([k, v]) =>
        `<li><span class="k">${k}</span><span class="v">${v}</span></li>`
      ).join('');

      fillTable('tblAreas', [
        { key: 'area_name', label: 'Zone' },
        { key: 'total_orders', label: 'Orders', num: true },
        { key: 'avg_promised_mins', label: 'Promised', num: true },
        { key: 'avg_actual_mins', label: 'Actual', num: true },
        { key: 'p90_actual_mins', label: 'P90', num: true },
        { key: 'late_pct', label: 'Late %', num: true },
        { key: 'cod_refusal_pct', label: 'Refusal %', num: true }
      ], DATA.area_table);

      fillTable('tblRiders', [
        { key: 'zone', label: 'Hub Zone' },
        { key: 'fleet_riders', label: 'Fleet', num: true },
        { key: 'avg_daily_orders_per_rider', label: 'Ord/Day', num: true },
        { key: 'avg_active_mins', label: 'Active m', num: true },
        { key: 'avg_idle_mins', label: 'Idle m', num: true },
        { key: 'avg_utilization_pct', label: 'Util %', num: true }
      ], DATA.rider_table);

      fillTable('tblHighways', [
        { key: 'highway', label: 'Highway Tag' },
        { key: 'km', label: 'Length (km)', num: true }
      ], DATA.hw_table);

      fillTable('tblH3', [
        { key: 'h3_resolution', label: 'Res', num: true },
        { key: 'hex_area_km2', label: 'Area (km²)', num: true },
        { key: 'edge_length_m', label: 'Edge (m)', num: true },
        { key: 'active_lahore_cells', label: 'Active Cells', num: true },
        { key: 'mean_daily_orders_per_cell', label: 'Orders/Cell/Day', num: true },
        { key: 'operational_justification', label: 'Notes' }
      ], DATA.h3_table);

      updateEvalTable();

      chartHourly = new Chart(document.getElementById('hourlyChart').getContext('2d'), {
        type: 'line',
        data: {
          labels: Array.from({length: 24}, (_, i) => `${String(i).padStart(2, '0')}:00`),
          datasets: [
            { label: 'Regular days', data: DATA.hourly_regular, borderColor: '#5f574b', borderWidth: 2, pointRadius: 2, tension: 0.2 },
            { label: 'Ramadan', data: DATA.hourly_ramadan, borderColor: '#e08a1e', borderWidth: 2.5, pointRadius: 2, tension: 0.2 }
          ]
        },
        options: {
          plugins: { legend: { labels: { color: '#1c1a16', font: { family: 'Instrument Sans', size: 12 } } } },
          scales: {
            x: { ticks: { color: '#6b6356', font: { family: 'IBM Plex Mono', size: 10 } }, grid: { color: '#ece6da' } },
            y: { ticks: { color: '#6b6356', font: { family: 'IBM Plex Mono', size: 10 } }, grid: { color: '#ece6da' } }
          }
        }
      });

      // Honor URL #hash deep-link on initial page load!
      const initHash = (window.location.hash || '').replace(/^#/, '');
      if (initHash && VIEW_META[initHash]) {
        openView(initHash, false);
      }
      window.addEventListener('hashchange', () => {
        const h = (window.location.hash || '').replace(/^#/, '');
        if (h && VIEW_META[h]) openView(h, false);
      });
      document.addEventListener('keydown', e => {
        if (e.key === 'Escape') {
          if (document.getElementById('figModal').open) closeLightbox();
          else if (document.getElementById('appSidebar').classList.contains('open')) toggleMobileNav(false);
        }
      });
      document.getElementById('figModal').addEventListener('close', () => {
        if (lastLightboxTrigger) { lastLightboxTrigger.focus(); lastLightboxTrigger = null; }
      });
    }
    init();
  </script>
</body>
</html>
"""


def _pack_lgbm_node(node: dict):
    """Recursively pack a LightGBM tree node into a compact array/leaf for JS inference."""
    if "leaf_value" in node:
        return round(float(node["leaf_value"]), 5)
    feat = int(node["split_feature"])
    if node["decision_type"] == "<=":
        return [
            feat,
            float(node["threshold"]),
            _pack_lgbm_node(node["left_child"]),
            _pack_lgbm_node(node["right_child"]),
        ]
    mask = sum(1 << int(k) for k in str(node["threshold"]).split("||"))
    return [
        ~feat,
        int(mask),
        _pack_lgbm_node(node["left_child"]),
        _pack_lgbm_node(node["right_child"]),
    ]


def _pack_lgbm_model(model) -> dict:
    dump = model.booster_.dump_model()
    return {
        "n_trees": len(dump["tree_info"]),
        "feature_names": dump["feature_names"],
        "pandas_categorical": dump.get("pandas_categorical", []),
        "trees": [_pack_lgbm_node(t["tree_structure"]) for t in dump["tree_info"]],
    }


def export_live_models_bundle(out_dir: Path) -> None:
    """Export real trained LightGBM trees, conformal offsets, isotonic curve & train hub priors."""
    eta_point = joblib.load(MODELS_D2 / "eta_lightgbm.joblib")
    eta_p50 = joblib.load(MODELS_D2 / "eta_quantile_p50.joblib")
    eta_p90 = joblib.load(MODELS_D2 / "eta_quantile_p90.joblib")
    prep_p50 = joblib.load(MODELS_D2 / "prep_time_lgbm.joblib")
    prep_q38 = joblib.load(MODELS_D2 / "prep_time_jit_q38_lgbm.joblib")
    cod_bundle = joblib.load(MODELS_D2 / "cod_risk_lgbm_calibrated.joblib")
    cod_clf = cod_bundle["model"]
    cod_iso = cod_bundle["calibrator"]

    q_metrics = json.loads((PROCESSED / "day2_quantile_eta_metrics.json").read_text(encoding="utf-8"))

    # Build leak-free hub reference lookups strictly from the training split!
    feat_df = pd.read_parquet(PROCESSED / "day2_order_features.parquet")
    tr_df = feat_df[feat_df["split"] == "train"]

    eta_hub_cats = eta_point.booster_.dump_model()["pandas_categorical"][0]
    cod_area_cats = cod_clf.booster_.dump_model()["pandas_categorical"][0]
    hub_cat_map = {h: i for i, h in enumerate(eta_hub_cats)}
    area_cat_map = {a: i for i, a in enumerate(cod_area_cats)}

    regime_defs = {
        "clear_offpeak": (14, 0, 0),
        "clear_dinner": (20, 0, 0),
        "ramadan_iftar": (17, 1, 0),
        "rain_peak": (19, 0, 1),
    }

    hub_profiles = {}
    for hid, grp in tr_df.groupby("hub_id"):
        area = str(grp["area_name"].iloc[0])
        cap_hr = int(grp["capacity_orders_hr"].iloc[0])
        mins_per_km = float((grp["osrm_base_mins"] / grp["road_distance_km"].clip(lower=0.2)).median())
        regimes_out = {}
        for r_key, (hr, is_ram, is_rn) in regime_defs.items():
            sub = grp[(grp["order_hour"] == hr) & (grp["is_ramadan"].astype(int) == is_ram) & (grp["is_rain"] == is_rn)]
            if len(sub) == 0:
                sub = grp[grp["is_rain"] == is_rn]
            if len(sub) == 0:
                sub = grp
            regimes_out[r_key] = {
                "hour": hr,
                "is_ramadan": is_ram,
                "is_rain": is_rn,
                "hist_traffic_index": round(float(sub["hist_traffic_index"].mean()), 4),
                "hub_load_ratio": round(float(sub["hub_load_ratio"].median()), 4),
            }
        hub_profiles[str(hid)] = {
            "zone": area,
            "hub_cat_idx": int(hub_cat_map[str(hid)]),
            "area_cat_idx": int(area_cat_map[area]),
            "capacity_orders_hr": cap_hr,
            "osrm_mins_per_km": round(mins_per_km, 4),
            "hub_median_prep_mins": round(float(grp["prep_wait_mins"].median()), 3),
            "rider_hist_avg_mins": round(float(grp["rider_hist_avg_mins"].median()), 3),
            "rider_hist_late_rate": round(float(grp["rider_hist_late_rate"].median()), 4),
            "rider_hist_km_per_min": round(float(grp["rider_hist_km_per_min"].median()), 4),
            "hex_hist_cod_refusal_rate": round(float(grp["hex_hist_cod_refusal_rate"].mean()), 4),
            "regimes": regimes_out,
        }

    models_payload = {
        "eta_point": _pack_lgbm_model(eta_point),
        "eta_p50": _pack_lgbm_model(eta_p50),
        "eta_p90": _pack_lgbm_model(eta_p90),
        "prep_p50": _pack_lgbm_model(prep_p50),
        "prep_q38": _pack_lgbm_model(prep_q38),
        "cod_clf": _pack_lgbm_model(cod_clf),
        "conformal_offsets": q_metrics["conformal_offsets_mins"],
        "cod_isotonic": {
            "x": [round(float(v), 6) for v in cod_iso.X_thresholds_],
            "y": [round(float(v), 6) for v in cod_iso.y_thresholds_],
        },
        "hub_profiles": hub_profiles,
    }
    (out_dir / "data" / "models.json").write_text(
        json.dumps(models_payload, separators=(",", ":")),
        encoding="utf-8",
    )


def build_portal(out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "maps").mkdir(parents=True)
    (out_dir / "figures").mkdir(parents=True)
    (out_dir / "figures_d2").mkdir(parents=True)
    (out_dir / "maps_d3").mkdir(parents=True)
    (out_dir / "figures_d3").mkdir(parents=True)
    (out_dir / "figures_d4").mkdir(parents=True)
    (out_dir / "figures_d5").mkdir(parents=True)
    (out_dir / "data").mkdir(parents=True)

    for mp in MAPS_D1.glob("*.html"):
        shutil.copy2(mp, out_dir / "maps" / mp.name)
    for fp in FIGS_D1.glob("*.png"):
        shutil.copy2(fp, out_dir / "figures" / fp.name)
    for fp2 in FIGS_D2.glob("*.png"):
        shutil.copy2(fp2, out_dir / "figures_d2" / fp2.name)
    # Route maps are generated by the Day 3 pipeline (needs OSRM); swap raw solver ids for
    # readable legend labels at copy time instead of regenerating them.
    legend_labels = {
        "Rider_Chosen_Order": "Rider's own order",
        "ORTools_GuidedLocalSearch": "OR-Tools (guided local search)",
    }
    for mp3 in MAPS_D3.glob("*.html"):
        html = mp3.read_text(encoding="utf-8")
        for raw, nice in legend_labels.items():
            html = html.replace(raw, nice)
        (out_dir / "maps_d3" / mp3.name).write_text(html, encoding="utf-8")
    for fp3 in FIGS_D3.glob("*.png"):
        shutil.copy2(fp3, out_dir / "figures_d3" / fp3.name)
    for fp4 in FIGS_D4.glob("*.png"):
        shutil.copy2(fp4, out_dir / "figures_d4" / fp4.name)
    shutil.copy2(MODELS_D4 / "ppo_reposition_actor.json", out_dir / "data" / "ppo_actor.json")
    for fp5 in SHOTS_D5.glob("*.jpg"):
        shutil.copy2(fp5, out_dir / "figures_d5" / fp5.name)
    shutil.copy2(STATIC_D5 / "demand_tomorrow.json", out_dir / "data" / "demand_tomorrow.json")

    sim = json.loads((PROCESSED / "day1_simulation_summary.json").read_text(encoding="utf-8"))
    net = json.loads((PROCESSED / "day1_road_network_summary.json").read_text(encoding="utf-8"))
    addr = json.loads((PROCESSED / "day1_address_eval_metrics.json").read_text(encoding="utf-8"))
    ins = json.loads((PROCESSED / "day1_eda_insights.json").read_text(encoding="utf-8"))

    hr_df = pd.read_csv(PROCESSED / "eda_hourly_regimes.csv")
    reg_hr = hr_df[~hr_df["is_ramadan"]].sort_values("order_hour")["avg_orders_per_hour"].tolist()
    ram_hr = hr_df[hr_df["is_ramadan"]].sort_values("order_hour")["avg_orders_per_hour"].tolist()

    summary_payload = {
        "sim": sim,
        "net": net,
        "addr": addr,
        "eda_maps": [
            {"title": "Order density", "file": "03_order_density_heatmap.html", "insight": ins["1_order_heatmap_insight"]},
            {"title": "Delivery time by area", "file": "04_delivery_time_by_area.html", "insight": ins["2_delivery_time_by_area_insight"]},
            {"title": "Late deliveries and COD refusals", "file": "05_late_and_cod_refusal_hotspots.html", "insight": ins["3_late_and_cod_refusal_insight"]},
            {"title": "Rider utilisation", "file": "06_rider_utilization.html", "insight": ins["4_rider_utilization_insight"]},
            {"title": "Riders vs. orders at peak", "file": "07_peak_supply_vs_demand.html", "insight": ins["5_peak_supply_vs_demand_insight"]},
        ],
        "area_table": pd.read_csv(PROCESSED / "eda_area_delivery_summary.csv").to_dict(orient="records"),
        "rider_table": pd.read_csv(PROCESSED / "eda_rider_utilization.csv").to_dict(orient="records"),
        "h3_table": pd.read_csv(PROCESSED / "day1_h3_resolution_justification.csv").to_dict(orient="records"),
        "hw_table": [{"highway": k, "km": v} for k, v in list(net["highway_breakdown_km"].items())[:10]],
        "hourly_regular": reg_hr,
        "hourly_ramadan": ram_hr,
        # Day 2 tables
        "d2_eta_models": pd.read_csv(PROCESSED / "day2_eta_model_comparison.csv").fillna("—").to_dict(orient="records"),
        "d2_quantile_calib": pd.read_csv(PROCESSED / "day2_eta_quantile_calibration.csv").to_dict(orient="records"),
        "d2_demand_wape": pd.read_csv(PROCESSED / "day2_demand_forecast_wape.csv").to_dict(orient="records"),
        "d2_cod_tiers": pd.read_csv(PROCESSED / "day2_cod_risk_tiers.csv").to_dict(orient="records"),
        # Day 3 VRP, Rolling Horizon & Fairness Pareto
        "d3_vrp": json.loads((PROCESSED / "day3_vrp_summary.json").read_text(encoding="utf-8")),
        "d3_single_bench": pd.read_csv(PROCESSED / "day3_single_rider_18p_benchmark.csv").to_dict(orient="records"),
        "d3_fleet_bench": pd.read_csv(PROCESSED / "day3_fleet_md_pdptw_benchmark.csv").to_dict(orient="records"),
        "d3_rolling_metrics": json.loads((PROCESSED / "day3_rolling_batching_metrics.json").read_text(encoding="utf-8")),
        "d3_rolling_log": pd.read_csv(PROCESSED / "day3_rolling_horizon_log.csv").to_dict(orient="records"),
        "d3_fairness": json.loads((PROCESSED / "day3_fairness_summary.json").read_text(encoding="utf-8")),
        # Day 4 Digital Twin, 10-Day Policies, Gymnasium RL & Grounded Agents
        "d4_twin_val": json.loads((PROCESSED / "day4_twin_validation.json").read_text(encoding="utf-8")),
        "d4_pol_summary": pd.read_csv(PROCESSED / "day4_policy_10day_summary.csv").to_dict(orient="records"),
        "d4_pol_daily": pd.read_csv(PROCESSED / "day4_policy_10day_daily.csv").to_dict(orient="records"),
        "d4_rl": json.loads((PROCESSED / "day4_rl_summary.json").read_text(encoding="utf-8")),
        "d4_agents": json.loads((PROCESSED / "day4_agents_copilot_demo.json").read_text(encoding="utf-8")),
        "d4_llm_eval": (json.loads((PROCESSED / "day4_llm_agent_eval.json").read_text(encoding="utf-8"))
                        if (PROCESSED / "day4_llm_agent_eval.json").exists() else None),
        # Day 5 live platform: load tests, impact evaluation, live pairing check, hubs for the demand map
        "d5_load": json.loads((PROCESSED / "day5_load_test_realtime_800.json").read_text(encoding="utf-8")),
        "d5_load_x6": json.loads((PROCESSED / "day5_load_test_x6_800.json").read_text(encoding="utf-8")),
        "d5_impact": json.loads((PROCESSED / "day5_impact_summary.json").read_text(encoding="utf-8")),
        "d5_pair_live": {
            "on": json.loads((PROCESSED / "day5_live_pairing_on.json").read_text(encoding="utf-8")),
            "off": json.loads((PROCESSED / "day5_live_pairing_off.json").read_text(encoding="utf-8")),
        },
        "d5_hubs": [{"zone": h["zone"], "lat": h["lat"], "lon": h["lon"]} for h in
                    json.loads((PROCESSED / "day5_live_lookups.json").read_text(encoding="utf-8"))["hubs"].values()],
    }
    (out_dir / "data" / "summary.json").write_text(json.dumps(summary_payload), encoding="utf-8")

    gaz_df = pd.read_csv(PROCESSED / "lahore_osm_gazetteer.csv")[["name", "area", "lat", "lon"]]
    (out_dir / "data" / "gazetteer.json").write_text(gaz_df.to_json(orient="records"), encoding="utf-8")

    eval_df = pd.read_csv(PROCESSED / "address_eval_200_results.csv")[
        ["address_id", "raw_address", "parsed_landmark", "parsed_area", "confidence_score", "error_meters", "within_100m"]
    ]
    (out_dir / "data" / "eval_200.json").write_text(eval_df.to_json(orient="records"), encoding="utf-8")
    export_live_models_bundle(out_dir)

    (out_dir / "index.html").write_text(HTML_TEMPLATE, encoding="utf-8")

    readme_card = """---
title: RaftarExpress AI Logistics Platform
colorFrom: gray
colorTo: blue
sdk: static
app_file: index.html
pinned: false
---

# RaftarExpress — Lahore AI Last-Mile Logistics Platform

Unified Capstone workbench integrating Day 1 (Spatial Foundation), Day 2 (Predictive ML), Day 3 (OR-Tools Rich MD-PDPTW Route Optimization), and Day 4 (SimPy City Digital Twin, 10-Day Dispatch Policies, Gymnasium PPO/DQN Repositioning RL, Grounded UrduLish Delivery Agent & Operations Copilot), and Day 5 (real-time dispatch with WebSockets and Redis, live dashboards, tomorrow's demand heatmap, impact evaluation and A/B test design).
"""
    (out_dir / "README.md").write_text(readme_card, encoding="utf-8")
    print(f"[Live Portal] Built unified Days 1-5 workbench at {out_dir}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "live_portal"
    build_portal(target)
