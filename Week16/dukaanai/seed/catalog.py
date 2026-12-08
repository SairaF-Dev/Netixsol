"""The three synthetic shops and what they sell.

Every name, person, phone number and supplier here is made up. Prices are in PKR.
Each product has:
  weight    how popular it is on a normal day (bigger = sells more often)
  partners  products often bought WITH it: (sku, chance). This creates the
            "frequently bought together" patterns Day 2 has to discover.
  launch    first day it can sell (new products)
  dead_from from this day it (almost) stops selling -> dead stock for Day 2 alerts
"""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class ProductSpec:
    sku: str
    name: str
    category: str
    price: int
    cost: int
    weight: float
    unit: str = "piece"
    partners: tuple[tuple[str, float], ...] = ()
    launch: date | None = None
    dead_from: date | None = None


@dataclass(frozen=True)
class SupplierSpec:
    name: str
    categories: tuple[str, ...]
    bill_prefix: str


@dataclass(frozen=True)
class ShopSpec:
    slug: str
    name: str
    shop_type: str
    city: str
    owner_name: str
    owner_email: str
    staff_name: str
    staff_email: str
    base_daily_sales: float  # average number of sales on a normal day
    walk_in_share: float  # share of sales with no known customer
    channels: tuple[tuple[str, float], ...]  # (channel, share)
    open_hours: tuple[int, int]
    n_customers: int
    weekday_factor: tuple[float, ...]  # Monday .. Sunday
    suppliers: tuple[SupplierSpec, ...]
    products: list[ProductSpec] = field(default_factory=list)


def _p(sku, name, category, price, margin, weight, **kw) -> ProductSpec:
    """Product with cost = price * (1 - margin), rounded to 10 rupees."""
    return ProductSpec(sku, name, category, price, int(round(price * (1 - margin), -1)), weight, **kw)


# ---------------- 1. Boutique (clothing, sells a lot on Instagram/WhatsApp) ----------------

_LAWN_PRINTS = [
    "Gul Bahar",
    "Chandni",
    "Sabz Bagh",
    "Mehtab",
    "Rang Rez",
    "Firozi",
    "Zarnaab",
    "Gulnar",
    "Nilofar",
    "Shabnam",
    "Roshni",
    "Bahar-e-Lahore",
]
_FORMALS = ["Mehndi", "Baraat", "Walima", "Noor Jahan", "Shahi Darbar", "Zardozi", "Resham", "Sitara"]
_KURTAS = [
    "Cotton Kurta – White",
    "Cotton Kurta – Black",
    "Khaddi Kurta – Mustard",
    "Linen Kurta – Grey",
    "Printed Kurta – Teal",
    "Chikankari Kurta – Pink",
    "Short Kurti – Denim",
    "A-line Kurta – Maroon",
]


