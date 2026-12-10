# ER diagram

Drawn from the real database (migrations `0001` to `0005`), not from a plan.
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
    businesses ||--o| shop_settings : "agent rules"
    businesses ||--o{ shop_policies : "agent answers from"
    businesses ||--o{ conversations : "chats"
    customers |o--o{ conversations : "chats as"
    conversations ||--o{ messages : "contains"
    conversations |o--o{ orders : "orders from"
    orders ||--o{ order_items : "contains"
    products ||--o{ order_items : "ordered as"
    sales |o--o| orders : "recorded as"
    conversations ||--o{ handoffs : "passed to owner"
    businesses ||--o| whatsapp_numbers : "answers on"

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
        jsonb attributes "colour, fabric, sizes, description"
        text image_path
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
    shop_settings {
        uuid business_id PK "one row per shop"
        bool agent_enabled
        numeric max_discount_pct "cap enforced in code, 0-50"
        bool cod_allowed
        numeric delivery_fee
        numeric free_delivery_over
        int delivery_days_city
        int delivery_days_other
        timestamptz updated_at
    }
    shop_policies {
        uuid id PK
        uuid business_id FK
        text topic "unique per shop: returns, timing, ..."
        text body
    }
    conversations {
        uuid id PK
        uuid business_id FK
        uuid customer_id FK
        text channel "whatsapp | web_test"
        text contact "unique per shop + channel"
        text status "agent | owner | closed"
        timestamptz last_customer_at "WhatsApp 24-hour window"
        timestamptz created_at
    }
    messages {
        bigint id PK
        uuid business_id FK
        uuid conversation_id FK
        text sender "customer | agent | owner | tool"
        text kind "text | voice | image"
        text body
        jsonb meta
        timestamptz created_at
    }
    orders {
        uuid id PK
        uuid business_id FK
        int order_no "unique per shop, from 1001"
        uuid conversation_id FK
        uuid customer_id FK
        uuid sale_id FK "set when confirmed"
        text status "cart | confirmed | paid | cancelled"
        text payment "cod | link"
        numeric discount_pct
        numeric delivery_fee
        text customer_name
        text city
        text address
        text pay_token "TEST payment link"
        timestamptz created_at
        timestamptz updated_at
        timestamptz confirmed_at
        timestamptz paid_at
        timestamptz followup_sent_at
    }
    order_items {
        uuid id PK
        uuid business_id FK
        uuid order_id FK
        uuid product_id FK
        text size
        int qty
        numeric unit_price "copied when added"
    }
    handoffs {
        uuid id PK
        uuid business_id FK
        uuid conversation_id FK
        text reason "complaint | asked_for_person | bargain | unsure | other"
        text summary
        text status "open | resolved"
        timestamptz created_at
        timestamptz resolved_at
    }
    whatsapp_numbers {
        text phone_number_id PK "Meta's id of the shop's number"
        uuid business_id FK "unique: one number per shop"
        text display_number
        timestamptz created_at
    }
```

## Rules the diagram can't show

| Table | 🔒 Row-level security | Notes |
|---|---|---|
| users | no | a login is a person, not shop data; login must find the email before a shop is known ([ADR 0003](adr/0003-auth-jwt-db-roles.md)) |
| businesses | 🔒 `id = current shop` | |
| whatsapp_numbers | no (app user: read only) | routing only, looked up before the shop is known; linked by the admin with `python -m tools.link_whatsapp` |
| memberships | 🔒 see: current shop **or** your own memberships; write: current shop only | your own memberships are needed at login |
| products, customers, suppliers, sales, sale_items, bills, bill_items, llm_usage, shop_settings, shop_policies, conversations, messages, orders, order_items, handoffs | 🔒 `business_id = current shop` (read and write), **forced** | |

- **Same-shop links.** Links between shop tables use **composite foreign keys** `(business_id, x_id)`.
  A sale line can only point at a product **of the same shop**, even for an admin.
- **Protected history.** A product with sales or bill lines cannot be deleted. The API answers 409 and
  suggests `is_active = false` instead.
- **Money** is `numeric(12,2)` (exact, never floating point). **Times** are `timestamptz` (stored in UTC,
  shown in Pakistan time).
