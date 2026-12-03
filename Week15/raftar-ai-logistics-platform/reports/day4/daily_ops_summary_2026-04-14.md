# RaftarExpress — Automatic Daily Operations Brief (2026-04-14)

**Operating Regime:** Standard Operational Day

## 1. Citywide Headline KPIs (15 Hubs · 800 Riders)
- **Total Orders Processed:** `22,682`
- **On-Time SLA Compliance:** `99.23%` (Late Rate: `0.77%`)
- **Delivery Duration:** Mean `20.13 min` · P90 `27.5 min`
- **Mean Prep Queue / Road Distance:** `9.73 min` prep · `4.49 km` linehaul
- **COD Doorstep Refusals:** `1,024` orders (`PKR 2,816,782` gross GMV exposed)

## 2. Top Hotspot Hubs Requiring Dispatch Intervention
| Hub ID | Zone | Orders | Late % | Mean ETA (m) | Prep Wait (m) | Traffic Mult | COD Refusal % |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `HUB_GRV` | Gulshan-e-Ravi | 685 | **2.04%** | 24.3 | 9.4 | 1.36x | 12.59% |
| `HUB_DH5` | DHA Phase 5 | 2,129 | **1.6%** | 23.9 | 9.8 | 1.37x | 2.37% |
| `HUB_SHD` | Shadman | 1,180 | **1.19%** | 18.3 | 9.3 | 1.36x | 6.2% |
| `HUB_AIT` | Allama Iqbal Town | 1,875 | **0.96%** | 17.2 | 9.7 | 1.36x | 6.94% |

## 3. Automated Next-Shift Prescriptions
1. **Proactive RL Rider Pre-Staging:** `Gulshan-e-Ravi (HUB_GRV)` recorded the highest late rate (`2.04%`, prep `9.4m`, traffic `1.36x`), while `Mughalpura (HUB_MGH)` ran at `0.0%` late. Pre-stage `6` riders from central surplus hubs 30 min prior to tomorrow's peak.
2. **Pre-Dispatch COD Gate:** Enforce automated WhatsApp OTP / JazzCash PKR 100 discount on `HIGH`/`CRITICAL` COD baskets to recover ~60% of today's `PKR 2,816,782` refused COD exposure.
3. **OR-Tools Rolling VRP + P38 JIT Hold:** Keep 5-minute multi-drop chaining active during peak hours to trim deadhead km and hub counter idle time.