def _boutique_products() -> list[ProductSpec]:
    items: list[ProductSpec] = []
    for i, print_name in enumerate(_LAWN_PRINTS, 1):
        price = [3500, 4200, 4800, 5500, 6500][i % 5]
        items.append(
            _p(
                f"NB-LWN-{i:02d}",
                f"Lawn 3-Pc Printed – {print_name}",
                "lawn",
                price,
                0.42,
                1.6 - i * 0.07,
                partners=(("NB-TRS-01", 0.12), ("NB-DUP-01", 0.08)),
            )
        )
    for i, formal in enumerate(_FORMALS, 1):
        items.append(
            _p(
                f"NB-FRM-{i:02d}",
                f"Embroidered Chiffon Formal – {formal}",
                "formal",
                [8500, 11000, 14500, 18000][i % 4],
                0.45,
                0.55,
                partners=(("NB-DUP-03", 0.15),),
            )
        )
    for i, kurta in enumerate(_KURTAS, 1):
        items.append(
            _p(
                f"NB-KRT-{i:02d}",
                kurta,
                "kurta",
                [1800, 2400, 2900, 3500][i % 4],
                0.45,
                1.3 - i * 0.08,
                partners=(("NB-TRS-02", 0.25),),
            )
        )
    for i, (name, price) in enumerate(
        [
            ("Chiffon Dupatta – Plain", 900),
            ("Printed Lawn Dupatta", 1200),
            ("Embroidered Net Dupatta", 2500),
            ("Silk Stole", 1600),
        ],
        1,
    ):
        items.append(_p(f"NB-DUP-{i:02d}", name, "dupatta", price, 0.5, 0.6))
    for i, (name, price) in enumerate(
        [
            ("Cotton Trouser – White", 1100),
            ("Cigarette Pants – Black", 1500),
            ("Tulip Shalwar – Beige", 1300),
            ("Palazzo – Off-white", 1400),
        ],
        1,
    ):
        items.append(_p(f"NB-TRS-{i:02d}", name, "trouser", price, 0.5, 0.7))
    for i, (name, price) in enumerate(
        [
            ("Kids Frock – Peach (3-5 y)", 1800),
            ("Kids Frock – Lilac (6-8 y)", 2200),
            ("Kids Kurta Set (4-6 y)", 1600),
        ],
        1,
    ):
        items.append(_p(f"NB-KID-{i:02d}", name, "kids", price, 0.45, 0.5))
    for i, (name, price) in enumerate(
        [
            ("Khaddar 3-Pc – Rust", 4500),
            ("Khaddar 3-Pc – Olive", 4500),
            ("Karandi 3-Pc – Navy", 6500),
            ("Woollen Shawl – Grey", 3200),
            ("Pashmina-style Shawl – Maroon", 5500),
        ],
        1,
    ):
        items.append(_p(f"NB-WNT-{i:02d}", name, "winter", price, 0.42, 1.0, launch=date(2026, 9, 25)))
    # Dead stock: sold a little at the start, then nobody wants it.
    items.append(
        _p("NB-SAR-01", "Silk Saree – Peacock", "formal", 16000, 0.4, 0.3, dead_from=date(2026, 3, 15))
    )
    items.append(
        _p("NB-KRT-99", "Velvet Kurta – Bottle Green", "kurta", 4200, 0.4, 0.4, dead_from=date(2026, 3, 1))
    )
    return items


# ---------------- 2. Mobile shop (phones + accessories bought together) ----------------

_PHONES = [  # (code, name, price, weight, launch)
    ("INF50", "Infinix Hot 50 (8/128)", 39999, 1.4, None),
    ("TSP30", "Tecno Spark 30 (8/256)", 42999, 1.2, None),
    ("RDM14", "Redmi 14C (6/128)", 36999, 1.3, None),
    ("SGA16", "Samsung Galaxy A16 (6/128)", 52999, 1.0, None),
    ("VVY19", "Vivo Y19s (6/128)", 41999, 0.8, None),
    ("OPA3X", "Oppo A3x (4/128)", 34999, 0.8, None),
    ("RLN60", "Realme Note 60 (6/128)", 33999, 0.7, None),
    ("SGA56", "Samsung Galaxy A56 (8/256)", 119999, 0.5, date(2026, 9, 1)),
    ("IP13", "iPhone 13 128GB (PTA)", 189999, 0.25, None),
]


