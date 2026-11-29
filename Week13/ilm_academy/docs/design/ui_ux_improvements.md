# UI/UX improvement plan

**How this plan was made.** All 15 screens were captured from the running app on 2026-11-29:
student and teacher, desktop (1440 px) and phone (390 px). Every problem below was seen in those
screenshots. Nothing here is a general best-practice list.

The base is sound. The first plan (`ui_ux_plan.md`) gave a calm, honest look: one ink colour,
one teal accent, real numbers and no filler. Keep that. The problems are about **shape, not
style**:

- the screens are **long lists of identical rows**;
- the most important screen, the exercise, **wastes most of its space**;
- several numbers are **shown the way the model sees them**, not the way a student would say them.

---

## 1. What to keep

- The palette, IBM Plex, thin borders, and no gradients or emoji.
- Openings that state a fact: "Ali, 32 days to finish at 30 min a day".
- **Next**, as one clear action at the top of Today.
- The review queue's side-by-side code with matching lines marked. It is the best screen in the
  app.
- Captions that name their source ("Source: reports/…"), and labels that never rely on colour
  alone.

## 2. What is wrong, by screen (from the screenshots)

### Bugs: fix first, under an hour each

| # | screen | problem | cause |
|---|---|---|---|
| B1 | Impact → A/B test | the text touches the box border | `.panel` has no padding rule |
| B2 | Practice list | descriptions cut mid-sentence: "…followed by the name, e.g", "…// 10 (no st" | `first_line` splits on ". ", which breaks at "e.g." |
| B3 | Exercise, phone | **Run tests** wraps onto two lines; "Saved on this device 10:56 AM" wraps too | the bar is too narrow for a full label |
| B4 | Question | "Getting there (P(known) 0.56)" | a model number shown to a student |
| B5 | Login, Check, Send | disabled buttons are pale teal that looks like a working button | the disabled style is opacity only |

### Student

| screen | what the screenshot shows | why it matters |
|---|---|---|
| **Today** | the content uses 840 of 1,200 px; the right side is empty. "18 · 1.6 h" has no label. Mastery is one grey line, "3 of 65 concepts mastered" | Today should make progress felt, but here it is a sentence |
| **Path** | **62 identical rows**, about 4,000 px tall. The bars are tiny; "Open" appears on only some rows, with no visible reason | nobody scrolls 4,000 px; the shape of the journey (which units are done, which is now) is invisible |
| **Practice** | 60 exercises in one long list, with no done / not done and no filter | a student cannot see what they have finished |
| **Exercise** (desktop) | the task column is **80% empty** below the one example. The editor is a big white box. The **result area is a strip at the bottom**, where the feedback (the best part) gets the least room | the screen where students spend most of their time is the weakest |
| **Exercise + tutor** | four columns: menu, task, code, tutor. The task wraps to 3 lines per sentence; the hint ladder chips are tiny | the tutor squeezes the work instead of sitting beside it |
| **Question** | a narrow card on a wide empty page; "Level 2" with no meaning attached | fine on a phone, empty on a laptop |

### Teacher

| screen | what the screenshot shows | why it matters |
|---|---|---|
| **Class overview** | the heatmap's 65 rotated labels are hard to read, and all 8 sections look almost the same | the eye cannot find the one column that matters |
| **At risk** | **203 rows**, each saying "Mark contacted", and the same action sentence repeated 150 times | a teacher with 20 minutes cannot triage 203 rows; the repetition hides the differences |
| **Review queue** | list items wrap to 3 lines ("Submission s01 and Submission s04 / iterating_lists-03"). The decision buttons all look alike, with no shortcut | fine for 5 items, slow for 41 |
| **Impact** | a long report of paragraphs and tables. The headline numbers are inside sentences | it is read once, not used, so it is fine as a report; it just needs a summary at the top |

## 3. References: what to borrow, and what not

The patterns are taken from products that solve the same problem, adapted to our content. No
screens are copied.

| pattern | seen in | use it for | do NOT copy |
|---|---|---|---|
| **A skill map per unit:** small squares, one per skill, filled by level | Khan Academy's course mastery view | Path: one row of squares per lecture instead of 62 rows | the points, badges and avatar system |
| **Mastery in words, in 4 steps** (attempted → familiar → proficient → mastered) | Khan Academy | replace "P(known) 0.56" and "Getting there" with one consistent 4-step scale everywhere | — |
| **Task, editor and results as one workspace;** the results are a list of tests, each pass or fail with its call | Exercism (Instructions / Tests / Results), LeetCode's test-result console | Exercise: the results get real space, each test is its own row | competitive features: rankings, acceptance rates, "beats 95%" |
| **Run vs Submit** | Boot.dev, LeetCode | "Run examples" (fast, visible tests only) vs "Submit" (all tests, the mark) | — |
| **A help panel that opens over the task, not beside the code** | Exercism's "Get help" | Tutor: open it on the task's side, keep the editor full width | a chat bubble floating over everything |
| **"Continue where you left off"** | Codecademy, Brilliant | Today: the last exercise, with its last mark | streak flames and guilt notifications |
| **Triage inbox:** group by reason, keyboard j/k and 1/2/3, "done" collapses the item | Linear's Inbox, Gmail | At risk and Review queue | — |
| **Diff review with "viewed" ticks** | GitHub pull-request review | Review queue: mark a pair as looked at; jump to the next with j | — |
| **KPI tiles with a small trend and a comparison** | Stripe Dashboard | Class overview: "Active this week 603 (↓ 4% vs last week)" | decorative charts with no question behind them |
| **One idea per screen on a phone** | Brilliant | Question on a phone: full-width options, a sticky Check button | illustrations, mascots |

