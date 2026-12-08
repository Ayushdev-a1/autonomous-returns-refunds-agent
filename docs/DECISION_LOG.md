# Decision log

- Use Olist v2 for real commerce records and explicit synthetic history for absent return workflows. Source financial discrepancies stay visible alongside the import manifest. See [Dataset report](DATASET_REPORT.md).
- Keep authorization, policy evaluation, money and state transitions deterministic. FreeLLMAPI is optional and limited to initial intent classification.
- Use a PostgreSQL-backed refund simulator for the MVP. The outbox consumer and simulator receipt share a transaction, which makes retry and exactly-once behavior independently testable.
- Use Next.js same-origin proxying and in-memory bearer tokens for the portal. A browser reload requires authentication again.