def _mobile_products() -> list[ProductSpec]:
    items: list[ProductSpec] = []
    for code, name, price, weight, launch in _PHONES:
        partners = [(f"MZ-CVR-{code}", 0.65), ("MZ-CHG-01", 0.08)]
        if code in ("INF50", "TSP30", "RDM14", "SGA16", "IP13"):
            partners.append((f"MZ-GLS-{code}", 0.55))
        else:
            partners.append(("MZ-GLS-UNI", 0.4))
        items.append(
            _p(
                f"MZ-PH-{code}",
                name,
                "phone",
                price,
                0.07,
                weight * 0.55,
                partners=tuple(partners),
                launch=launch,
            )
        )
        items.append(
            _p(
                f"MZ-CVR-{code}",
                f"Back Cover – {name.split(' (')[0]}",
                "cover",
                699,
                0.6,
                weight * 0.5,
                launch=launch,
            )
        )
    for code in ("INF50", "TSP30", "RDM14", "SGA16", "IP13"):
        items.append(_p(f"MZ-GLS-{code}", f"Tempered Glass – {code}", "glass", 499, 0.7, 0.35))
    items.append(_p("MZ-GLS-UNI", "Tempered Glass – Universal 6.7in", "glass", 399, 0.7, 0.3))
    items += [
        _p(
            "MZ-CHG-01",
            "Fast Charger 33W (Type-C)",
            "charger",
            1800,
            0.5,
            1.0,
            partners=(("MZ-CBL-01", 0.35),),
        ),
        _p("MZ-CHG-02", "Charger 18W (Type-C)", "charger", 1100, 0.5, 0.9, partners=(("MZ-CBL-01", 0.3),)),
        _p("MZ-CHG-03", "iPhone 20W Adapter", "charger", 3500, 0.45, 0.35, partners=(("MZ-CBL-03", 0.5),)),
        _p("MZ-CHG-04", "Car Charger Dual USB", "charger", 900, 0.55, 0.3),
        _p("MZ-CBL-01", "Type-C Cable 1m", "cable", 450, 0.65, 1.3),
        _p("MZ-CBL-02", "Micro-USB Cable 1m", "cable", 300, 0.65, 0.5),
        _p("MZ-CBL-03", "Lightning Cable 1m", "cable", 900, 0.6, 0.45),
        _p("MZ-EAR-01", "Wireless Earbuds Basic", "audio", 2500, 0.5, 0.9),
        _p("MZ-EAR-02", "Wireless Earbuds Pro (ANC)", "audio", 6500, 0.45, 0.35),
        _p("MZ-PWB-01", "Power Bank 10000mAh", "powerbank", 3200, 0.45, 0.5),
        _p("MZ-PWB-02", "Power Bank 20000mAh", "powerbank", 5200, 0.45, 0.3),
        # Dead stock
        _p("MZ-HDS-01", "Wired Headset 3.5mm", "audio", 350, 0.6, 0.2, dead_from=date(2026, 3, 1)),
        _p("MZ-SLF-01", "Selfie Stick Bluetooth", "accessory", 1200, 0.6, 0.15, dead_from=date(2026, 2, 20)),
    ]
    return items


# ---------------- 3. Bakery & general store (many small daily baskets) ----------------


