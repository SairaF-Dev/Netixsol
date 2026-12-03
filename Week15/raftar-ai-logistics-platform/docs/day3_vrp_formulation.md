# Day 3 Task 1: Mathematical VRP Formulation, Variants & NP-Hardness

## 1. Operational Context at RaftarExpress (Lahore)
A single motorbike rider departing a Lahore dark-store hub with **18 parcels**, **3 express customers requiring delivery before 13:00**, and a **25 kg bag capacity limit** must sequence stops over an **asymmetric directed street graph** (where Lahore Canal U-turns, one-way service lanes, and railway bridges mean $d_{ij} \neq d_{ji}$). Scaling across **800 riders and 15 hubs** requires solving a rich **Multi-Depot Capacitated Pickup-and-Delivery Problem with Time Windows, Shifts, and Breaks (MD-PDPTW)**.

---

## 2. Mixed-Integer Linear Programming (MILP) Formulation

### 2.1 Sets & Indices
- $K = \{1, \dots, m\}$: Set of available fleet riders ($m \le 800$). Each rider $k \in K$ starts at origin depot/base $o(k)$ and ends at return node $d(k)$.
- $N_C$: Set of customer / pickup-delivery request nodes ($|N_C| = n$).
- $P \subset N_C \times N_C$: Set of paired merchant-pickup and customer-dropoff requests $(p, f) \in P$ where $p$ must precede $f$ on the same vehicle.
- $V = N_C \cup \{o(k), d(k) : k \in K\}$: Complete vertex set on directed road graph $G = (V, A)$.

### 2.2 Parameters
- $d_{ij} \ge 0$: Asymmetric OSRM road distance (km) from node $i$ to node $j$.
- $\tau_{ij} \ge 0$: Expected road travel duration (minutes) on arc $(i, j)$, incorporating time-of-day traffic.
- $s_i \ge 0$: Doorstep / counter service duration at node $i$ (e.g., $1.5\text{ min}$ for high-confidence geocodes, $4.0\text{ min}$ for low-confidence messy addresses).
- $w_i \in \mathbb{R}$: Net parcel weight change at node $i$ ($w_i > 0$ when loaded at hub/pickup; $w_i < 0$ or cumulative delivery demand $w_i > 0$ bounded by $Q_k = 25\text{ kg}$).
- $[e_i, l_i]$: Customer service time window (e.g., $l_i = 13\text{:}00$ for the 3 priority pre-1 PM orders).
- $H_k$: Maximum shift duration for rider $k$ (e.g., $480\text{ min}$).
- $c_{\text{km}}, c_{\text{min}}, \lambda_{\text{late}}, \lambda_{\text{span}}, M_{\text{drop}}$: Cost weights for fuel/maintenance per km, rider time, SLA lateness, max-route span (workload fairness), and unserved order penalty.

### 2.3 Decision Variables
- $x_{ijk} \in \{0, 1\}$: $1$ if rider $k$ traverses road arc $(i, j) \in A$, $0$ otherwise.
- $y_i \in \{0, 1\}$: $1$ if request $i \in N_C$ is left unassigned (held for next rolling wave), $0$ if served.
- $t_{ik} \ge 0$: Continuous service start time (minutes from shift start) of rider $k$ at node $i$.
- $q_{ik} \in [0, Q_k]$: Continuous motorbike load (kg) on rider $k$ immediately after visiting node $i$.
- $\delta_i \ge 0$: Soft SLA tardiness (minutes past $l_i$) for non-strict stops.
- $z_{\max} \ge 0$: Maximum route duration across all active riders (fairness span auxiliary variable).

### 2.4 Objective Function
Minimize total operational distance cost, active travel time, SLA tardiness penalties, cross-rider workload disparity, and unassigned order penalties:

$$\min \sum_{k \in K} \sum_{(i,j) \in A} \left( c_{\text{km}} d_{ij} + c_{\text{min}} \tau_{ij} \right) x_{ijk} + \lambda_{\text{late}} \sum_{i \in N_C} \delta_i + \lambda_{\text{span}} z_{\max} + M_{\text{drop}} \sum_{i \in N_C} y_i$$

### 2.5 Constraints

1. **Customer Visit / Disjunction Assignment** (each stop served by at most one rider, or penalized via $y_i$):
   $$\sum_{k \in K} \sum_{j : (i,j) \in A} x_{ijk} + y_i = 1 \quad \forall i \in N_C$$

2. **Depot Departure, Return & Flow Conservation**:
   $$\sum_{j} x_{o(k), j, k} = 1, \quad \sum_{i} x_{i, d(k), k} = 1 \quad \forall k \in K$$
   $$\sum_{i : (i,h) \in A} x_{ihk} - \sum_{j : (h,j) \in A} x_{hjk} = 0 \quad \forall h \in N_C, \forall k \in K$$

3. **Time Propagation & Subtour Elimination** (with Big-$M$, naturally eliminating disconnected cycles whenever $\tau_{ij} + s_i > 0$):
   $$t_{jk} \ge t_{ik} + s_i + \tau_{ij} - M(1 - x_{ijk}) \quad \forall (i,j) \in A, \forall k \in K$$

