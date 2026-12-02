"""Build unified Week 15 (Day 1 Spatial + Day 2 Predictive ML) workbench for Hugging Face Spaces."""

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
MAPS_D1 = PROJECT_ROOT / "reports" / "day1" / "maps"
FIGS_D1 = PROJECT_ROOT / "reports" / "day1" / "figures"
FIGS_D2 = PROJECT_ROOT / "reports" / "day2" / "figures"


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>RaftarExpress — Lahore Logistics Platform</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <style>
    :root {
      --bg: #f6f6f4;
      --surface: #ffffff;
      --border: #dcdcd8;
      --border-strong: #b8b8b2;
      --ink: #141413;
      --muted: #5c5c58;
      --subtle: #efefec;
      --accent: #1d4ed8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg);
      color: var(--ink);
      font-size: 14px;
      line-height: 1.45;
      -webkit-font-smoothing: antialiased;
    }
    .mono {
      font-family: "IBM Plex Mono", monospace;
      font-variant-numeric: tabular-nums;
    }
    .topbar {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      height: 50px;
      padding: 0 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
    }
    .brand-group {
      display: flex;
      align-items: center;
      gap: 14px;
      white-space: nowrap;
    }
    .brand strong { font-size: 14px; font-weight: 600; letter-spacing: -0.01em; }
    .mode-switch {
      display: inline-flex;
      border: 1px solid var(--border-strong);
      border-radius: 2px;
      overflow: hidden;
      background: var(--subtle);
    }
    .mode-btn {
      border: none;
      background: transparent;
      color: var(--muted);
      font-family: inherit;
      font-size: 12px;
      font-weight: 500;
      padding: 4px 10px;
      cursor: pointer;
    }
    .mode-btn.active {
      background: var(--ink);
      color: #ffffff;
      font-weight: 600;
    }
    nav {
      display: flex;
      gap: 2px;
      height: 100%;
      overflow-x: auto;
    }
    .nav-btn {
      background: transparent;
      border: none;
      border-bottom: 2px solid transparent;
      color: var(--muted);
      font-family: inherit;
      font-size: 13px;
      font-weight: 500;
      padding: 0 11px;
      height: 100%;
      cursor: pointer;
      white-space: nowrap;
    }
    .nav-btn:hover { color: var(--ink); }
    .nav-btn.active {
      color: var(--ink);
      border-bottom-color: var(--ink);
      font-weight: 600;
    }
    .meta-strip {
      font-size: 11.5px;
      color: var(--muted);
      white-space: nowrap;
    }
    @media (max-width: 1060px) { .meta-strip { display: none; } }

    .view { display: none; padding: 16px 20px 36px; max-width: 1520px; margin: 0 auto; }
    .view.active { display: block; }

    .workbench {
      display: grid;
      grid-template-columns: 320px 1fr;
      gap: 16px;
      align-items: start;
    }
    @media (max-width: 980px) { .workbench { grid-template-columns: 1fr; } }

    .box {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 3px;
    }
    .box-hd {
      padding: 9px 12px;
      border-bottom: 1px solid var(--border);
      font-size: 11.5px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
    }
    .box-bd { padding: 12px; }

    .layer-list { display: flex; flex-direction: column; gap: 4px; }
    .layer-item {
      display: flex;
      align-items: flex-start;
      gap: 8px;
      padding: 7px 8px;
      border: 1px solid transparent;
      border-radius: 2px;
      cursor: pointer;
      font-size: 13px;
    }
    .layer-item:hover { background: var(--subtle); }
    .layer-item.selected {
      background: var(--subtle);
      border-color: var(--border-strong);
      font-weight: 500;
    }
    .layer-item input { margin-top: 3px; }

    .kv-list { margin: 0; padding: 0; list-style: none; font-size: 12.5px; }
    .kv-list li {
      display: flex;
      justify-content: space-between;
      padding: 6px 0;
      border-bottom: 1px solid #f0f0ec;
      gap: 10px;
    }
    .kv-list li:last-child { border-bottom: none; }
    .kv-list .k { color: var(--muted); }
    .kv-list .v { font-family: "IBM Plex Mono", monospace; font-weight: 500; text-align: right; }

    .note-text { font-size: 13px; color: #262624; line-height: 1.55; margin: 0; }
    iframe.map-canvas { width: 100%; height: 590px; border: none; display: block; background: #eaeae6; }

    .split-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
    .split-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
    @media (max-width: 980px) { .split-2, .split-3 { grid-template-columns: 1fr; } }

    table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    th, td { padding: 6px 10px; border-bottom: 1px solid #ecece8; text-align: left; white-space: nowrap; }
    th {
      background: #f9f9f7;
      color: var(--muted);
      font-weight: 500;
      font-size: 11.5px;
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
    }
    td.num, th.num {
      text-align: right;
      font-family: "IBM Plex Mono", monospace;
      font-variant-numeric: tabular-nums;
    }
    tr:hover td { background: #fafaf8; }
    .scroll-table { max-height: 320px; overflow: auto; }

    input[type="text"], input[type="number"], select {
      width: 100%;
      font-family: "IBM Plex Mono", monospace;
      font-size: 12.5px;
      padding: 6px 9px;
      border: 1px solid var(--border-strong);
      border-radius: 2px;
      background: var(--surface);
      color: var(--ink);
    }
    input[type="range"] { width: 100%; accent-color: var(--ink); }
    .field { margin-bottom: 10px; }
    .field label {
      display: flex;
      justify-content: space-between;
      font-size: 11.5px;
      color: var(--muted);
      margin-bottom: 3px;
    }
    .btn {
      background: var(--ink);
      color: #ffffff;
      border: 1px solid var(--ink);
      padding: 7px 14px;
      font-family: inherit;
      font-size: 12.5px;
      font-weight: 500;
      border-radius: 2px;
      cursor: pointer;
      white-space: nowrap;
    }
    .btn:hover { background: #2c2c2a; }
    .raw-link { color: var(--accent); text-decoration: none; font-size: 11.5px; text-transform: none; letter-spacing: 0; font-weight: 500; }
    .raw-link:hover { text-decoration: underline; }
    pre.code-block {
      margin: 0;
      padding: 10px;
      background: #f9f9f7;
      border: 1px solid var(--border);
      font-family: "IBM Plex Mono", monospace;
      font-size: 11.5px;
      overflow-x: auto;
    }
    .res-card {
      border: 1px solid var(--border);
      background: #fbfbf9;
      padding: 12px 14px;
      border-radius: 2px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .conf-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding-bottom: 8px;
      border-bottom: 1px solid #e7e7e2;
    }
    .conf-bar-bg { flex: 1; height: 6px; background: #e5e5e0; border-radius: 2px; overflow: hidden; }
    .conf-bar-fill { height: 100%; background: #15803d; transition: width 0.2s ease; }
    .parsed-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; }
    @media (max-width: 720px) { .parsed-grid { grid-template-columns: repeat(2, 1fr); } }
    .parsed-cell { background: var(--surface); border: 1px solid var(--border); padding: 6px 8px; border-radius: 2px; }
    .parsed-cell .pk { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); display: block; }
    .parsed-cell .pv { font-family: "IBM Plex Mono", monospace; font-size: 12px; font-weight: 500; color: var(--ink); }
    details.raw-json summary { cursor: pointer; font-size: 11.5px; color: var(--muted); user-select: none; }
    details.raw-json pre { margin-top: 6px; }

    .stat-tile {
      border: 1px solid var(--border);
      background: #fbfbf9;
      padding: 10px 12px;
      border-radius: 2px;
    }
    .stat-tile .sk { font-size: 11px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.03em; }
    .stat-tile .sv { font-family: "IBM Plex Mono", monospace; font-size: 18px; font-weight: 600; margin-top: 2px; }
    .stat-tile .ss { font-size: 11.5px; color: var(--muted); margin-top: 2px; }

    .tier-tag {
      display: inline-block;
      padding: 2px 7px;
      font-family: "IBM Plex Mono", monospace;
      font-size: 11px;
      font-weight: 600;
      border-radius: 2px;
      border: 1px solid currentColor;
    }
    #livePinMap { width: 100%; height: 320px; border: 1px solid var(--border); }
    img.fig { width: 100%; display: block; border: 1px solid var(--border); background: #fff; }
  </style>
</head>
<body>
  <div class="topbar">
    <div class="brand-group">
      <div class="brand"><strong>RaftarExpress</strong></div>
      <div class="mode-switch">
        <button id="btnModeD2" class="mode-btn active" onclick="setDayMode('d2')">Day 2: Predictive ML</button>
        <button id="btnModeD1" class="mode-btn" onclick="setDayMode('d1')">Day 1: Spatial Foundation</button>
      </div>
    </div>

    <!-- DAY 2 NAV -->
    <nav id="nav-d2">
      <button class="nav-btn active" onclick="openView('d2-eta', this)">ETA &amp; Quantile Live</button>
      <button class="nav-btn" onclick="openView('d2-demand', this)">24h H3 Demand</button>
      <button class="nav-btn" onclick="openView('d2-cod', this)">COD Risk &amp; SHAP</button>
      <button class="nav-btn" onclick="openView('d2-prep', this)">Prep-Time JIT Dispatch</button>
    </nav>

    <!-- DAY 1 NAV -->
    <nav id="nav-d1" style="display:none;">
      <button class="nav-btn active" onclick="openView('d1-eda', this)">EDA Layers</button>
      <button class="nav-btn" onclick="openView('d1-geocoder', this)">Address Geocoder</button>
      <button class="nav-btn" onclick="openView('d1-routing', this)">Road Network &amp; OSRM</button>
      <button class="nav-btn" onclick="openView('d1-h3', this)">H3 Grid Spec</button>
      <button class="nav-btn" onclick="openView('d1-dataset', this)">60-Day PostGIS Log</button>
    </nav>

    <div class="meta-strip mono">Lahore &middot; 1,479,874 orders &middot; 11/11 tests passing</div>
  </div>

  <!-- ===================================================================== -->
  <!-- DAY 2 VIEWS                                                           -->
  <!-- ===================================================================== -->

  <!-- D2 VIEW 1: POINT ETA + QUANTILE ETA + LIVE TRACKER -->
  <div id="view-d2-eta" class="view active">
    <div class="workbench">
      <div class="box">
        <div class="box-hd">Order &amp; Telemetry Inputs (Live GBDT Tree Inference)</div>
        <div class="box-bd">
          <div class="field">
            <label><span>Origin Hub</span></label>
            <select id="etaHub" onchange="updateEtaSim()">
              <option value="HUB_GUL">Gulberg III (HUB_GUL)</option>
              <option value="HUB_JHR">Johar Town (HUB_JHR)</option>
              <option value="HUB_DH5">DHA Phase 5 (HUB_DH5)</option>
              <option value="HUB_MDL">Model Town (HUB_MDL)</option>
              <option value="HUB_WPD">Wapda Town (HUB_WPD)</option>
              <option value="HUB_ANK">Anarkali / Walled City (HUB_ANK)</option>
            </select>
          </div>
          <div class="field">
            <label><span>OSRM Road Distance</span><span class="mono" id="lblEtaKm">5.8 km</span></label>
            <input type="range" id="etaKm" min="1.2" max="14.0" step="0.2" value="5.8" oninput="updateEtaSim()" />
          </div>
          <div class="field">
            <label><span>Road Circuity (Road / Straight)</span><span class="mono" id="lblEtaCirc">1.38x</span></label>
            <input type="range" id="etaCirc" min="1.05" max="2.10" step="0.05" value="1.38" oninput="updateEtaSim()" />
          </div>
          <div class="field">
            <label><span>Stops Before (Batch Sequence)</span><span class="mono" id="lblEtaStops">0</span></label>
            <input type="range" id="etaStops" min="0" max="3" step="1" value="0" oninput="updateEtaSim()" />
          </div>
          <div class="field">
            <label><span>Regime &amp; Weather</span></label>
            <select id="etaRegime" onchange="updateEtaSim()">
              <option value="clear_offpeak">Clear &middot; Off-Peak 14:00</option>
              <option value="clear_dinner" selected>Clear &middot; Dinner Peak 20:00</option>
              <option value="ramadan_iftar">Ramadan Pre-Iftar Surge 17:00</option>
              <option value="rain_peak">Heavy Rain Storm + Peak 19:00</option>
            </select>
          </div>
          <div class="field">
            <label><span>Address Geocoding Confidence</span><span class="mono" id="lblEtaConf">0.86</span></label>
            <input type="range" id="etaConf" min="0.25" max="0.98" step="0.03" value="0.86" oninput="updateEtaSim()" />
          </div>
        </div>
      </div>

      <div>
        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Legacy Straight-Line ETA</div>
            <div class="sv" id="outLegacyEta">--</div>
            <div class="ss">Day 1 broken formula (73.9% &le; &plusmn;5m)</div>
          </div>
          <div class="stat-tile">
            <div class="sk">LightGBM Point ETA (Live Trees)</div>
            <div class="sv" id="outMlPointEta">--</div>
            <div class="ss">MAE: 1.68m (Rain: 2.16m &middot; XGB: 1.68m)</div>
          </div>
          <div class="stat-tile" style="border-color: var(--ink); background:#ffffff;">
            <div class="sk">Customer Range Promise (P50&ndash;P90)</div>
            <div class="sv" id="outCustomerBanner">--</div>
            <div class="ss">P90 cov: 90.7% (Rain: 93.0%)</div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0; margin-bottom:16px;">
          <div class="box">
            <div class="box-hd">Live Stateful ETA Updates Across Order Milestones</div>
            <div class="scroll-table"><table id="tblLiveStages"></table></div>
          </div>
          <div class="box">
            <div class="box-hd">Task 1 Benchmark (n = 63,385 Unseen Test Orders, incl. 3,214 Rain)</div>
            <div class="scroll-table"><table id="tblEtaModels"></table></div>
          </div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Point ETA Model Comparison &amp; Feature Drivers</div>
            <div class="box-bd"><img class="fig" src="figures_d2/01_eta_model_comparison.png" alt="ETA comparison" /></div>
          </div>
          <div class="box">
            <div class="box-hd">Subgroup Quantile Calibration (P10 / P50 / P90) &amp; Live Cone</div>
            <div class="box-bd">
              <img class="fig" src="figures_d2/02_eta_quantile_calibration_and_live.png" alt="Quantile calibration" />
              <div class="scroll-table" style="margin-top:10px; max-height:170px;"><table id="tblQuantileCalib"></table></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- D2 VIEW 2: 24H H3 DEMAND FORECASTING -->
  <div id="view-d2-demand" class="view">
    <div class="split-3" style="margin-bottom:16px;">
      <div class="stat-tile">
        <div class="sk">Spatial-Temporal Panel</div>
        <div class="sv">720 Hexes &times; 24h</div>
        <div class="ss">397,440 walk-forward test hex-hours</div>
      </div>
      <div class="stat-tile">
        <div class="sk">Seasonal Naive (24h) WAPE</div>
        <div class="sv">70.92%</div>
        <div class="ss">111.86% on Ramadan transition day</div>
      </div>
      <div class="stat-tile" style="border-color: var(--ink); background:#ffffff;">
        <div class="sk">LightGBM Tweedie 24h WAPE</div>
        <div class="sv">54.40%</div>
        <div class="ss">-23.3% overall &middot; -50.0% transition error</div>
      </div>
    </div>

    <div class="box" style="margin-bottom:16px;">
      <div class="box-hd">Walk-Forward 24-Hour Ahead Demand Forecast Evaluation by Regime</div>
      <div class="scroll-table"><table id="tblDemandWape"></table></div>
    </div>

    <div class="box">
      <div class="box-hd">Regime WAPE Breakdown &amp; 5-Day Citywide 24h-Ahead Tracking</div>
      <div class="box-bd"><img class="fig" src="figures_d2/03_h3_demand_forecast_wape.png" alt="Demand forecast WAPE" /></div>
    </div>
  </div>

  <!-- D2 VIEW 3: COD FAILED-DELIVERY RISK & SHAP -->
  <div id="view-d2-cod" class="view">
    <div class="workbench">
      <div class="box">
        <div class="box-hd">Pre-Dispatch COD Risk Scorer (Live LightGBM + Isotonic)</div>
        <div class="box-bd">
          <div class="field">
            <label><span>COD Basket Value (PKR)</span><span class="mono" id="lblCodVal">3,200 PKR</span></label>
            <input type="range" id="codVal" min="500" max="14000" step="250" value="3200" oninput="updateCodSim()" />
          </div>
          <div class="field">
            <label><span>Address Confidence</span><span class="mono" id="lblCodConf">0.44</span></label>
            <input type="range" id="codConf" min="0.20" max="0.98" step="0.02" value="0.44" oninput="updateCodSim()" />
          </div>
          <div class="field">
            <label><span>Predicted P90 Delay Over Promise</span><span class="mono" id="lblCodDelay">+16 min</span></label>
            <input type="range" id="codDelay" min="-2" max="35" step="1" value="16" oninput="updateCodSim()" />
          </div>
          <div class="field">
            <label><span>Neighborhood Zone</span></label>
            <select id="codZone" onchange="updateCodSim()">
              <option value="HUB_DH5">DHA Phase 5 (Low refusal zone)</option>
              <option value="HUB_GUL">Gulberg III (Commercial core)</option>
              <option value="HUB_JHR" selected>Johar Town (Suburban hub)</option>
              <option value="HUB_MGH">Mughalpura (High cash-refusal zone)</option>
              <option value="HUB_ANK">Anarkali / Old City (High cash-refusal zone)</option>
            </select>
          </div>
          <div class="field">
            <label><span>Conditions</span></label>
            <select id="codCond" onchange="updateCodSim()">
              <option value="normal">Clear Daytime / Evening</option>
              <option value="rain" selected>Rainy Delivery Window</option>
              <option value="latenight">Late-Night Window (23:00&ndash;02:00)</option>
            </select>
          </div>

          <div class="res-card" style="margin-top:12px;">
            <div style="display:flex; justify-content:space-between; align-items:center;">
              <span class="mono" style="font-size:18px; font-weight:600;" id="outCodProb">--</span>
              <span id="outCodTierBadge" class="tier-tag">--</span>
            </div>
            <div style="font-size:12px; color:var(--muted);">Recommended Pre-Dispatch Intervention:</div>
            <div style="font-size:13px; font-weight:500;" id="outCodAction">--</div>
          </div>
        </div>
      </div>

      <div>
        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Imbalance LightGBM PR-AUC</div>
            <div class="sv" id="kpiCodPrauc">0.1191</div>
            <div class="ss">92.0% of Bayes ceiling (0.1240) &middot; F1 0.18 vs 0.00</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Recall @ Top 10% Riskiest</div>
            <div class="sv" id="kpiCodRec10">23.00%</div>
            <div class="ss">2.30x lift over random selection</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Protected GMV (Citywide Est.)</div>
            <div class="sv">PKR 5.3M/wk</div>
            <div class="ss">57.4% orders stay frictionless COD</div>
          </div>
        </div>

        <div class="box" style="margin-bottom:16px;">
          <div class="box-hd">Calibrated Risk Tiers &amp; Action Policy (46,654 Test COD Orders)</div>
          <div class="scroll-table"><table id="tblCodTiers"></table></div>
        </div>

        <div class="split-2" style="margin-top:0;">
          <div class="box">
            <div class="box-hd">Precision&ndash;Recall Curve &amp; Empirical Tier Calibration</div>
            <div class="box-bd"><img class="fig" src="figures_d2/04_cod_risk_pr_curve_and_tiers.png" alt="COD PR Curve" /></div>
          </div>
          <div class="box">
            <div class="box-hd">SHAP Feature Impact Summary (TreeExplainer)</div>
            <div class="box-bd"><img class="fig" src="figures_d2/05_cod_risk_shap_summary.png" alt="SHAP beeswarm" /></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- D2 VIEW 4: PREP-TIME & JUST-IN-TIME DISPATCH -->
  <div id="view-d2-prep" class="view">
    <div class="workbench">
      <div class="box">
        <div class="box-hd">Just-in-Time Dispatch Calculator (Live LightGBM Trees)</div>
        <div class="box-bd">
          <div class="field">
            <label><span>Hub Concurrent Queue Load</span><span class="mono" id="lblPrepLoad">1.05x cap</span></label>
            <input type="range" id="prepLoad" min="0.30" max="1.65" step="0.05" value="1.05" oninput="updatePrepSim()" />
          </div>
          <div class="field">
            <label><span>Rider Travel Time to Hub</span><span class="mono" id="lblRiderDist">4.5 min</span></label>
            <input type="range" id="prepRiderTravel" min="2.0" max="12.0" step="0.5" value="4.5" oninput="updatePrepSim()" />
          </div>
          <div class="field">
            <label><span>Sale Campaign Active</span></label>
            <select id="prepSale" onchange="updatePrepSim()">
              <option value="0">Normal Operational Day</option>
              <option value="1">Mega-Sale Day (Kitchen Surge)</option>
            </select>
          </div>
          <ul class="kv-list" style="margin-top:12px; border-top:1px solid var(--border); padding-top:8px;">
            <li><span class="k">LightGBM Prep (P50 / P38)</span><span class="v" id="outPredPrep">--</span></li>
            <li><span class="k">Recommended Dispatch Hold</span><span class="v" id="outJitHold">--</span></li>
            <li><span class="k">Wait (Immediate Dispatch)</span><span class="v" id="outNaiveWait">--</span></li>
            <li><span class="k">Wait (Simple Fixed Hold)</span><span class="v" id="outStaticWait">--</span></li>
            <li><span class="k">Wait (LightGBM JIT)</span><span class="v" id="outJitWait">--</span></li>
          </ul>
        </div>
      </div>

      <div>
        <div class="split-3" style="margin-bottom:16px;">
          <div class="stat-tile">
            <div class="sk">Prep-Time Model MAE</div>
            <div class="sv">1.483 min</div>
            <div class="ss">-37.7% vs Hub Median (2.379 min)</div>
          </div>
          <div class="stat-tile" style="border-color: var(--ink); background:#ffffff;">
            <div class="sk">Incremental ML Gain vs Fixed Hold</div>
            <div class="sv">0.64 min/ord</div>
            <div class="ss">2.64m &rarr; 2.00m (-24.2% &middot; 33.4 FTEs)</div>
          </div>
          <div class="stat-tile">
            <div class="sk">Total Gain vs Immediate Dispatch</div>
            <div class="sv">5.64 min/ord</div>
            <div class="ss">7.64m &rarr; 2.00m (2,348 hrs/d &middot; 0.05m shelf)</div>
          </div>
        </div>

        <div class="box">
          <div class="box-hd">Dispatch Policy Simulation (25,000 Orders/Day)</div>
          <div class="box-bd"><img class="fig" src="figures_d2/06_prep_time_jit_dispatch_savings.png" alt="Prep JIT savings" /></div>
        </div>
      </div>
    </div>
  </div>

  <!-- ===================================================================== -->
  <!-- DAY 1 VIEWS                                                           -->
  <!-- ===================================================================== -->
  <div id="view-d1-eda" class="view">
    <div class="workbench">
      <div style="display:flex; flex-direction:column; gap:14px;">
        <div class="box">
          <div class="box-hd">Map Layers</div>
          <div class="box-bd"><div class="layer-list" id="layerList"></div></div>
        </div>
        <div class="box">
          <div class="box-hd">Finding</div>
          <div class="box-bd"><p class="note-text" id="layerFinding"></p></div>
        </div>
        <div class="box">
          <div class="box-hd">Dataset Summary</div>
          <div class="box-bd"><ul class="kv-list" id="sidebarStats"></ul></div>
        </div>
      </div>
      <div>
        <div class="box">
          <div class="box-hd">
            <span id="activeMapTitle">Order Density Heatmap</span>
            <a id="activeMapRaw" class="raw-link" href="maps/03_order_density_heatmap.html" target="_blank">Open standalone layer</a>
          </div>
          <iframe id="edaIframe" class="map-canvas" src="maps/03_order_density_heatmap.html"></iframe>
        </div>
        <div class="split-2">
          <div class="box">
            <div class="box-hd">Zone Delivery &amp; ETA Residuals</div>
            <div class="scroll-table"><table id="tblAreas"></table></div>
          </div>
          <div class="box">
            <div class="box-hd">Hub Fleet Utilization (60d Mean)</div>
            <div class="scroll-table"><table id="tblRiders"></table></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div id="view-d1-geocoder" class="view">
    <div class="box" style="margin-bottom:16px;">
      <div class="box-hd">
        <span>Interactive Address Normalizer &amp; Landmark Geocoder</span>
        <span class="mono" style="text-transform:none; font-weight:400;">5,450 Lahore OSM POIs + Nominatim</span>
      </div>
      <div class="box-bd">
        <div style="display:grid; grid-template-columns: 260px 1fr auto; gap:8px; margin-bottom:12px;">
          <select id="sampleSelect" onchange="document.getElementById('rawAddrInput').value = this.value;">
            <option value="H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr">Sample: Johar Town (Roman Urdu)</option>
            <option value="Makan 12-A, St#4, Opp Gaddafi Stadium, Glbrg III, Lahore">Sample: Gulberg III</option>
            <option value="Plot# 88, Sec Y, Nr. Sheeba Park, DHA Ph 3, Lhr">Sample: DHA Phase 3</option>
            <option value="Ho# 19, 3 wali gali, Model Town Park k pas, Mdl Twn Blk C">Sample: Model Town</option>
            <option value="H.No 45, Pakki Thatti, Poonch Rd ke samne, Smnbd, Lhr">Sample: Samanabad</option>
          </select>
          <input type="text" id="rawAddrInput" value="H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr" />
          <button class="btn" onclick="runGeocoder()">Geocode</button>
        </div>
        <div class="split-2" style="margin-top:0;">
          <div id="geocodeResultCard" class="res-card">
            <div style="color:var(--muted); font-size:12.5px;">Click Geocode to inspect parsed fields and coordinates.</div>
          </div>
          <div id="livePinMap"></div>
        </div>
      </div>
    </div>
    <div class="split-2" style="margin-top:0;">
      <div class="box">
        <div class="box-hd">
          <span>200-Address Evaluation Map (95.0% &le; 100m, Median 40.6m)</span>
          <a class="raw-link" href="maps/02_address_accuracy_map.html" target="_blank">Standalone</a>
        </div>
        <iframe class="map-canvas" style="height:430px;" src="maps/02_address_accuracy_map.html"></iframe>
      </div>
      <div class="box">
        <div class="box-hd">Error CDF &amp; Confidence Calibration</div>
        <div class="box-bd">
          <img class="fig" src="figures/03_address_accuracy_eval.png" alt="Address accuracy evaluation" />
          <div style="margin-top:10px;">
            <input type="text" id="evalFilter" placeholder="Filter 200 benchmark rows by locality or landmark..." oninput="updateEvalTable()" style="margin-bottom:8px;" />
            <div class="scroll-table" style="max-height:195px;"><table id="tblEval"></table></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div id="view-d1-routing" class="view">
    <div class="split-2" style="margin-top:0;">
      <div class="box">
        <div class="box-hd">
          <span>Straight-Line vs. OSRM Road Trajectories (Lahore Barriers)</span>
          <a class="raw-link" href="maps/00_circuity_detours.html" target="_blank">Standalone</a>
        </div>
        <iframe class="map-canvas" style="height:520px;" src="maps/00_circuity_detours.html"></iframe>
      </div>
      <div style="display:flex; flex-direction:column; gap:16px;">
        <div class="box">
          <div class="box-hd">Circuity Distribution (n = 2,992 OD Pairs &middot; Mean 1.38x, P90 1.61x)</div>
          <div class="box-bd"><img class="fig" src="figures/01_straight_vs_road_distance.png" alt="Circuity plot" /></div>
        </div>
        <div class="box">
          <div class="box-hd">OSMnx Lahore Drivable Graph Breakdown (21,677.2 km)</div>
          <div class="scroll-table" style="max-height:220px;"><table id="tblHighways"></table></div>
        </div>
      </div>
    </div>
  </div>

  <div id="view-d1-h3" class="view">
    <div class="box" style="margin-bottom:16px;">
      <div class="box-hd">Uber H3 Resolution Trade-off Analysis (Lahore WGS84 Latitude)</div>
      <div class="scroll-table"><table id="tblH3"></table></div>
    </div>
    <div class="split-2" style="margin-top:0;">
      <div class="box">
        <div class="box-hd">
          <span>Multi-Resolution Hex Grid (Toggle Res 7 / Res 8 / Res 9 / Hubs / Riders)</span>
          <a class="raw-link" href="maps/01_h3_resolution_comparison.html" target="_blank">Standalone</a>
        </div>
        <iframe class="map-canvas" style="height:480px;" src="maps/01_h3_resolution_comparison.html"></iframe>
      </div>
      <div class="box">
        <div class="box-hd">Cell Edge Length vs. Daily Order Volume</div>
        <div class="box-bd"><img class="fig" src="figures/02_h3_resolution_tradeoff.png" alt="H3 tradeoff" /></div>
      </div>
    </div>
  </div>

  <div id="view-d1-dataset" class="view">
    <div class="split-2" style="margin-top:0;">
      <div class="box">
        <div class="box-hd">Hourly Order Volume: Regular Days vs. Ramadan (30d Window)</div>
        <div class="box-bd">
          <canvas id="hourlyChart" height="185"></canvas>
          <p class="note-text" style="margin-top:12px;">
            Simulated 60 consecutive days (2026-02-15 to 2026-04-15) anchored to 3,457 OSM street dropoff nodes across 15 hubs and 800 riders. Stored in PostgreSQL 16 + PostGIS 3.4 with GIST indexes.
          </p>
        </div>
      </div>
      <div class="box">
        <div class="box-hd">Cross-Sectional Diagnostics</div>
        <div class="box-bd"><img class="fig" src="figures/04_geospatial_eda_summary.png" alt="EDA summary panels" /></div>
      </div>
    </div>
  </div>

  <script>
    let DATA = null, MODELS = null, GAZ = [], EVAL = [];
    let pinMap = null, pinMarker = null;

    const AREAS = {
      "Johar Town": [31.4697, 74.2728], "Gulberg III": [31.5102, 74.3441], "Gulberg II": [31.5245, 74.3492],
      "DHA Phase 5": [31.4622, 74.4085], "DHA Phase 3": [31.4742, 74.3765], "DHA Phase 1": [31.4805, 74.3910],
      "Model Town": [31.4839, 74.3257], "Garden Town": [31.5028, 74.3220], "Faisal Town": [31.4775, 74.3045],
      "Allama Iqbal Town": [31.5124, 74.2845], "Wapda Town": [31.4348, 74.2644], "Township": [31.4508, 74.3095],
      "Shadman": [31.5410, 74.3315], "Samanabad": [31.5355, 74.2980], "Gulshan-e-Ravi": [31.5522, 74.2795],
      "Cantt": [31.5398, 74.3872], "Mughalpura": [31.5695, 74.3665], "Anarkali": [31.5686, 74.3105]
    };

    function setDayMode(mode) {
      document.getElementById('btnModeD2').classList.toggle('active', mode === 'd2');
      document.getElementById('btnModeD1').classList.toggle('active', mode === 'd1');
      document.getElementById('nav-d2').style.display = mode === 'd2' ? 'flex' : 'none';
      document.getElementById('nav-d1').style.display = mode === 'd1' ? 'flex' : 'none';
      const firstBtn = document.querySelector(`#nav-${mode} .nav-btn`);
      const firstView = mode === 'd2' ? 'd2-eta' : 'd1-eda';
      openView(firstView, firstBtn);
    }

    function openView(name, btn) {
      document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
      btn.parentElement.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      document.getElementById('view-' + name).classList.add('active');
      btn.classList.add('active');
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
    }

    function fillTable(id, cols, rows) {
      const el = document.getElementById(id);
      const th = '<thead><tr>' + cols.map(c => `<th class="${c.num ? 'num' : ''}">${c.label}</th>`).join('') + '</tr></thead>';
      const tb = '<tbody>' + rows.map(r => '<tr>' + cols.map(c => `<td class="${c.num ? 'num' : ''}">${r[c.key] ?? ''}</td>`).join('') + '</tr>').join('') + '</tbody>';
      el.innerHTML = th + tb;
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

      // Step 1: Causal upstream Prep-Time LightGBM tree ensemble (`prep_time_lgbm`)
      const xPrep = [
        hp.hub_cat_idx, hubOrdersHr, hp.capacity_orders_hr, reg.hub_load_ratio,
        2150, hr, hrSin, hrCos, 4, 0, isRam, isIftar, 0, 0, isRain
      ];
      const predPrep = predictLgbm(MODELS.prep_p50, xPrep);

      // Step 2: Point ETA & Quantile P50/P90 LightGBM tree ensembles + Mondrian Conformal Offsets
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

      const remDrive50 = Math.max(4.0, p50 - predPrep);
      const remDrive90 = remDrive50 + (p90 - p50) * 0.58;
      const remHalf50 = Math.max(2.0, 0.50 * remDrive50);
      const remHalf90 = remHalf50 + Math.max(2.0, (p90 - p50) * 0.28);
      const gate50 = conf >= 0.60 ? 1.5 : 3.5;
      const gate90 = conf >= 0.60 ? 3.0 : 6.5;

      fillTable('tblLiveStages', [
        { key: 'stage', label: 'Order Milestone' },
        { key: 'elapsed', label: 'Elapsed', num: true },
        { key: 'rem_p50', label: 'Rem P50', num: true },
        { key: 'rem_p90', label: 'Rem P90', num: true },
        { key: 'banner', label: 'Live App Banner' }
      ], [
        { stage: '1. Order Placed', elapsed: '0.0m', rem_p50: p50.toFixed(1) + 'm', rem_p90: p90.toFixed(1) + 'm', banner: formatBanner(p50, p90, isRain === 1) },
        { stage: '2. Prep Completed (Pickup)', elapsed: predPrep.toFixed(1) + 'm', rem_p50: remDrive50.toFixed(1) + 'm', rem_p90: remDrive90.toFixed(1) + 'm', banner: formatBanner(remDrive50, remDrive90, isRain === 1) },
        { stage: '3. En-Route (50% Distance)', elapsed: (predPrep + 0.5 * remDrive50).toFixed(1) + 'm', rem_p50: remHalf50.toFixed(1) + 'm', rem_p90: remHalf90.toFixed(1) + 'm', banner: `${Math.round(remHalf50)}\u2013${Math.ceil(remHalf90)} min away` },
        { stage: '4. Arriving at Street (<300m)', elapsed: Math.max(predPrep + 1.0, p50 - gate50).toFixed(1) + 'm', rem_p50: gate50.toFixed(1) + 'm', rem_p90: gate90.toFixed(1) + 'm', banner: conf >= 0.60 ? `Arriving in ${gate50|0}\u2013${gate90|0} min` : `Nearby (${gate50|0}\u2013${gate90|0}m \u00b7 phone alert)` }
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

      // Build exact 21-feature vector for `cod_risk_lgbm_calibrated` + IsotonicRegression
      const xCod = [
        val, val > 4500 ? 1 : 0, conf, conf < 0.50 ? 1 : 0,
        etaP50, etaP90, etaSpread, promisedEta, delayP50, delayP90,
        roadKm, circ, orderHour, isLateNight, isRain, 0, 0, 0,
        hubLoad, hp.hex_hist_cod_refusal_rate, hp.area_cat_idx
      ];
      const rawMargin = predictLgbm(MODELS.cod_clf, xCod);
      const rawScore = 1.0 / (1.0 + Math.exp(-rawMargin));
      const prob = interpIsotonic(rawScore, MODELS.cod_isotonic.x, MODELS.cod_isotonic.y);

      let tier = 'LOW', color = '#15803d', action = 'Standard Frictionless COD Dispatch';
      if (prob >= 0.17) {
        tier = 'CRITICAL'; color = '#b91c1c';
        action = 'Require Partial/Full Prepayment (JazzCash/Card) or Call-Center Verification';
      } else if (prob >= 0.11) {
        tier = 'HIGH'; color = '#c2410c';
        action = 'Offer PKR 100 Instant Prepayment Discount or Better Off-Peak Time Slot';
      } else if (prob >= 0.06) {
        tier = 'MEDIUM'; color = '#b45309';
        action = 'Send Automated WhatsApp OTP Confirmation + Live GPS Pin Check';
      }

      document.getElementById('outCodProb').textContent = (prob * 100).toFixed(1) + '% Refusal Risk';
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

      // Run real trained `prep_time_lgbm` (P50) & `prep_time_jit_q38_lgbm` (P38) trees!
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
      document.getElementById('outJitWait').textContent = `${jitWait.toFixed(1)} min`;
    }

    // ---------------- DAY 1 FUNCTIONS ----------------
    function selectLayer(idx) {
      const item = DATA.eda_maps[idx];
      document.querySelectorAll('.layer-item').forEach((el, i) => {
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
      const barColor = conf >= 0.75 ? '#15803d' : (conf >= 0.55 ? '#b45309' : '#b91c1c');
      const srcLabels = {
        'nominatim+osm_verified': 'Nominatim + OSM Gazetteer Verified',
        'osm_landmark_gazetteer': 'Lahore OSM Landmark Gazetteer',
        'nominatim': 'OpenStreetMap Nominatim',
        'area_centroid': 'Locality Centroid Fallback'
      };

      document.getElementById('geocodeResultCard').innerHTML = `
        <div class="conf-row">
          <div>
            <div style="font-size:11px; text-transform:uppercase; color:var(--muted); letter-spacing:0.04em;">Confidence &amp; Resolution Tier</div>
            <div class="mono" style="font-size:14px; font-weight:600;">${confPct}% &middot; <span style="font-family:'IBM Plex Sans',sans-serif; font-weight:500; font-size:12.5px;">${srcLabels[src] || src}</span></div>
          </div>
          <div class="conf-bar-bg" style="max-width:140px;">
            <div class="conf-bar-fill" style="width:${confPct}%; background:${barColor};"></div>
          </div>
        </div>
        <div>
          <div style="font-size:11px; text-transform:uppercase; color:var(--muted); letter-spacing:0.04em; margin-bottom:2px;">Normalized Address</div>
          <div style="font-size:13px; font-weight:500;">${norm}</div>
        </div>
        <div class="parsed-grid">
          <div class="parsed-cell"><span class="pk">House</span><span class="pv">${payload.parsed.house || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Street</span><span class="pv">${payload.parsed.street || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Block</span><span class="pv">${payload.parsed.block || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Area</span><span class="pv">${payload.parsed.area || '—'}</span></div>
          <div class="parsed-cell"><span class="pk">Landmark</span><span class="pv">${payload.parsed.landmark || '—'}</span></div>
        </div>
        <ul class="kv-list" style="border-top:1px solid #e7e7e2; padding-top:6px;">
          <li><span class="k">Matched OSM Feature</span><span class="v">${payload.matched_poi || 'Area Centroid'}</span></li>
          <li><span class="k">WGS84 Coordinates</span><span class="v">${payload.lat.toFixed(6)}, ${payload.lon.toFixed(6)}</span></li>
        </ul>
        <details class="raw-json">
          <summary>View raw JSON payload</summary>
          <pre class="code-block">${JSON.stringify(payload, null, 2)}</pre>
        </details>
      `;

      if (pinMap) {
        pinMap.setView([lat, lon], 15);
        if (pinMarker) pinMap.removeLayer(pinMarker);
        pinMarker = L.marker([lat, lon]).addTo(pinMap)
          .bindPopup(`<div class="mono" style="font-size:12px;">${+lat.toFixed(5)}, ${+lon.toFixed(5)}<br>conf=${conf} (${src})</div>`)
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

    async function init() {
      const [sRes, mRes, gRes, eRes] = await Promise.all([
        fetch('data/summary.json'),
        fetch('data/models.json'),
        fetch('data/gazetteer.json'),
        fetch('data/eval_200.json')
      ]);
      DATA = await sRes.json();
      MODELS = await mRes.json();
      GAZ = await gRes.json();
      EVAL = await eRes.json();

      // Populate Day 2 Tables
      fillTable('tblEtaModels', [
        { key: 'model', label: 'Estimator' },
        { key: 'mae_mins', label: 'MAE (m)', num: true },
        { key: 'rmse_mins', label: 'RMSE', num: true },
        { key: 'pct_within_5m', label: 'Within ±5m %', num: true },
        { key: 'rain_mae_mins', label: 'Rain MAE', num: true },
        { key: 'messy_addr_mae_mins', label: 'Messy MAE', num: true },
        { key: 'multistop_mae_mins', label: 'Multi-Stop MAE', num: true }
      ], DATA.d2_eta_models);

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
        { key: 'seasonal_naive_168h_wape_pct', label: 'Naive 168h WAPE %', num: true },
        { key: 'lightgbm_wape_pct', label: 'LightGBM WAPE %', num: true },
        { key: 'wape_reduction_vs_naive24_pct', label: 'Gain %', num: true }
      ], DATA.d2_demand_wape);

      fillTable('tblCodTiers', [
        { key: 'risk_tier', label: 'Tier' },
        { key: 'orders_count', label: 'Orders', num: true },
        { key: 'mean_pred_prob_pct', label: 'Pred Risk %', num: true },
        { key: 'empirical_refusal_rate_pct', label: 'Actual Refusal %', num: true },
        { key: 'share_of_all_refusals_pct', label: 'Refusals Caught %', num: true },
        { key: 'recommended_action', label: 'Operational Intervention' }
      ], DATA.d2_cod_tiers);

      updateEtaSim();
      updateCodSim();
      updatePrepSim();

      // Populate Day 1 Elements
      document.getElementById('layerList').innerHTML = DATA.eda_maps.map((m, i) => `
        <label class="layer-item ${i === 0 ? 'selected' : ''}" onclick="selectLayer(${i})">
          <input type="radio" name="edaLayer" ${i === 0 ? 'checked' : ''} />
          <span>${m.title}</span>
        </label>
      `).join('');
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

      new Chart(document.getElementById('hourlyChart').getContext('2d'), {
        type: 'line',
        data: {
          labels: Array.from({length: 24}, (_, i) => `${String(i).padStart(2, '0')}:00`),
          datasets: [
            { label: 'Regular (30d)', data: DATA.hourly_regular, borderColor: '#141413', borderWidth: 1.8, pointRadius: 2, tension: 0.2 },
            { label: 'Ramadan (30d)', data: DATA.hourly_ramadan, borderColor: '#1d4ed8', borderWidth: 1.8, borderDash: [4, 3], pointRadius: 2, tension: 0.2 }
          ]
        },
        options: {
          plugins: { legend: { labels: { color: '#141413', font: { family: 'IBM Plex Sans', size: 12 } } } },
          scales: {
            x: { ticks: { color: '#5c5c58', font: { family: 'IBM Plex Mono', size: 10 } }, grid: { color: '#ecece8' } },
            y: { ticks: { color: '#5c5c58', font: { family: 'IBM Plex Mono', size: 10 } }, grid: { color: '#ecece8' } }
          }
        }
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
    (out_dir / "data").mkdir(parents=True)

    for mp in MAPS_D1.glob("*.html"):
        shutil.copy2(mp, out_dir / "maps" / mp.name)
    for fp in FIGS_D1.glob("*.png"):
        shutil.copy2(fp, out_dir / "figures" / fp.name)
    for fp2 in FIGS_D2.glob("*.png"):
        shutil.copy2(fp2, out_dir / "figures_d2" / fp2.name)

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
            {"title": "Order Density (H3 Res-8)", "file": "03_order_density_heatmap.html", "insight": ins["1_order_heatmap_insight"]},
            {"title": "Delivery Duration by Area", "file": "04_delivery_time_by_area.html", "insight": ins["2_delivery_time_by_area_insight"]},
            {"title": "Late SLA & COD Refusals", "file": "05_late_and_cod_refusal_hotspots.html", "insight": ins["3_late_and_cod_refusal_insight"]},
            {"title": "Hub Rider Utilization", "file": "06_rider_utilization.html", "insight": ins["4_rider_utilization_insight"]},
            {"title": "Peak Supply vs. Demand", "file": "07_peak_supply_vs_demand.html", "insight": ins["5_peak_supply_vs_demand_insight"]},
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

Unified Capstone workbench integrating Day 1 (Spatial Foundation, OSRM Routing, H3 Grid, Pakistani Address Geocoder, 60d PostGIS Log) and Day 2 (Point & Quantile ETA, 24h H3 Demand Forecasting, COD Refusal Risk + SHAP, and Prep-Time JIT Dispatch).
"""
    (out_dir / "README.md").write_text(readme_card, encoding="utf-8")
    print(f"[Live Portal] Built unified Day 1 + Day 2 workbench at {out_dir}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "live_portal"
    build_portal(target)