def _bakery_products() -> list[ProductSpec]:
    g = _p
    return [
        g(
            "HB-BRD-01",
            "Bread Large",
            "bread",
            220,
            0.25,
            4.0,
            unit="loaf",
            partners=(("HB-EGG-01", 0.35), ("HB-BTR-01", 0.12), ("HB-JAM-01", 0.08)),
        ),
        g("HB-BRD-02", "Bread Small", "bread", 130, 0.25, 2.5, unit="loaf", partners=(("HB-EGG-01", 0.25),)),
        g("HB-BRD-03", "Milky Bun (4 pcs)", "bread", 180, 0.3, 1.2, unit="pack"),
        g(
            "HB-RSK-01",
            "Cake Rusk 400g",
            "bakery_snack",
            380,
            0.3,
            1.5,
            unit="pack",
            partners=(("HB-TEA-01", 0.1),),
        ),
        g("HB-RSK-02", "Plain Rusk 300g", "bakery_snack", 250, 0.3, 1.2, unit="pack"),
        g("HB-NKH-01", "Nan Khatai 250g", "bakery_snack", 350, 0.35, 0.9, unit="pack"),
        g("HB-PTY-01", "Chicken Patty", "bakery_snack", 120, 0.4, 2.2),
        g("HB-PTY-02", "Vegetable Patty", "bakery_snack", 90, 0.4, 1.2),
        g("HB-CRL-01", "Cream Roll", "bakery_snack", 80, 0.45, 1.4),
        g("HB-DNT-01", "Chocolate Doughnut", "bakery_snack", 150, 0.45, 0.9),
        g("HB-CKS-01", "Cake Slice – Chocolate", "cake", 220, 0.45, 1.0),
        g("HB-CKP-01", "Pound Cake 500g", "cake", 650, 0.35, 0.6, unit="pack"),
        g("HB-CKB-01", "Birthday Cake 1 lb", "cake", 1600, 0.4, 0.35),
        g("HB-CKB-02", "Birthday Cake 2 lb", "cake", 3000, 0.4, 0.25),
        g("HB-EGG-01", "Eggs (1 dozen)", "dairy_eggs", 420, 0.12, 2.6, unit="dozen"),
        g(
            "HB-MLK-01",
            "Milk 1L Pack",
            "dairy_eggs",
            290,
            0.1,
            3.0,
            unit="pack",
            partners=(("HB-TEA-01", 0.06),),
        ),
        g("HB-DHI-01", "Yogurt (Dahi) 1kg", "dairy_eggs", 300, 0.15, 1.2, unit="kg"),
        g("HB-BTR-01", "Butter 200g", "dairy_eggs", 650, 0.12, 0.6, unit="pack"),
        g("HB-JAM-01", "Mixed Fruit Jam 440g", "spreads", 480, 0.18, 0.4, unit="jar"),
        g(
            "HB-TEA-01",
            "Black Tea 450g",
            "staples",
            1350,
            0.1,
            0.8,
            unit="pack",
            partners=(("HB-SGR-01", 0.3), ("HB-RSK-01", 0.15)),
        ),
        g("HB-SGR-01", "Sugar 1kg", "staples", 165, 0.06, 1.3, unit="kg"),
        g("HB-ATA-01", "Chakki Atta 5kg", "staples", 950, 0.06, 0.6, unit="bag"),
        g("HB-OIL-01", "Cooking Oil 1L", "staples", 560, 0.08, 0.8, unit="pack"),
        g("HB-OIL-05", "Cooking Oil 5L Tin", "staples", 2700, 0.07, 0.25, unit="tin"),
        g("HB-RIC-01", "Basmati Rice 1kg", "staples", 420, 0.1, 0.5, unit="kg"),
        g("HB-DAL-01", "Daal Masoor 1kg", "staples", 330, 0.1, 0.4, unit="kg"),
        g("HB-BSN-01", "Besan 1kg", "ramadan", 280, 0.12, 0.5, unit="kg", partners=(("HB-OIL-01", 0.3),)),
        g(
            "HB-DTS-01",
            "Dates (Khajoor) 500g",
            "ramadan",
            650,
            0.25,
            0.4,
            unit="pack",
            partners=(("HB-SYR-01", 0.25),),
        ),
        g("HB-SYR-01", "Rose Sharbat 800ml", "ramadan", 520, 0.2, 0.3, unit="bottle"),
        g("HB-PKM-01", "Pakora Mix 500g", "ramadan", 240, 0.25, 0.3, unit="pack"),
        g(
            "HB-SWY-01",
            "Sewaiyan (Vermicelli) 200g",
            "eid_sweet",
            140,
            0.3,
            0.3,
            unit="pack",
            partners=(("HB-MLK-01", 0.5), ("HB-DRF-01", 0.3)),
        ),
        g("HB-DRF-01", "Dry Fruit Mix 250g", "eid_sweet", 1250, 0.25, 0.15, unit="pack"),
        g("HB-CRM-01", "Dairy Cream 200ml", "eid_sweet", 270, 0.2, 0.25, unit="pack"),
        g("HB-CLD-01", "Cola 1.5L", "cold_drinks", 200, 0.15, 1.3, unit="bottle"),
        g("HB-CLD-02", "Lemon-lime Soda 1.5L", "cold_drinks", 200, 0.15, 0.9, unit="bottle"),
        g("HB-WTR-01", "Mineral Water 1.5L", "cold_drinks", 110, 0.25, 1.6, unit="bottle"),
        g("HB-CHP-01", "Masala Chips 70g", "snacks", 100, 0.2, 1.4, unit="pack"),
        g("HB-BSC-01", "Chocolate Sandwich Biscuits", "snacks", 60, 0.2, 1.8, unit="pack"),
        g("HB-NDL-01", "Instant Noodles Masala", "snacks", 80, 0.2, 1.0, unit="pack"),
        g("HB-KTC-01", "Tomato Ketchup 800g", "spreads", 520, 0.18, 0.4, unit="bottle"),
        g("HB-HNY-01", "Honey 250g", "spreads", 850, 0.2, 0.15, unit="jar"),
        # Dead stock
        g(
            "HB-CHS-01",
            "Imported Cheddar 200g",
            "dairy_eggs",
            1450,
            0.2,
            0.12,
            unit="pack",
            dead_from=date(2026, 4, 1),
        ),
        g(
            "HB-OAT-01",
            "Rolled Oats 1kg",
            "staples",
            1100,
            0.2,
            0.1,
            unit="pack",
            dead_from=date(2026, 3, 10),
        ),
    ]


_WEEK_BOUTIQUE = (0.85, 0.85, 0.9, 0.95, 1.1, 1.3, 1.4)  # weekends busiest
_WEEK_MOBILE = (0.95, 0.95, 1.0, 1.0, 0.8, 1.15, 1.3)  # Friday (Jumma) slower
_WEEK_BAKERY = (0.95, 0.95, 0.95, 1.0, 1.0, 1.15, 1.3)