4. **Hard & Soft Time Windows**:
   $$e_i \le t_{ik} \le l_i \quad \forall i \in N_{\text{strict}} \quad (\text{e.g., must serve before 13:00})$$
   $$e_i \le t_{ik} \le l_i + \delta_i \quad \forall i \in N_C \setminus N_{\text{strict}}$$

5. **Motorbike Weight Capacity (`25 kg` Limit)**:
   $$q_{jk} \ge q_{ik} + w_j - Q_k(1 - x_{ijk}) \quad \forall (i,j) \in A, \forall k \in K$$
   $$0 \le q_{ik} \le Q_k = 25\text{ kg} \quad \forall i \in V, \forall k \in K$$

6. **Pickup-and-Delivery Precedence & Same-Rider Coupling (`PDPTW`)**:
   $$\sum_{j} x_{pjk} - \sum_{j} x_{fjk} = 0 \quad \text{and} \quad t_{pk} + s_p + \tau_{pf} \le t_{fk} \quad \forall (p, f) \in P, \forall k \in K$$

7. **Shift Horizon, Breaks & Workload Fairness Span**:
   $$t_{d(k), k} - t_{o(k), k} \le H_k, \quad z_{\max} \ge t_{d(k), k} - t_{o(k), k} \quad \forall k \in K$$
   Mandatory break interval $B_k = [\beta_k, \beta_k + L_{\text{break}}] \subseteq [e_{\text{prayer}}, l_{\text{prayer}}]$ does not overlap any active arc traversal or service interval $[t_{ik}, t_{ik} + s_i]$.

---

## 3. Taxonomy of VRP Variants in Last-Mile Logistics

| Variant | Defining Constraints Added | Concrete RaftarExpress Lahore Use Case |
| :--- | :--- | :--- |
| **TSP** | $m = 1$ vehicle, $Q = \infty$, no time windows | Sequencing a single rider's bag of standard non-urgent e-commerce parcels |
| **CVRP** | Multiple vehicles $m \ge 1$ + finite capacity $Q_k = 25\text{ kg}$ | Splitting heavy grocery/parcel waves across bikes without exceeding `25 kg` rack limits |
| **VRPTW** | Adds customer windows $[e_i, l_i]$ + shift caps $H_k$ | Serving the 3 pre-1:00 PM corporate/express customers & Pre-Iftar Ramadan deadlines |
| **PDPTW** | Adds paired $(p, f)$ same-rider coupling & precedence $t_p < t_f$ | Point-to-point restaurant food or pharmacy pickups interleaved with dark-store drops |
| **MDVRP** | Multiple origin depots $\{o(k)\}$ across the city | Jointly dispatching across RaftarExpress's 15 Lahore hubs (Gulberg, Johar Town, DHA, etc.) |

---

## 4. Why VRP Is NP-Hard (Formal Proof & Combinatorial Scale)

### 4.1 Polynomial-Time Reduction from TSP / Hamiltonian Cycle
To prove the decision version of VRP (*"Does there exist a set of feasible routes of total cost $\le B$?"*) is **NP-hard**, restrict VRP to the special case:
- Single rider ($m = 1$),
- Unbounded bike capacity ($Q_1 = \infty$, $w_i = 0$),
- Unconstrained time windows ($e_i = 0, l_i = \infty$, $s_i = 0$),
- Zero drop allowed ($M_{\text{drop}} = \infty$).

Under this restriction (constructible in $O(1)$ time), VRP reduces identically to the **Traveling Salesperson Problem (TSP)** on directed graph $G$. Since **Hamiltonian Cycle** (Karp, 1972) reduces in polynomial time to TSP by setting $d_{ij} = 1$ for $(i,j) \in E$ and $d_{ij} = 2$ otherwise with budget $B = |V|$, TSP is NP-complete (and optimization TSP is NP-hard). Because a polynomial-time exact algorithm for CVRP, VRPTW, PDPTW, or MDVRP would immediately solve TSP in polynomial time, **every VRP variant above is strongly NP-hard** (in fact, even checking *feasibility* of single-vehicle VRPTW with hard time windows `[e_i, l_i]` is **NP-complete**—Savelsbergh, 1985!).

### 4.2 Practical Combinatorial Explosion in Lahore
- **Single Rider, 18 Parcels**: There are $18! = 6,402,373,705,728,000 \approx \mathbf{6.4 \times 10^{15}}$ possible stop permutations. Even evaluating $10^9$ tours per second would take **74 days** for just **one** rider!
- **800 Riders, ~4,000 Peak-Wave Parcels**: Partitioning $n$ orders across $m$ capacitated riders and ordering each tour scales as $\binom{n + m - 1}{m - 1} \cdot \frac{n!}{m!} \gg 10^{10,000}$ states.
- **Why Metaheuristics (`OR-Tools Guided Local Search`) Win**: Exact branch-and-cut/price solvers stall beyond ~75–100 nodes under tight real-time dispatch budgets (`< 5 seconds`). Constructive heuristics (`PATH_CHEAPEST_ARC` / `SAVINGS`) followed by **Guided Local Search (`GLS`)** (`2-opt`, `Or-opt`, `Relocate`, `Cross-exchange` with dynamic feature penalties to escape local minima) reach within **1%–3% of global optimality in seconds**.
