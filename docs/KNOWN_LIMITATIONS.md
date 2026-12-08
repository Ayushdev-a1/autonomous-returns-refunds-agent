# Known limitations

- External verification requires a Neon URL and authenticated Kaggle token in the local configuration. The real Olist archive and workflows have separate local PostgreSQL evidence.
- Olist orders are historical. A return filed through the API today is subject to the ordinary purchase-date window. The opt-in historical demo seeds controlled examples against the original source records.
- The simulator changes only PostgreSQL state. It supports three attempts and a terminal failure status. Operations can investigate failures through audit history. Terminal failures release the paid-balance reservation and require manual reconciliation.
- The optional FreeLLMAPI gateway requires an operator-supplied endpoint and model key. The local assistant accepts natural-language queries with a bounded vocabulary and returns a structured draft for supported inputs.
- This workspace initially had no Git metadata. Changes are available as workspace files.