## 4. The redesign, screen by screen

### 4.1 Today: "what now, and how far have I come"

```
Ali, 32 days to finish at 30 min a day
───────────────────────────────────────────────────────────────────────────────
NEXT                                              │ YOUR PROGRESS
┌──────────────────────────────────────────────┐ │ ▣▣▣□□□□□□□□□□□□□□□□□  3 of 65
│ Strings · CS50P Lecture 0       ~26 min [Start]│ │ Lecture 0  ■■□□□□□□□□
└──────────────────────────────────────────────┘ │ Lecture 1  ■□□□□□
CONTINUE                                          │ Lecture 2  ■■■□□□□□□
  largest · last run 4/10 · 2 h ago     [Open]    │ …
QUICK CHECKS · 18 · about 1.6 hours in total      │ Weakest: String methods,
  Running a program & print   4 min    [Check]    │ match statement
  …                                               │
```

- A **right column** with the compact skill map (from the Path), so the empty half becomes
  progress.
- **Continue**: the last exercise opened, with its last mark.
- "18 · 1.6 h" → "18 quick checks · about 1.6 hours in total".
- On a phone, the right column moves below Next.

### 4.2 Path: a map, not a list

- **Collapsed by default:** one row per lecture (10 rows, not 62). Each row shows the lecture
  name, a strip of concept squares, "4 of 16 mastered" and the time left. The current lecture is
  open.
- **Inside an open lecture:** the concept rows as now, with the status in the 4-step scale, and
  **one action button whose label says why**: "Start" (ready), "Check" (probably known),
  "Locked: after Strings" (shown, not hidden).
- Tapping a square opens that concept.

### 4.3 Practice: a list with state

- A status per exercise: not started · tried (best mark) · passed. A filter: All · Not started ·
  Tried · Passed.
- Group by lecture, as now, but **collapse the lectures** that are complete.
- Fix B2: show the stem's first sentence properly, cut at a word boundary.

### 4.4 Exercise: the workspace (the biggest change)

Desktop:

```
┌───────────────────────────┬──────────────────────────────────────────────────┐
│ largest  · Level 3        │ def largest(nums):                               │
│ Loops · CS50P Lecture 2   │     best = nums[0]                               │
│                           │     …                                            │
│ Write largest(nums) that  │                                                  │
│ returns the largest …     ├──────────────────────────────────────────────────┤
│ Rule: don't use max()     │ [Run examples]  [Submit]       Saved · 10:56     │
│                           ├──────────────────────────────────────────────────┤
│ EXAMPLES                  │ RESULT  4/10 · rule broken                       │
│ largest([3,9,2]) → 9      │ ✓ largest([3, 9, 2]) → 9                         │
│ + 5 hidden tests          │ ✓ 5 hidden tests passed                          │
│                           │ ✗ Rule: uses max(), write the loop yourself       │
│ STUCK?                    │ NEXT STEP  Replace max() with a loop that …      │
│ [Get a hint 1/4]          │ Lecture 2 at 41:10 ▸                             │
└───────────────────────────┴──────────────────────────────────────────────────┘
```

- **Two columns, not three.** The left one holds the task, the examples and the hint ladder.
  The right one holds the editor above the results, which take at least 40% of the height after
  a run.
- **Results as rows**, one per test, with a tick or cross **and** a word. Hidden tests are
  grouped ("5 hidden tests passed", or "2 of 5 hidden tests: wrong value").
- **Run examples vs Submit**: Run examples checks the visible tests in about a second; Submit
  gives the mark.
- **The hint ladder stays in the task column.** It is about the task, and the editor keeps its
  width. The full tutor chat opens as an overlay drawer, not a fourth column.
- **Keyboard:** Ctrl+Enter runs, Ctrl+Shift+Enter submits. Show both in the button tooltips.
- **Phone:** keep the Task / Code / Result tabs. The bottom bar shows **"Run"** with an icon, so
  it fits on one line (B3). Put a badge on the Result tab when there is a new result.

### 4.5 Question

