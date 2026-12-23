-- Each rule finds bad rows and records why they were rejected.
TRUNCATE rejected_transactions, transactions;

-- Rule 1: amount is missing or not a number
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'invalid_amount'
FROM raw_transactions
WHERE amount IS NULL OR amount !~ '^-?[0-9]+(\.[0-9]+)?$';

-- Rule 2: amount is zero or negative
-- CASE makes sure we only convert values that look like numbers.
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'non_positive_amount'
FROM raw_transactions
WHERE CASE WHEN amount ~ '^-?[0-9]+(\.[0-9]+)?$' THEN amount::numeric <= 0 ELSE false END;

-- Rule 3: date is not in the expected format
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'invalid_date'
FROM raw_transactions
WHERE occurred_at IS NULL OR occurred_at !~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$';

-- Rule 4: customer does not exist
INSERT INTO rejected_transactions
SELECT r.row_id, r.transaction_id, 'unknown_customer'
FROM raw_transactions r
LEFT JOIN customers c USING (customer_id)
WHERE c.customer_id IS NULL;

-- Rule 5: transaction_id was already used (keep the first copy)
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'duplicate_id'
FROM (
    SELECT row_id, transaction_id,
           ROW_NUMBER() OVER (PARTITION BY transaction_id ORDER BY row_id) AS copy_number
    FROM raw_transactions
) numbered
WHERE copy_number > 1;

-- Rule 6: currency is not one we support
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'unsupported_currency'
FROM raw_transactions
WHERE currency IS NULL OR currency NOT IN ('CAD', 'USD', 'EUR');

-- Rule 7: date is in the future (after 2026-12-31)
-- CASE makes sure we only convert values that look like dates.
INSERT INTO rejected_transactions
SELECT row_id, transaction_id, 'future_date'
FROM raw_transactions
WHERE CASE WHEN occurred_at ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$' THEN occurred_at::timestamp >= '2027-01-01' ELSE false END;
-- Rows with no rejection reason are clean.
INSERT INTO transactions
SELECT transaction_id, customer_id, occurred_at::timestamp, amount::numeric, currency, type, country
FROM raw_transactions r
WHERE NOT EXISTS (SELECT 1 FROM rejected_transactions x WHERE x.row_id = r.row_id);
