# Dataset notes

Dataset: `bigquery-public-data.thelook_ecommerce`. We use 4 tables.

## Tables

**orders** - one row per order
`order_id, user_id, status, gender, created_at, returned_at, shipped_at, delivered_at, num_of_item`

**order_items** - one row per item in an order, this is where the money is
`id, order_id, user_id, product_id, inventory_item_id, status, created_at, shipped_at, delivered_at, returned_at, sale_price`

**products** - product catalog
`id, cost, category, name, brand, retail_price, department, sku, distribution_center_id`

**users** - customers
`id, first_name, last_name, email, age, gender, state, street_address, postal_code, city, country, latitude, longitude, traffic_source, created_at`

## Joins

- `order_items.order_id = orders.order_id`
- `order_items.product_id = products.id`
- `order_items.user_id = users.id` (also `orders.user_id = users.id`)

Revenue = `SUM(order_items.sale_price)`, usually without `Cancelled` and `Returned` status.
Margin = `sale_price - products.cost`.

## Access

Managers only see their brands (`products.brand`), see `config/access.yaml`.
So every query has to go through `order_items -> products` and filter by brand, even if the question is only about users.

## PII

Never selected, never sent to the LLM:

- `users.first_name`, `users.last_name`
- `users.email`
- `users.street_address`, `users.postal_code`
- `users.latitude`, `users.longitude`

OK in aggregates: city, state, country, age, gender, traffic_source.
Groups smaller than 5 users are hidden (configurable).
`users.id` is not shown in the final answer either, only used for joins and counts.
