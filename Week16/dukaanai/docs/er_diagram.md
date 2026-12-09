# ER diagram

Drawn from the real database (migrations `0001` to `0003`), not from a plan.
**PK** = primary key, **FK** = foreign key. 🔒 = protected by row-level security.

```mermaid
erDiagram
    users ||--o{ memberships : "has"
    businesses ||--o{ memberships : "has"
    businesses ||--o{ products : "owns"
    businesses ||--o{ customers : "owns"
    businesses ||--o{ suppliers : "owns"
    businesses ||--o{ sales : "owns"
    businesses ||--o{ bills : "owns"
    businesses ||--o{ llm_usage : "AI calls"
    customers |o--o{ sales : "makes"
    sales ||--|{ sale_items : "contains"
    products ||--o{ sale_items : "sold as"
    suppliers |o--o{ bills : "sends"
    bills ||--|{ bill_items : "contains"
    products |o--o{ bill_items : "bought as"

    users {
        uuid id PK
        text email "unique, case-insensitive"
        text password_hash "bcrypt"
        text full_name
        timestamptz created_at
    }
    businesses {
        uuid id PK "the tenant"
        text name
        text shop_type "boutique | mobile | bakery_grocery | other"
        text city
        timestamptz created_at
        timestamptz onboarding_started_at
        timestamptz onboarding_completed_at
        jsonb onboarding_steps
    }
    memberships {
        uuid business_id PK, FK
        uuid user_id PK, FK
        text role "owner | staff"
        timestamptz created_at
    }
    products {
        uuid id PK
        uuid business_id FK
        text sku "unique per shop"
        text name
        text category
        text unit
        numeric cost_price
        numeric sale_price
        int stock_qty
        int reorder_level
        bool is_active
        timestamptz created_at
    }
    customers {
        uuid id PK
        uuid business_id FK
        text name
        text phone
        text city
        timestamptz created_at
    }
    suppliers {
        uuid id PK
        uuid business_id FK
        text name
        text phone
    }
    sales {
        uuid id PK
        uuid business_id FK
        uuid customer_id FK "null = walk-in"
        timestamptz sold_at
        text channel "walk_in | whatsapp | instagram"
        numeric total
    }
    sale_items {
        uuid id PK
        uuid business_id FK
        uuid sale_id FK
        uuid product_id FK
        int qty
        numeric unit_price "after any discount"
    }
    bills {
        uuid id PK
        uuid business_id FK
        uuid supplier_id FK
        date bill_date
        numeric total "as printed"
        text image_path
        text status "pending | confirmed"
        timestamptz created_at
        text bill_no "as printed"
        text supplier_name "as printed"
        jsonb extracted "what the AI read"
        jsonb checks "validation results"
        timestamptz confirmed_at "stock added then"
    }
    bill_items {
        uuid id PK
        uuid business_id FK
        uuid bill_id FK
        uuid product_id FK "null until matched"
        text description "as printed"
        int qty
        numeric unit_cost
        int line_no "order on the bill"
    }
    llm_usage {
        bigint id PK
        uuid business_id FK
        text feature "bill, import, ..."
        text model
        int input_tokens
        int output_tokens
        bool ok
        timestamptz created_at
    }
```

## Rules the diagram can't show

| Table | 🔒 Row-level security | Notes |
|---|---|---|
| users | no | a login is a person, not shop data; login must find the email before a shop is known ([ADR 0003](adr/0003-auth-jwt-db-roles.md)) |
| businesses | 🔒 `id = current shop` | |
| memberships | 🔒 see: current shop **or** your own memberships; write: current shop only | your own memberships are needed at login |
| products, customers, suppliers, sales, sale_items, bills, bill_items | 🔒 `business_id = current shop` (read and write), **forced** | |

- **Same-shop links.** Links between shop tables use **composite foreign keys** `(business_id, x_id)`.
  A sale line can only point at a product **of the same shop**, even for an admin.
- **Protected history.** A product with sales or bill lines cannot be deleted. The API answers 409 and
  suggests `is_active = false` instead.
- **Money** is `numeric(12,2)` (exact, never floating point). **Times** are `timestamptz` (stored in UTC,
  shown in Pakistan time).
