# Fraud Alert Investigator

Finds suspicious bank transactions, investigates each alert with an AI agent,
and gives a human reviewer a case report to approve or dismiss.

**All data is synthetic.** No real customers or transactions are used.

![Dashboard](docs/dashboard.png)

## How it works
1. **Validate.** 52,057 transactions load into PostgreSQL. SQL rules reject bad rows and record why.
2. **Detect.** Python rules flag three patterns: structuring, rapid movement of funds, and account takeover.
3. **Rank.** A logistic regression model puts the alerts most likely to be real first.
4. **Investigate.** An AI agent chooses which lookups to run, then drafts a case report with evidence.
5. **Review.** A person makes the decision in a JavaScript dashboard.

## Results on synthetic data
| Measure | Result |
|---|---|
| Suspicious customers caught by the rules | 70 of 90 (78%) |
| Alerts that were real, rules only | 49% |
| Alerts that were real in the model's top 50 | 86% |

The model is scored on alerts it was not trained on. The data includes honest
customers who look suspicious: cash businesses, travellers and people making
large one-off payments. Results on real data would differ.

## Agent safety
- It can only use four read-only lookups, locked to the customer in the alert. It cannot write SQL.
- A report is rejected if it cites a transaction the agent never looked up.
- It stops after eight turns and only recommends. A person decides.

## Run it (Mac)
1. Install [Postgres.app](https://postgresapp.com), open it and click Initialize.
2. Double-click any database to open a SQL window, then run `CREATE DATABASE fraud;`
3. In Terminal, from this folder:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python src/generate_data.py
python src/load.py
python src/detect.py
python src/investigate.py --offline --limit 25
python src/app.py
```

Then open http://localhost:8000. Run the tests with `pytest`.

`--offline` uses a fixed template, not AI. To run the AI agent, get a key from
the Claude Console (usage is billed), then:

```
export ANTHROPIC_API_KEY=your-key
python src/investigate.py --limit 3
```

Never commit your key to GitHub. The dashboard has no login, so run it only on your own computer.

## Next steps
- [ ] Validation rules 6 and 7 in `sql/02_validate.sql`
- [ ] Catch more of the 20 customers the rules miss
- [ ] Compare the agent's recommendations with the answer key
- [ ] Add a login, then host on AWS

Built from an AI-assisted starter.