SHOPS: list[ShopSpec] = [
    ShopSpec(
        slug="noor-boutique",
        name="Noor Boutique",
        shop_type="boutique",
        city="Lahore",
        owner_name="Ayesha Malik",
        owner_email="ayesha@noor-boutique.example",
        staff_name="Hina Aslam",
        staff_email="hina@noor-boutique.example",
        base_daily_sales=11,
        walk_in_share=0.12,
        channels=(("instagram", 0.45), ("whatsapp", 0.35), ("walk_in", 0.20)),
        open_hours=(12, 22),
        n_customers=200,
        weekday_factor=_WEEK_BOUTIQUE,
        suppliers=(
            SupplierSpec("Faisalabad Lawn House", ("lawn", "trouser", "kids"), "FLH"),
            SupplierSpec("Gulberg Embroidery Works", ("formal", "dupatta"), "GEW"),
            SupplierSpec("Anarkali Fabric Wholesale", ("kurta", "winter"), "AFW"),
        ),
        products=_boutique_products(),
    ),
    ShopSpec(
        slug="bilal-mobile-zone",
        name="Bilal Mobile Zone",
        shop_type="mobile",
        city="Rawalpindi",
        owner_name="Bilal Ahmed",
        owner_email="bilal@bilal-mobile.example",
        staff_name="Usman Tariq",
        staff_email="usman@bilal-mobile.example",
        base_daily_sales=17,
        walk_in_share=0.45,
        channels=(("walk_in", 0.7), ("whatsapp", 0.3)),
        open_hours=(11, 22),
        n_customers=170,
        weekday_factor=_WEEK_MOBILE,
        suppliers=(
            SupplierSpec("Saddar Mobile Wholesale", ("phone",), "SMW"),
            SupplierSpec("Star Accessories Distribution", ("cover", "glass", "cable", "charger"), "SAD"),
            SupplierSpec("Karachi Electronics Traders", ("audio", "powerbank", "accessory"), "KET"),
        ),
        products=_mobile_products(),
    ),
    ShopSpec(
        slug="haji-bakers",
        name="Haji Bakers & General Store",
        shop_type="bakery_grocery",
        city="Karachi",
        owner_name="Haji Abdul Rasheed",
        owner_email="rasheed@haji-bakers.example",
        staff_name="Kamran Ali",
        staff_email="kamran@haji-bakers.example",
        base_daily_sales=42,
        walk_in_share=0.55,
        channels=(("walk_in", 0.85), ("whatsapp", 0.15)),
        open_hours=(7, 23),
        n_customers=180,
        weekday_factor=_WEEK_BAKERY,
        suppliers=(
            SupplierSpec("Karachi Flour & Grain Co.", ("staples", "ramadan"), "KFG"),
            SupplierSpec("Fresh Dairy Supplies", ("dairy_eggs", "eid_sweet"), "FDS"),
            SupplierSpec(
                "City Wholesale Grocers", ("cold_drinks", "snacks", "spreads", "bakery_snack"), "CWG"
            ),
        ),
        products=_bakery_products(),
    ),
]

FIRST_NAMES = [
    "Ahmed",
    "Ali",
    "Hassan",
    "Usman",
    "Bilal",
    "Hamza",
    "Zain",
    "Faisal",
    "Imran",
    "Kashif",
    "Saad",
    "Talha",
    "Waqas",
    "Junaid",
    "Adnan",
    "Shahid",
    "Naveed",
    "Asad",
    "Fahad",
    "Omer",
    "Ayesha",
    "Fatima",
    "Sana",
    "Hina",
    "Maryam",
    "Zainab",
    "Amna",
    "Sadia",
    "Nida",
    "Rabia",
    "Mehwish",
    "Iqra",
    "Khadija",
    "Saima",
    "Uzma",
    "Bushra",
    "Farah",
    "Noor",
    "Areeba",
    "Mahnoor",
]
LAST_NAMES = [
    "Khan",
    "Ahmed",
    "Malik",
    "Butt",
    "Sheikh",
    "Qureshi",
    "Chaudhry",
    "Raza",
    "Hussain",
    "Iqbal",
    "Siddiqui",
    "Javed",
    "Mirza",
    "Abbasi",
    "Awan",
    "Rana",
    "Hashmi",
    "Baig",
    "Akhtar",
    "Shah",
]
