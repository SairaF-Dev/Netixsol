# Synthetic data

All data is made up: shops, people, phone numbers, suppliers and bills. Nothing comes from a real business.

```bash
python -m seed               # build + bill images + load into the database (replaces earlier demo shops)
python -m seed --no-db       # only build and draw images
python -m seed --seed 7      # a different, equally valid dataset
```

The same seed always gives exactly the same data (ids included), so every result is reproducible.
Building takes under a second; loading takes about 6 seconds.

## What is generated (seed 42)

| Shop | Type | City | Products | Customers | Sales | Sale lines | Bills |
|---|---|---|---:|---:|---:|---:|---:|
| Noor Boutique | boutique | Lahore | 46 | 200 | 4,231 | 5,724 | 12 |
| Bilal Mobile Zone | mobile | Rawalpindi | 37 | 170 | 5,882 | 7,977 | 12 |
| Haji Bakers & General Store | bakery_grocery | Karachi | 43 | 180 | 14,540 | 26,533 | 12 |
| **Total** | | | **126** | **550** | **24,653** | **40,234** | **36** |

The brief asks for 100+ products, 500+ customers, 6 months of sales and 30+ bills.

**Period: 1 Feb to 30 Nov 2026 (10 months).** That is more than the 6 months the brief asks for. It's longer
so that the history contains Ramadan, Eid ul-Fitr, Eid ul-Adha, 14 August, 11.11 and White Friday. Forecasting
can only learn an Eid effect if the past data has an Eid. Event dates live in `app/pk_calendar.py`. Islamic
dates depend on moon sighting, so they are expected dates (±1 day).

**Demo logins** (password `demo-pass-123` for all):

| Shop | Owner | Staff |
|---|---|---|
| Noor Boutique | ayesha@noor-boutique.example | hina@noor-boutique.example |
| Bilal Mobile Zone | bilal@bilal-mobile.example | usman@bilal-mobile.example |
| Haji Bakers & General Store | rasheed@haji-bakers.example | kamran@haji-bakers.example |

`.example` is a domain reserved for examples, so these addresses cannot belong to anyone.
Customer phone numbers all use the made-up form `+92 399 xxxxxxx`.

## How a day is simulated (`seed/generate.py`)

1. **Number of sales.** Poisson(base × weekday × events × growth × noise).
   - Base: boutique 11, mobile 17 and bakery 42 sales a day.
   - Weekends are busier. At the mobile shop, Friday (Jumma) is slower.
   - Growth is +15% over the 10 months.
2. **Who buys.** A known customer, picked by how active they are, or a walk-in. Walk-ins are 11% of sales at
   the boutique, 45% at the mobile shop and 55% at the bakery.
3. **What they buy.** Each pick is weighted by popularity × the category's season × the customer's own taste.
   Each customer has 3 favourite products.
4. **Partners.** Items often bought together are added with a set chance.
5. **Price.** List price minus that day's sale discount.

## Patterns hidden in the data (Day 2 must find them)

All figures are measured on the generated data (seed 42). "Median day" is the median daily revenue.

| Pattern | Where | Measured |
|---|---|---|
| Pre-Eid ul-Fitr rush (10 days before) | boutique | 3.9× median day revenue |
| | mobile | 2.5× |
| | bakery | 1.2×; Eid morning itself is busy (cakes, sewaiyan, milk) |
| White Friday (27–29 Nov) | mobile / boutique | 3.1× / 2.0× |
| 11.11 sale | boutique / mobile | 2.5× / 2.1× |
| Boutique summer sale (1–14 Jul) | lawn | 30% off, lawn demand ×2.5 |
| Seasons | boutique | lawn peaks Mar–Jun; winter khaddar/shawls launch late Sep and peak in Nov |
| | bakery | cold drinks peak Jun–Aug |
| Ramadan | bakery | dates sell 4.9 a day vs 0.37 on other days; also besan, pakora mix, rose sharbat |
| Bought together | mobile | cover with Infinix phone: 69% of phone sales vs 7.7% of all sales; also tempered glass, chargers + cables |
| | bakery | bread + eggs, tea + sugar/rusk, sewaiyan + milk + dry fruit |
| | boutique | lawn + trouser/dupatta, kurta + trouser |
| Customer groups (true labels kept for testing only) | all | 8% VIP, 35% regular, 35% occasional, 12% lapsed (no purchase for 120+ days, "at risk"), 10% new (first purchase in the last 45 days) |
| Stock on 30 Nov | all | low stock (at or below reorder level): boutique 8/44, mobile 9/35, bakery 11/41; 2 dead-stock products per shop (stopped selling, still on the shelf) |
| New product | mobile | Samsung Galaxy A56 launches 1 Sep (short history) |

The reorder level is about one week of recent sales, roughly a supplier's lead time.

## Supplier bills (`data/bills/`)

- **What there is:** 36 bill images (12 per shop, 3 suppliers each) plus `ground_truth.json`, which holds the
  true values of every field printed on each bill.
- **Messy on purpose:**
  - Each image has one problem: clean, rotated, blurry, noisy, dark, or blurry + rotated.
  - Dates are printed in 3 formats.
  - Item names are sometimes abbreviated ("Emb.", "T/Glass", "12pc") and cut at 34 characters.
  - One bill per shop has a **printed total that does not match its lines** (3 in all), to test total validation.
- **Ground truth vs database:** the ground truth gives each line's `product_sku`, so Day 2 can score matching to
  products as well as reading text. In the database, 10 bills per shop are `confirmed` and the last 2 are `pending`.

## Honest limits

- **Simple shopper model:** it is synthetic and simpler than real shoppers (e.g. no price elasticity, no stock-outs
  limiting sales). Day 2 results on it will look better than they would on real data.
- **Printed font:** bill images use one printed font. Real handwritten bills are harder.
