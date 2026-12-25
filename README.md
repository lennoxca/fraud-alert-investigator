# Fraud Alert Investigator

**Sheikh Lennox Zvinowanda · Data Science portfolio**

If a reviewer can investigate only 50 alerts, which ones should come first?
On this synthetic dataset, sorting by dollar value puts 24 positive cases in
the first 50. The logistic regression ranking puts **42** there. A reviewer
still makes the decision.

![Review dashboard with a recorded decision](docs/dashboard.png)

## Run locally on a Mac

Use Python 3.12 and PostgreSQL 16 or newer. Start PostgreSQL in Postgres.app,
then open its SQL window and run this once in a **new** database:

```sql
CREATE DATABASE fraud_review;
```

From the repository root in Terminal:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python src/generate_data.py
python src/load.py
python src/detect.py demo
python src/investigate.py --offline --limit 40
python -m pytest -q
python src/app.py
```

Open [the local dashboard](http://127.0.0.1:8000). Stop the server with
Control+C. The default connection is `postgresql://localhost/fraud_review`.
If your setup differs, set `DATABASE_URL` locally. Do not commit credentials.
The app has no login. Keep it on loopback and use only synthetic records.

The repository does not include transaction files. The generator uses seed 42.
Running it again overwrites the generated JSON files. The loader accepts one input snapshot per database:
an identical load is a no-op. For a changed dataset, use a fresh database.
The earlier version used destructive table resets; do not point it at this database.

## Two cases to try

- **C1096:** Eight card payments total CAD 7,415.59. All eight exceeded the
  median of the customer's earlier CAD card payments (CAD 161.68). Open
  **Cited transactions** to inspect the rows behind the report.
- **C0653:** A large incoming transfer was followed by an outgoing transfer.
  This is the first false alarm in the demo ranking, at position 33. The
  template asks for more information. A large transfer is not proof of fraud.

The screenshot shows a test session with two recorded decisions. See the [mobile layout](docs/mobile.png). A new database
starts with no decisions. Reports are added only for alerts without a report,
and one decision per report is recorded. Repeating the investigation command
moves to the next uninvestigated alerts. A second decision returns HTTP 409.
The dashboard score represents review priority, not a calibrated probability.

## Results on the seed-42 synthetic data

| Check | Result |
| --- | ---: |
| Raw rows / clean rows | 52,057 / 51,432 |
| Planted errors matched by ID and reason | 625 / 625 |
| Clean CAD rows eligible for the rules | 48,533 |
| Suspicious customers caught by the rules | 70 / 90 (77.8%) |
| Positive alerts in the full queue | 70 / 144 (48.6%) |
| Positive alerts in the first 50 by total amount | 24 / 50 (48%) |
| Positive alerts in the first 50 by logistic regression | 42 / 50 (84%) |
| Average precision, five customer-grouped folds | 0.9013 |
| Average precision, November onward holdout | 0.9524 (32 alerts) |

A positive alert contains at least one transaction in the synthetic answer key.
The model ranks alerts, so it cannot recover the 20 customers the rules missed.
The time holdout trained on alerts ending before November 1, 2026 and tested on
the remaining 32, of which 22 were positive. It is a small check, not a claim
about performance at a bank. The generator creates both suspicious cases and
legitimate lookalikes, including travellers and cash businesses.

## How the pipeline works

1. PostgreSQL stages the raw fields as text. Validation records reasons for
   rejected rows, including impossible calendar dates and duplicate IDs.
2. The detector takes the first matching window for each customer and pattern:
   repeated cash deposits, a rapid transfer pair, or a burst of foreign card
   payments. These are demonstration rules, not regulatory thresholds.
3. Only CAD amounts are compared. The model uses the alert's count, total,
   duration, pattern and earlier activity. It marks missing history explicitly.
   Neither later transactions nor the answer key enter the features.
4. The demo uses five-fold out-of-fold scores. Every customer's alerts stay
   together, and the scaler is fitted inside each training fold. The comparison
   uses the same 50-alert review budget for both rankings.
5. The offline template uses fixed SQL lookups. The reviewer can inspect the
   cited transactions and nearby activity. The chart shows CAD only; the full
   table retains currency codes. The alert total is gross activity, not a loss.

## Train and score separately

```bash
python src/detect.py evaluate  # Print metrics without changing the queue
python src/detect.py train     # Save scaling parameters and coefficients to models/ranking.json
python src/detect.py score     # Rank without reading fraud_labels.json
```

The bundled model was trained on the full synthetic sample. Use it for inference,
not for reporting test performance on the same data. The saved model uses plain
JSON, not a pickle. Existing reports retain their original score and decision.
For a clean comparison, run each mode on a separate database.

## Optional AI reports

The offline workflow needs no API key and sends no records to a model provider.
For the optional agent, install `requirements-ai.txt`, configure
`ANTHROPIC_API_KEY` and `AGENT_MODEL` in your shell, then run
`python src/investigate.py --ai --limit 3`. This can incur charges and sends
synthetic case data to the provider. Five customer-scoped lookups are available.
The agent has eight turns and cannot record a decision. A cited ID must have
been returned by a lookup. That check does not guarantee a correct interpretation.
The original AI report screenshot is archived in [docs](docs/ai-case-report.png);
its baseline predates the CAD and time filters.

## Tests and limitations

Run `python -m pytest -q` for the local tests. For two additional PostgreSQL tests,
set `TEST_DATABASE_URL` to a disposable PostgreSQL 16+ database with permission to
create schemas. These tests use a temporary schema and roll it back.
The default suite uses simulated AI responses. It does not make a paid request.

The dataset uses a fixed end date of December 31, 2026. The detector ignores
non-CAD amounts rather than converting them. The dashboard is a local prototype,
not an authenticated banking system. The offline rules and the AI recommendation
are not independently validated for real-world decisions.

**Development note:** The starting project used an AI-assisted starter. This
revision also used ChatGPT for code changes, tests and documentation.
