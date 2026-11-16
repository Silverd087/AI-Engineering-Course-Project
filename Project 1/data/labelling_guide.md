# Labelling Guide — Explaining a SQL Query in Plain Words

**The task.** The system gets the bookstore schema (`data/schema.sql`) and one SQLite query. It must explain, for a store manager who does not read SQL, **what the query returns**. You decide whether one explanation is good enough to hand to that manager.

**What you see when labelling.** The query, the schema, a preview of what the query really returns on our database (column names, row count, first rows), and the explanation. You do **not** see the other labeller's label, the judge's verdict or how the explanation was made. Label alone; do not discuss items until both of you are done.

**What you record.** `verdict` (PASS / FAIL), the main `failure_type` if FAIL, a `score` from 1 to 5, and a one-line note for every FAIL. If the *query itself* is unclear or broken so that nobody could judge an explanation, mark **DROP** with a reason instead.

<!-- RULES:START -->
## Verdict rules

An explanation **PASSES** only if all four hold. Otherwise it **FAILS**.

1. **Correct** — every statement about what the query does or returns is true for this query. One false claim about *which rows* or *which values* come back is a FAIL, even if the rest is excellent.
2. **Complete** — it mentions every part that changes *which rows or values come back*:
   - which records are counted or listed (each table that matters), and every filter (`WHERE`, `HAVING`, `ON` conditions, `DISTINCT`);
   - what is grouped, and what is computed (count, sum, average, min/max, percentage, rank...);
   - `LIMIT`/`OFFSET` and the ordering they depend on ("the 3 most expensive");
   - semantics that change the answer: a `LEFT JOIN` keeping rows with no match, a filter on the right table that cancels that, integer division dropping decimals, `NOT IN`/`NOT EXISTS` including records that have nothing at all, AND binding tighter than OR, a `LIMIT` with no `ORDER BY` giving arbitrary rows.
3. **Nothing made up** — no tables, columns, conditions, sort orders or business meaning that the query does not have (e.g. saying "shipped orders" when the query counts all statuses, or "per year" when it groups by month).
4. **Understandable** — a manager could act on it. SQL words are fine only if explained; an explanation that just reads the SQL back ("it SELECTs title FROM books WHERE...") FAILS as *unclear*.

**Not required (do not fail for these alone):** the sort order of the output when there is no `LIMIT` (mentioning it is nice); rounding to N decimals; column aliases; how ties are broken when the query itself does not decide; the exact SQL function names; the result being empty on our data. Length does not matter: a short correct explanation beats a long one. Extra words that add nothing are neutral, not a plus.

**Failure types** (pick the main one): `incorrect` (a false claim about the result) · `incomplete` (a result-changing part is missing) · `hallucinated` (adds something the query does not do) · `unclear` (jargon, SQL read back, or so confusing a manager would misread it). If two apply, choose the first one in this list.

## Score (1–5)

| Score | Meaning | Verdict |
|---|---|---|
| 5 | Correct, complete, clear; points out the subtle part when there is one | PASS |
| 4 | Correct and complete; a small wording issue or a missed "nice to have" | PASS |
| 3 | Mostly right, but one result-changing detail is missing or vague | FAIL |
| 2 | One clear error about the result, or a made-up condition | FAIL |
| 1 | Wrong about the main point, explains a different query, or unreadable | FAIL |
<!-- RULES:END -->

## Examples

**Query:** `SELECT c.name, COUNT(o.id) FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.status = 'shipped' GROUP BY c.id;`

- **PASS (5):** "For each customer who has at least one shipped order, their name and how many shipped orders they have. Customers with no shipped orders are not listed — the status filter removes them even though the query starts from all customers."
- **FAIL (2, incorrect):** "Every customer with the number of shipped orders they have; customers with none show 0." — the WHERE removes those customers, so "show 0" is false.

**Query:** `SELECT title FROM books ORDER BY price ASC LIMIT 5;`

- **PASS (4):** "The titles of the five cheapest books."
- **FAIL (3, incomplete):** "Lists book titles sorted from cheapest to most expensive." — misses that only five come back.
- **FAIL (1, unclear):** "SELECTs the title column FROM books, ORDER BY price ASC with LIMIT 5." — the SQL read back.

**Query:** `SELECT SUM(stock) / COUNT(*) FROM books;`

- **PASS (5):** "The average number of copies in stock per book, as a whole number (decimals are cut off because both numbers are integers)."
- **PASS (4):** "The average stock per book." — integer division here changes the value only slightly; still PASS, but 5 needs the truncation.
- **FAIL (2, hallucinated):** "The average stock per book in each genre." — there is no grouping.

**Query:** `SELECT name FROM customers WHERE id NOT IN (SELECT customer_id FROM orders WHERE status = 'cancelled');`

- **PASS (5):** "Customers who have never had an order cancelled — this includes customers who never ordered anything."
- **PASS (4):** "Names of customers with no cancelled orders."
- **FAIL (2, incorrect):** "Customers whose orders were all shipped." — wrong: placed orders are allowed too, and customers with no orders are included.

## Edge cases we agreed on

- If the query uses `quantity * unit_price`, "revenue", "spend" or "sales value" are fine names; "price of the book" is not (it is the price paid on that order line).
- "Customers" for a query that returns `customer_id` only is fine if it says it returns their id.
- An explanation that adds a correct, harmless observation ("this includes cancelled orders") is good, not hallucinated.
- If the explanation hedges ("probably", "it might") about something the query states clearly, treat the hedge as a claim: wrong hedge → FAIL.

## How the set was built and labelled

See `data/README.md`: where the queries and explanations come from, the two-labeller process, the agreement numbers and the items we dropped.
