# User research: 3 personas

The brief allows 3 detailed personas instead of interviews. **These people are fictional.** They are
built from how small Pakistani shops commonly work (WhatsApp/Instagram orders, paper notebooks, cash,
supplier bills on paper), not from interviews. They match the three demo shops in the synthetic data, so
every feature can be shown with "their" data.

---

## 1. Ayesha Malik, Noor Boutique (Lahore), clothing, sells online

| | |
|---|---|
| Age, role | 29, owner; one helper (Hina) packs orders |
| Shop | Home-based boutique: lawn suits, formals, kurtas. About 45 designs at a time |
| Sales channels | Instagram (45%), WhatsApp (35%), walk-in from home (20%) |
| Tools today | Instagram DMs, WhatsApp Business app, a notebook for orders, phone calculator, bank app |
| Tech comfort | High on phone, low on laptop; never used accounting software |
| Busiest time | The 2 weeks before Eid (orders ×4) and the November wedding season |

**A day in her life:** wakes up to 60–80 unread messages: "price?", "available in M?", "COD to Multan?".
Replies one by one between packing orders. In the Eid rush she replies late at night, and still loses buyers
who don't wait.

**Pain points**
1. **Slow replies lose orders.** The same 5 questions (price, size, colour, delivery, COD) take hours every day.
2. **Doesn't know stock.** Sold-out designs keep getting orders; she then has to apologise and refund.
3. **Reorders by guessing.** Before Eid she either runs out of the best prints or is stuck with slow ones.
4. **Doesn't know who her best customers are.** Regular buyers get the same treatment as one-time buyers.
5. **Marketing takes time.** Writing captions and offer messages for every new design.

**Goals:** reply within minutes, never sell what she doesn't have, stock the right designs before Eid.
**What she'd pay:** up to about PKR 3,000–5,000/month if it clearly brings more orders.
**In her words (made up):** *"Aadhi raat tak DMs ka jawab deti rehti hoon, phir bhi customer chala jata hai."*
("I reply to DMs till midnight and still lose customers.")

---

## 2. Bilal Ahmed, Bilal Mobile Zone (Rawalpindi), phones and accessories

| | |
|---|---|
| Age, role | 34, owner; one salesman (Usman) |
| Shop | Market shop: 9 phone models, covers, glass protectors, chargers, earbuds |
| Sales channels | Walk-in (70%), WhatsApp price enquiries and orders (30%) |
| Tools today | Paper sales register, supplier bills in a drawer, Excel he rarely updates |
| Tech comfort | Medium; comfortable with Excel and WhatsApp |
| Busiest time | Eid (gift money), 11.11 and White Friday sales |

**Pain points**
1. **Supplier bills are paper.** Typing 30+ bills a month into Excel never happens, so he doesn't know his real profit.
2. **Profit is thin and hidden.** Phones earn ~7%, accessories ~50–70%. He can't see which items actually make money.
3. **Missed add-on sales.** A customer buys a phone but leaves without a cover or glass.
4. **Price questions on WhatsApp all day.** "Infinix Hot 50 ka rate?" ("What's the Infinix Hot 50's price?") Prices change weekly, so answers must be current.
5. **Dead stock.** Old headsets and selfie sticks sit for months, tying up cash.

**Goals:** see profit per month and per product, suggest the right accessory with every phone, answer price
questions automatically with today's price.
**What he'd pay:** around PKR 2,000–4,000/month; less if it feels like "extra software to feed".
**In his words (made up):** *"Bill toh dabbay mein parhe hain, munafa ka pata month ke end pe bhi nahi chalta."*
("The bills are lying in a box; even at the end of the month I don't know my profit.")

---

## 3. Haji Abdul Rasheed, Haji Bakers & General Store (Karachi), bakery and grocery

| | |
|---|---|
| Age, role | 52, owner; son Kamran runs the counter in the evening |
| Shop | Neighbourhood bakery + general store: bread, eggs, milk, patties, cakes, tea, sugar, cold drinks |
| Sales channels | Walk-in (85%), WhatsApp orders from nearby homes (15%) |
| Tools today | Cash drawer, a "khata" (credit notebook) for regular families, memory |
| Tech comfort | Low; uses WhatsApp voice notes; his son handles anything on the phone |
| Busiest time | Ramadan (dates, besan, pakora mix), Eid morning (cakes, sewaiyan, milk), weekends |

**Pain points**
1. **Stock-outs of daily items.** Bread, eggs and milk run out in the evening rush; customers go next door.
2. **Ramadan is chaos.** He forgets to order enough dates and besan a week before.
3. **Wasted bakery items.** Over-baking slow items that expire.
4. **No view of regular customers.** He knows faces, not who stopped coming.
5. **Can't use complicated apps.** Anything with many screens will not be used.

**Goals:** a simple morning list of "what to order today", fewer stock-outs, very simple screens (or voice).
**What he'd pay:** about PKR 1,500–2,500/month, only if his son shows him it saves money.
**In his words (made up):** *"Shaam ko double roti khatam, aur customer saamne wali dukaan chala gaya."*
("By evening the bread is gone, and the customer has gone to the shop across the road.")

---

## What the three have in common → what DukaanAI must do

| Shared problem | Ayesha | Bilal | Haji | DukaanAI feature |
|---|:-:|:-:|:-:|---|
| Too many repeated customer questions | ✔ | ✔ | | WhatsApp bot in UrduLish that answers from live prices/stock and takes orders |
| Don't know stock / run out | ✔ | | ✔ | Stock from bills + sales, low-stock alerts, reorder list |
| Paper bills, unknown profit | | ✔ | ✔ | Bill photo → bookkeeping, simple P&L |
| Guessing before Eid/Ramadan/sales | ✔ | ✔ | ✔ | Demand forecast with Pakistani events |
| Don't know best / lost customers | ✔ | ✔ | ✔ | RFM segments, offers to at-risk customers |
| Missed add-on sales | | ✔ | ✔ | "Frequently bought together" recommendations |
| No time for marketing | ✔ | ✔ | | Marketing copy generator |
| Low tech comfort, little time | | | ✔ | 10-minute onboarding, starter products, mobile-first simple pages |
