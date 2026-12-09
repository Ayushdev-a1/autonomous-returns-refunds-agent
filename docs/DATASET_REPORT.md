# Dataset report

Olist version 2 is the approved source for the MVP's real commerce history. Its anonymized marketplace rows cover orders placed in Brazil from 2016 to 2018. The original data card and Kaggle CLI identify the license as CC BY-NC-SA 4.0. Attribute Olist and keep the data within the license's noncommercial and share-alike terms. [Olist data card and version](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce/versions/2)

| Candidate | Source and access | Workflow coverage and decision |
| --- | --- | --- |
| Olist Brazilian E-Commerce | Olist, Kaggle ZIP and API, CC BY-NC-SA 4.0 | Real customers, products, order lines, payments, sellers and delivery timestamps. No confirmed returns, refund ledger, or return reasons. Selected for the real commerce foundation. [Publisher's data card](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce/versions/2) |
| UCI Online Retail II | Daqing Chen, public UCI XLSX, CC BY 4.0 | 1,067,371 UK retail transaction rows from 2009–2011. Invoice, item, price, quantity and customer fields support retail analysis. The invoice prefix marks cancellation. It cannot establish a settled refund amount, payment, return reason, or delivery event. [UCI dataset and field definitions](https://archive.ics.uci.edu/dataset/502/online_retail%2Bii) |
| GenerateRealData E-commerce | GenerateRealData, GitHub sample and full Kaggle dataset, CC BY 4.0 | The publisher documents 499,385 generated rows across seven tables, including shipments, return reasons, amounts and status. The records are entirely synthetic. The MVP uses controlled, labeled workflow seeds tied to the approved Olist foundation. [Publisher's dataset README](https://github.com/generaterealdata/synthetic-datasets/blob/main/ecommerce/README.md) |

## Source mapping

| Source CSV | Normalized PostgreSQL relation | Domain keys and values |
| --- | --- | --- |
| `olist_customers_dataset.csv` | `olist.customers` | Original order-linked `customer_id`, repeat-customer `customer_unique_id`, location fields |
| `olist_products_dataset.csv` | `olist.products` | Original `product_id` and category |
| `olist_sellers_dataset.csv` | `olist.sellers` | Original `seller_id` and location fields |
| `olist_orders_dataset.csv` | `olist.orders` | Original `order_id`, customer, source status and purchase, approval, carrier and delivery timestamps |
| `olist_order_items_dataset.csv` | `olist.order_items` | Original order and line sequence, product, seller, price, freight and shipping deadline |
| `olist_order_payments_dataset.csv` | `olist.payments` | Original order and payment sequence, method, installments and reported amount |

Each primary and foreign key includes the tenant. Customer ZIP prefixes remain text to preserve leading zeroes. Source timestamps are stored without an invented timezone, and money is stored in exact BRL cents. The importer reads the six mapped CSVs from the verified ZIP. Geolocation, reviews, and category translations are outside the transactional MVP. Empty optional source fields map to SQL NULL. A cancellation or mismatch between recorded payment and item totals cannot establish refund activity.

The only generated records are controlled workflow scenarios in the `arr` schema. The seed requires a verified Olist import in the dedicated `olist-demo` tenant and deterministically picks three real orders without modifying any commerce rows. It creates an auto-approved return, a reviewed return with a queued simulated refund record, and an expired return. All three carry `origin=synthetic`, with a synthetic approval, refund transaction, and audit trail. Synthetic scenarios emit no outbox events.

## Reproducible import

```sh
python -m pip install -e '.[olist]'
alembic upgrade head
python -m backend.scripts.seed tenant --tenant olist-demo --name 'Olist demonstration'
python -m backend.scripts.olist download
python -m backend.scripts.olist import --tenant olist-demo
python -m backend.scripts.olist verify --tenant olist-demo
python -m backend.scripts.seed demo-workflows
```

Set `DATABASE_URL` and, when using a restricted runtime login or pooler, `DATABASE_DIRECT_URL` in local `.env`. Set the user-issued `KAGGLE_API_TOKEN` there for the download command. The CLI pins dataset version 2 and verifies SHA-256 before replacing the destination archive. Verification repeats before import. The supported digest is `967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784`. `OLIST_SHA256` can override the pin for an independently verified alternate archive supplied with `--archive`. The token is passed to the official Kaggle CLI through its process environment. The default archive lives under ignored `data/`. [Kaggle CLI dataset commands](https://github.com/Kaggle/kaggle-cli/blob/main/docs/datasets.md#kaggle-datasets-download)

The loader stages data, checks source count and currency precision, inserts with tenant-aware foreign keys, and verifies counts and orphans within the same database transaction. The per-tenant manifest makes replay of the same archive idempotent and blocks loading a different archive into the same tenant. Financial verification aggregates payments and merchandise plus freight separately at order grain and reports gaps in the source. It preserves the original values.

## Executed evidence, 8 December 2026

- **Public origin and archive integrity verified.** Two HTTPS downloads from Kaggle's official public API, including the explicit version-2 request, produced the same 44,717,580-byte ZIP and SHA-256 above. The version-2 object also matched its Google Cloud Storage CRC32C (`Q48A8w==`) and MD5 headers. A separate Kaggle CLI 2.2.5 run with `kaggle datasets download -d olistbr/brazilian-ecommerce/2 -p <temporary-directory> --quiet` printed the versioned publisher URL and license, and `shasum -a 256` matched the same hash. This used Kaggle's documented public package route. [Kaggle announcement on public dataset API access](https://www.kaggle.com/product-announcements/485439)
- **Import and replay verified on isolated local PostgreSQL.** Ran `alembic upgrade head`, the tenant seed, `python -m backend.scripts.olist import --tenant olist-demo --archive <official-zip>` twice, and `python -m backend.scripts.olist verify --tenant olist-demo`. Both imports and standalone verification reported zero orphaned relations and identical counts.
- **Financial diagnostics verified.** Recorded merchandise was BRL 13,591,643.70, freight BRL 2,251,909.54 and payments BRL 16,008,872.12. There were 576 orders with item and payment rows whose recorded payments differed from merchandise plus freight, 775 orders without item rows and one without payment rows. These are preserved source differences.
- **Synthetic seed replay verified.** Ran `python -m backend.scripts.seed demo-workflows` twice and checked PostgreSQL directly. Exactly three synthetic returns, one approval, one queued refund, five audit events, and zero outbox rows remained.
- **Kaggle-token download remains unverified.** No `KAGGLE_API_TOKEN` was configured during the dataset import. The separate [Neon production checkpoint](TEST_EVIDENCE.md#neon-production-branch-checkpoint) later verified the Olist import, repeated import, and integrity check against Neon.

| Imported relation | Verified data rows |
| --- | ---: |
| Customers | 99,441 |
| Products | 32,951 |
| Sellers | 3,095 |
| Orders | 99,441 |
| Order items | 112,650 |
| Payments | 103,886 |