- On a laptop, a two-column card: the code and the question on the left, the options on the
  right.
- After **Check**: the explanation and "the program really prints" appear in place, with
  **Next** as the only primary button.
- Mastery in the 4-step scale ("Familiar → Proficient"), never P(known) (B4).

### 4.6 Teacher: Class overview

- **KPI tiles get a trend:** "603 active (↓ 4% vs week 2)". Each tile is a link: "76 high
  risk" opens At risk filtered to High.
- **Heatmap:**
  - group concepts by lecture, with the lecture names as column groups instead of 65 rotated
    labels;
  - hovering or tapping a cell shows the concept name and the value;
  - a toggle "show only concepts below 40%" makes the problem columns stand out.

### 4.7 Teacher: At risk, a triage inbox

- **Group by reason** (Inactive 150 · Struggling 45 · Pace 8). Each group has **one** action
  sentence in its header, not one per row.
- **Compact rows:** student, section, last answer, last 10, and a checkbox to contact.
  **Bulk action:** "Send the reminder to the 12 selected".
- **Keyboard:** j/k to move, x to select, c to mark contacted.
- **Default view:** High risk, not yet contacted. "All 203" is one click away.

### 4.8 Teacher: Review queue

- One-line list items: `s01 ↔ s04 · largest · 1.00`, with the exercise name, not its id.
- **Decision buttons:**
  - keyboard 1 / 2 / 3, shown on the buttons;
  - after a decision, move to the next open item automatically;
  - an "Undo" toast for 10 seconds.
- A progress line: "12 of 41 reviewed today".

### 4.9 Teacher: Impact

- A **summary strip** at the top: 4 numbers (dropout −11 pts simulated, grading kappa 0.92,
  24/24 attacks contained, about 108 teacher hours a week). Each links to its section.
- Leave the rest as a report: it is read once. Fix B1.

## 5. Rules that keep it from looking AI-made (additions to `ui_ux_plan.md` §0)

| avoid | do instead |
|---|---|
| a dashboard of equal cards because there is space | let the content decide: a map for the path, a workspace for code, an inbox for triage |
| repeating the same sentence in every row | say it once in the group header |
| progress as a percentage in a sentence | a visible map the student can point at |
| icons on every label | icons only where they speed recognition: menu, run, tick and cross |
| "AI-powered" tags, sparkle icons ✨ on the tutor | call it "Tutor", and say what it does: "Hints, not solutions" |
| fake activity ("Sara just completed…") | only the student's own real data |
| a celebration modal for every pass | one quiet line: "All tests pass", plus the next step |

## 6. Phases

| phase | what | effort | when |
|---|---|---|---|
| **1. Bugs** | B1-B5 | half a day | **done 2026-11-29**, checked on fresh screenshots |
| **2. Exercise workspace** | 4.4: two columns, results as rows, Run vs Submit, hint ladder in the task column, shortcuts | 2 days | **done 2026-11-29**: checked on screenshots (desktop and phone); task rules come from the grader's own parser |
| **3. Path and Today** | 4.1 to 4.3: the skill map, collapsed lectures, the 4-step scale, Continue, Practice status | 2 days | **done 2026-11-29**: one `GET /api/me/progress` (live mastery from app answers); "Mastered" now only from the mastery rule, which fixed Path (11) disagreeing with Today (3) |
| **4. Teacher triage** | 4.6 to 4.8: grouped At risk with keyboard and bulk actions, faster review | 1.5 days | **done 2026-11-29**: contacted marks moved from the browser to the server; review Undo; trends vs week 2 from the same simulator snapshot |
| **5. Polish** | Question layout, the Impact summary strip, skeleton states checked on slow 3G, an accessibility pass (focus order, screen-reader labels on squares) | 1 day | **done 2026-11-29**: slow 3G (cold cache) Today 11.5 s → 4.4 s, exercise 21.5 s → 9.3 s, overview 10.5 s → 4.4 s after gzip + immutable asset caching + a loading line; accessibility-tree audit of 11 pages: one unnamed control (the code editor) fixed, editor focus ring restored; one h1 and no heading skips on every page |

**API additions, all small:**

- Phase 2: `POST /api/submissions?mode=examples` (visible tests only).
- Phase 3: `GET /api/me/exercises/status` (best mark per exercise, from the submissions table
  that already exists).
- Phase 4: the KPI trends need a week-2 snapshot in `classroom.build`. The simulator already has
  every week.

## 7. How to tell it worked

**Five-minute hallway test** with 3 students and 1 teacher, before and after:

| task | measured |
|---|---|
| "Find what you should do next" | seconds |
| "Fix this failing exercise" | runs needed, and whether they read the next step |
| "Contact today's most urgent students" (teacher) | minutes for 10 students |

**From the app's own logs**, with no new tracking:

- time from opening an exercise to the first run;
- the share of runs after which the student changed the line the next step named;
- review items decided per minute.
