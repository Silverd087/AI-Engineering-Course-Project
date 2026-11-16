"""One-off builder for data/queries.jsonl (already committed; you do not need to run it).

    python data/build_queries.py

Sources
  * 60 queries reused from Project 0 (the reference SQL of data/items.jsonl there),
    so they are already known to run on the bookstore DB.
  * 102 new queries written by hand for this project, chosen to cover SQL whose
    plain-language meaning is easy to get wrong: LEFT JOIN vs WHERE, NOT EXISTS on
    an empty set, integer division, AND/OR precedence, LIMIT without ORDER BY,
    window functions, SQLite's bare-column rule, LIKE being case-insensitive...

Every query is executed against an in-memory copy of the DB; a query that errors
stops the build. `trap` is the subtle point a correct explanation must get right
(written by the item author, shown to labellers as a hint only AFTER they label).
Split: a fixed-seed random 40 dev / 122 test.
"""
import json
import random
import re
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
P0_ITEMS = HERE.parent.parent / "Project 0" / "data" / "items.jsonl"

# Traps for reused Project 0 queries (by Project 0 id).
P0_TRAPS = {
    "q005": "Counts orders of every status, including cancelled ones.",
    "q006": "Only shipped orders; revenue is quantity x unit_price (the price paid), not the book's list price.",
    "q007": "Ties at 3rd place are cut arbitrarily by LIMIT 3.",
    "q009": "Only one book even if several share the top price.",
    "q028": "Includes items from cancelled orders.",
    "q031": "Average is over all books, not per genre.",
    "q032": "Customers who never cancelled -- includes customers with no orders at all.",
    "q033": "Books never in a cancelled order -- includes books never ordered at all.",
    "q034": "BETWEEN is inclusive of both dates.",
    "q035": "Only 2023; months with no orders do not appear.",
    "q038": "Returns every book from the latest year, not just one.",
    "q041": "Average units per order (over orders that have items); the * 1.0 avoids integer division.",
    "q044": "Spend includes cancelled orders.",
    "q046": "Customers whose country is also the country of at least one author.",
    "q049": "Excludes cancelled orders before summing.",
    "q050": "Percentage of orders that are cancelled, one decimal; 100.0 forces decimal division.",
    "q051": "Only one genre even if two tie on average price.",
    "q054": "The second most expensive book (OFFSET 1 skips the first).",
    "q056": "LIKE is case-insensitive in SQLite, and the space after 'The' matters.",
    "q058": "Customers who bought a book by an author from their own country.",
    "q060": "Genres with no book in any 'placed' order -- includes genres never ordered.",
}

NEW = [
    ("SELECT a.name, COUNT(b.id) AS n_books FROM authors a LEFT JOIN books b ON b.author_id = a.id GROUP BY a.id ORDER BY n_books DESC;",
     "LEFT JOIN keeps authors with no books, who get a count of 0."),
    ("SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.id IS NULL;",
     "Customers who have never placed any order (anti-join)."),
    ("SELECT c.name, COUNT(o.id) AS shipped_orders FROM customers c LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'shipped' GROUP BY c.id;",
     "The status filter is in the ON clause, so every customer is listed; those with no shipped orders get 0."),
    ("SELECT c.name, COUNT(o.id) AS shipped_orders FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.status = 'shipped' GROUP BY c.id;",
     "The WHERE on the orders table removes customers with no shipped orders, so the LEFT JOIN acts like an inner join."),
    ("SELECT title, price, RANK() OVER (ORDER BY price DESC) AS price_rank FROM books;",
     "RANK gives tied prices the same rank and skips the next numbers."),
    ("SELECT genre, title, price FROM (SELECT genre, title, price, ROW_NUMBER() OVER (PARTITION BY genre ORDER BY price DESC) AS rn FROM books) WHERE rn = 1;",
     "Exactly one book per genre; a tie for the top price is broken arbitrarily."),
    ("SELECT title, price, price - AVG(price) OVER () AS diff_from_avg FROM books;",
     "Each book's price minus the average price of all books; negative means cheaper than average."),
    ("SELECT order_date, COUNT(*) OVER (ORDER BY order_date) AS running_orders FROM orders;",
     "Running total of orders by date (orders on the same date get the same running count)."),
    ("WITH spend AS (SELECT o.customer_id, SUM(oi.quantity * oi.unit_price) AS total FROM orders o JOIN order_items oi ON oi.order_id = o.id GROUP BY o.customer_id) SELECT c.name, ROUND(s.total, 2) FROM spend s JOIN customers c ON c.id = s.customer_id WHERE s.total > (SELECT AVG(total) FROM spend);",
     "Customers whose total spend is above the average customer's spend; cancelled orders are included."),
    ("SELECT title FROM books WHERE price > 20 OR genre = 'Poetry' AND stock > 20;",
     "AND binds tighter than OR: any book over 20, plus Poetry books with stock over 20."),
    ("SELECT title FROM books WHERE (price > 20 OR genre = 'Poetry') AND stock > 20;",
     "The stock condition applies to both branches because of the parentheses."),
    ("SELECT COUNT(*) / 2 FROM books;",
     "Integer division: half the number of books, rounded down."),
    ("SELECT SUM(stock) / COUNT(*) FROM books;",
     "Integer division: the average stock per book with the decimals cut off."),
    ("SELECT AVG(stock) FROM books;",
     "Average stock per book as a decimal number."),
    ("SELECT name FROM customers WHERE email LIKE '%@example.com';",
     "Customers whose email ends with @example.com."),
    ("SELECT title FROM books WHERE title LIKE '%salt%';",
     "LIKE is case-insensitive in SQLite, so titles containing 'Salt' match."),
    ("SELECT title FROM books WHERE title GLOB '*Salt*';",
     "GLOB is case-sensitive: titles containing 'Salt' with a capital S."),
    ("SELECT genre, GROUP_CONCAT(title, '; ') FROM books GROUP BY genre;",
     "One row per genre with all its titles joined into one text, separated by '; '."),
    ("SELECT a.name, MAX(b.price), b.title FROM authors a JOIN books b ON b.author_id = a.id GROUP BY a.id;",
     "SQLite returns the title of the book that has the max price for each author."),
    ("SELECT title, published_year FROM books ORDER BY published_year DESC, title ASC LIMIT 3;",
     "Three newest books; ties on year are broken alphabetically by title."),
    ("SELECT DISTINCT country FROM customers UNION SELECT DISTINCT country FROM authors;",
     "Every country that has a customer or an author, each listed once."),
    ("SELECT country FROM customers INTERSECT SELECT country FROM authors;",
     "Countries that have both a customer and an author."),
    ("SELECT country FROM authors EXCEPT SELECT country FROM customers;",
     "Author countries with no customer from that country."),
    ("SELECT name FROM customers c WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id AND o.status = 'cancelled');",
     "Customers with at least one cancelled order, each listed once."),
    ("SELECT name FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id AND o.status = 'shipped');",
     "Customers with no shipped order -- includes customers with no orders at all."),
    ("SELECT b.title, (SELECT COUNT(*) FROM order_items oi WHERE oi.book_id = b.id) AS times_ordered FROM books b ORDER BY times_ordered DESC;",
     "Counts order lines, not copies sold; books never ordered show 0."),
    ("SELECT b.title, COALESCE(SUM(oi.quantity), 0) AS units FROM books b LEFT JOIN order_items oi ON oi.book_id = b.id GROUP BY b.id ORDER BY units ASC LIMIT 5;",
     "Five least-sold books by copies, books never sold count as 0; includes cancelled orders."),
    ("SELECT o.id, o.order_date, julianday(o.order_date) - julianday(c.signup_date) AS days_after_signup FROM orders o JOIN customers c ON c.id = o.customer_id;",
     "For each order, how many days after the customer signed up it was placed."),
    ("SELECT name, signup_date FROM customers WHERE signup_date >= date('2023-01-01', '-6 months');",
     "Customers who signed up on or after 2022-07-01."),
    ("SELECT strftime('%Y', order_date) AS yr, COUNT(*) FROM orders GROUP BY yr;",
     "Number of orders per year, all statuses."),
    ("SELECT c.name, MIN(o.order_date) AS first_order FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.id;",
     "Date of each customer's first order, any status; customers with no orders are not listed."),
    ("SELECT c.name, MAX(o.order_date) FROM customers c JOIN orders o ON o.customer_id = c.id WHERE o.status <> 'cancelled' GROUP BY c.id HAVING COUNT(*) >= 2;",
     "Only customers with at least two non-cancelled orders, with the latest such order date."),
    ("SELECT CASE WHEN stock = 0 THEN 'out' WHEN stock < 10 THEN 'low' ELSE 'ok' END AS level, COUNT(*) FROM books GROUP BY level;",
     "Counts books per stock level; a level with no books does not appear."),
    ("SELECT title, IIF(published_year >= 2020, 'recent', 'older') AS age FROM books;",
     "2020 itself counts as recent."),
    ("SELECT genre, SUM(CASE WHEN published_year >= 2020 THEN 1 ELSE 0 END) AS recent, COUNT(*) AS total FROM books GROUP BY genre;",
     "Per genre: how many books are from 2020 or later, and how many books in total."),
    ("SELECT status, ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM orders), 1) AS pct FROM orders GROUP BY status;",
     "Share of all orders in each status, as a percentage with one decimal."),
    ("SELECT o.id, SUM(oi.quantity) FROM orders o JOIN order_items oi ON oi.order_id = o.id GROUP BY o.id HAVING SUM(oi.quantity) = (SELECT MAX(q) FROM (SELECT SUM(quantity) AS q FROM order_items GROUP BY order_id));",
     "All orders tied for the most copies, not just one."),
    ("SELECT b.title, b.price, oi.unit_price FROM order_items oi JOIN books b ON b.id = oi.book_id WHERE oi.unit_price < b.price;",
     "Order lines where the book was sold below its current list price; a book can appear more than once."),
    ("SELECT DISTINCT b.title FROM order_items oi JOIN books b ON b.id = oi.book_id WHERE oi.unit_price <> b.price;",
     "Books sold at least once at a price different from the list price (higher or lower)."),
    ("SELECT a1.name, a2.name FROM authors a1 JOIN authors a2 ON a1.country = a2.country AND a1.id < a2.id;",
     "Pairs of different authors from the same country, each pair once."),
    ("SELECT b1.title, b2.title FROM books b1 JOIN books b2 ON b1.author_id = b2.author_id AND b1.id < b2.id;",
     "Pairs of different books by the same author, each pair listed once."),
    ("SELECT title FROM books WHERE author_id IN (SELECT id FROM authors WHERE country IN ('Japan', 'China'));",
     "Books by authors from Japan or China."),
    ("SELECT title, price FROM books WHERE price = (SELECT MIN(price) FROM books WHERE genre = 'Fiction');",
     "Any book (of any genre) whose price equals the cheapest Fiction price."),
    ("SELECT title FROM books b WHERE price > (SELECT AVG(price) FROM books WHERE genre = b.genre);",
     "Correlated subquery: books priced above the average of their own genre."),
    ("SELECT genre, COUNT(*) FROM books WHERE price > 15 GROUP BY genre HAVING COUNT(*) >= 2 ORDER BY COUNT(*) DESC;",
     "Only books over 15 are counted, then genres with at least two such books are kept."),
    ("SELECT genre, MIN(price), MAX(price), MAX(price) - MIN(price) AS spread FROM books GROUP BY genre;",
     "Per genre: cheapest price, dearest price and the gap between them."),
    ("SELECT COUNT(*), COUNT(DISTINCT genre), COUNT(DISTINCT author_id) FROM books;",
     "One row: number of books, number of genres, number of authors who have books."),
    ("SELECT c.country, COUNT(DISTINCT c.id) AS customers, COUNT(o.id) AS orders FROM customers c LEFT JOIN orders o ON o.customer_id = c.id GROUP BY c.country;",
     "Per customer country: number of customers and number of their orders (customers without orders still count)."),
    ("SELECT title FROM books ORDER BY RANDOM() LIMIT 1;",
     "One random book; the result changes between runs."),
    ("SELECT title FROM books LIMIT 5;",
     "No ORDER BY: five books in no guaranteed order, not the 'first' or 'top' five by anything."),
    ("SELECT * FROM orders WHERE status IN ('placed', 'shipped') AND order_date > '2023-06-30';",
     "Non-cancelled orders strictly after June 30, 2023; all order columns."),
    ("SELECT * FROM books WHERE genre != 'Fiction' AND genre != 'Sci-Fi';",
     "All columns of books that are neither Fiction nor Sci-Fi."),
    ("SELECT title FROM books WHERE genre NOT IN ('Fiction', 'Poetry') ORDER BY title;",
     "Books outside Fiction and Poetry, alphabetical."),
    ("SELECT name, LENGTH(name) FROM authors ORDER BY LENGTH(name) DESC LIMIT 1;",
     "The author with the longest name (counting spaces); one row even if tied."),
    ("SELECT UPPER(SUBSTR(name, 1, 1)) AS initial, COUNT(*) FROM customers GROUP BY initial;",
     "Number of customers per first letter of their name."),
    ("SELECT name, SUBSTR(email, INSTR(email, '@') + 1) AS domain FROM customers;",
     "The part of each email after the @ sign."),
    ("SELECT ROUND(SUM(oi.quantity * oi.unit_price), 2) FROM order_items oi JOIN orders o ON o.id = oi.order_id WHERE o.status != 'cancelled' AND o.order_date LIKE '2023%';",
     "2023 revenue from non-cancelled (placed and shipped) orders."),
    ("SELECT strftime('%m', order_date) AS m, ROUND(SUM(oi.quantity * oi.unit_price), 2) FROM orders o JOIN order_items oi ON oi.order_id = o.id GROUP BY m ORDER BY m;",
     "Groups by calendar month only, so the same month of different years is added together; includes cancelled orders."),
    ("SELECT b.genre, a.country, COUNT(*) FROM books b JOIN authors a ON a.id = b.author_id GROUP BY b.genre, a.country;",
     "Number of books for each combination of genre and author country."),
    ("SELECT a.name, ROUND(AVG(b.price), 2) FROM authors a JOIN books b ON b.author_id = a.id GROUP BY a.id HAVING AVG(b.price) > (SELECT AVG(price) FROM books);",
     "Authors whose average book price is above the average price of all books."),
    ("WITH monthly AS (SELECT strftime('%Y-%m', order_date) AS m, COUNT(*) AS n FROM orders GROUP BY m) SELECT m, n, n - LAG(n) OVER (ORDER BY m) AS change FROM monthly;",
     "Orders per month and the change from the previous month that has orders; the first month's change is empty (NULL)."),
    ("SELECT c.name, SUM(oi.quantity * oi.unit_price) AS spend, RANK() OVER (ORDER BY SUM(oi.quantity * oi.unit_price) DESC) AS rnk FROM customers c JOIN orders o ON o.customer_id = c.id JOIN order_items oi ON oi.order_id = o.id GROUP BY c.id;",
     "Ranks customers by total spend, cancelled orders included; ties share a rank."),
    ("SELECT title, stock, SUM(stock) OVER (ORDER BY stock DESC) AS cumulative FROM books;",
     "Running total of stock from the best-stocked book down; books with equal stock share a running total."),
    ("SELECT title, NTILE(4) OVER (ORDER BY price) AS quartile FROM books;",
     "Splits books into 4 equal-sized price groups; 1 is the cheapest quarter."),
    ("SELECT genre, title, price FROM books b WHERE (SELECT COUNT(*) FROM books b2 WHERE b2.genre = b.genre AND b2.price > b.price) < 2 ORDER BY genre, price DESC;",
     "Top two most expensive books per genre; ties can give more than two."),
    ("SELECT o.id FROM orders o LEFT JOIN order_items oi ON oi.order_id = o.id WHERE oi.id IS NULL;",
     "Orders that contain no items."),
    ("SELECT COUNT(*) FROM orders o JOIN order_items oi ON oi.order_id = o.id;",
     "Counts order lines (order items), not orders."),
    ("SELECT COUNT(DISTINCT o.id) FROM orders o JOIN order_items oi ON oi.order_id = o.id JOIN books b ON b.id = oi.book_id WHERE b.genre = 'Fantasy';",
     "Number of orders containing at least one Fantasy book, any status."),
    ("SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.id HAVING SUM(o.status = 'cancelled') = 0;",
     "Customers with at least one order and no cancelled orders (customers with no orders are excluded)."),
    ("SELECT c.name FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.id HAVING COUNT(DISTINCT o.status) = 1;",
     "Customers whose orders all have the same status (includes customers with a single order)."),
    ("SELECT name FROM customers WHERE country = 'UK' AND signup_date < '2022-01-01' ORDER BY signup_date;",
     "UK customers who signed up before 2022, earliest first."),
    ("SELECT * FROM customers ORDER BY signup_date DESC LIMIT 3;",
     "The three most recently signed-up customers, all columns."),
    ("SELECT country, MIN(signup_date) FROM customers GROUP BY country ORDER BY 2;",
     "ORDER BY 2 sorts by the second column: earliest signup date per country, oldest first."),
    ("SELECT b.title, a.name FROM books b JOIN authors a ON a.id = b.author_id WHERE b.genre = 'Fiction' AND a.country <> 'Spain' ORDER BY b.price;",
     "Fiction books not by Spanish authors, cheapest first."),
    ("SELECT a.country, ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue FROM authors a JOIN books b ON b.author_id = a.id JOIN order_items oi ON oi.book_id = b.id GROUP BY a.country ORDER BY revenue DESC;",
     "Sales revenue by author country; includes cancelled orders."),
    ("SELECT title FROM books WHERE stock BETWEEN 10 AND 20 AND price NOT BETWEEN 15 AND 20;",
     "Stock 10-20 inclusive, and price below 15 or above 20."),
    ("SELECT published_year / 10 * 10 AS decade, COUNT(*) FROM books GROUP BY decade;",
     "Integer division turns a year into its decade (2018 -> 2010)."),
    ("SELECT ROUND(price) AS rounded, COUNT(*) FROM books GROUP BY rounded HAVING COUNT(*) > 1;",
     "Whole-number prices (rounded) that are shared by more than one book."),
    ("SELECT CAST(price AS INTEGER) FROM books WHERE genre = 'Poetry';",
     "CAST truncates: 9.50 becomes 9, not 10."),
    ("SELECT title, price * 0.9 AS sale_price FROM books WHERE genre = 'Mystery';",
     "Mystery books with a 10% discounted price; nothing is changed in the database."),
    ("SELECT title, stock * price AS inventory_value FROM books ORDER BY inventory_value DESC LIMIT 3;",
     "Three books with the highest stock value (copies in stock x list price)."),
    ("SELECT SUM(stock * price) FROM books WHERE published_year < 2018;",
     "Total stock value of books published before 2018 (2018 excluded)."),
    ("SELECT o.status, ROUND(AVG(t.total), 2) FROM orders o JOIN (SELECT order_id, SUM(quantity * unit_price) AS total FROM order_items GROUP BY order_id) t ON t.order_id = o.id GROUP BY o.status;",
     "Average order value per status (value computed per order first)."),
    ("SELECT c.name, COUNT(*) FROM customers c JOIN orders o ON o.customer_id = c.id JOIN order_items oi ON oi.order_id = o.id GROUP BY c.id;",
     "Counts order lines per customer, not orders and not copies."),
    ("SELECT customer_id, COUNT(*) FROM orders GROUP BY customer_id ORDER BY COUNT(*) DESC LIMIT 1;",
     "Returns a customer id (not a name); only one row even if several customers tie."),
    ("SELECT b.title FROM books b JOIN order_items oi ON oi.book_id = b.id JOIN orders o ON o.id = oi.order_id JOIN customers c ON c.id = o.customer_id WHERE c.country = 'Japan' GROUP BY b.id HAVING COUNT(DISTINCT c.id) >= 1;",
     "Books bought by at least one customer from Japan, any status; the HAVING is always true here."),
    ("SELECT title FROM books WHERE id IN (SELECT book_id FROM order_items GROUP BY book_id HAVING COUNT(DISTINCT order_id) >= 3);",
     "Books that appear in at least three different orders."),
    ("SELECT a.name FROM authors a WHERE NOT EXISTS (SELECT 1 FROM books b WHERE b.author_id = a.id AND b.price < 15);",
     "Authors with no book under 15 -- authors with no books at all would also be listed."),
    ("SELECT a.name FROM authors a WHERE (SELECT MIN(price) FROM books b WHERE b.author_id = a.id) >= 15;",
     "Authors whose cheapest book is at least 15; authors with no books are NOT listed (MIN is NULL)."),
    ("SELECT name FROM customers WHERE id NOT IN (SELECT customer_id FROM orders WHERE order_date >= '2023-07-01');",
     "Customers with no order on or after 2023-07-01 -- includes customers who never ordered."),
    ("SELECT COUNT(*) FROM customers WHERE email NOT LIKE '%.com';",
     "Number of customers whose email does not end in .com."),
    ("SELECT genre FROM books GROUP BY genre HAVING MIN(stock) > 10;",
     "Genres where every book has more than 10 in stock."),
    ("SELECT genre FROM books GROUP BY genre HAVING SUM(stock) > 50 AND COUNT(*) < 4;",
     "Genres with fewer than 4 books but more than 50 copies in stock in total."),
    ("SELECT title FROM books WHERE published_year = 2022 OR published_year = 2023 ORDER BY published_year, price DESC;",
     "Books from 2022 or 2023, by year, then most expensive first within a year."),
    ("SELECT title, price FROM books ORDER BY price DESC LIMIT 3 OFFSET 3;",
     "The 4th to 6th most expensive books."),
    ("SELECT o.id, c.name, o.order_date FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.status = 'placed' ORDER BY o.order_date ASC LIMIT 1;",
     "The oldest order that is still only 'placed' (not shipped or cancelled)."),
    ("SELECT DISTINCT a.name FROM authors a JOIN books b ON b.author_id = a.id WHERE b.genre IN ('Poetry', 'Fantasy');",
     "Authors with at least one Poetry or Fantasy book, each once."),
    ("SELECT a.name FROM authors a JOIN books b ON b.author_id = a.id GROUP BY a.id HAVING COUNT(DISTINCT b.genre) > 1;",
     "Authors who have written in more than one genre."),
    ("SELECT b.title, SUM(oi.quantity) AS units FROM books b JOIN order_items oi ON oi.book_id = b.id JOIN orders o ON o.id = oi.order_id WHERE o.status = 'shipped' GROUP BY b.id HAVING units >= 2 ORDER BY units DESC;",
     "Books with at least 2 copies in shipped orders, best-selling first."),
    ("SELECT MAX(total) FROM (SELECT order_id, SUM(quantity * unit_price) AS total FROM order_items GROUP BY order_id);",
     "The value of the single most valuable order, any status."),
    ("SELECT ROUND(AVG(n), 2) FROM (SELECT COUNT(*) AS n FROM orders GROUP BY customer_id);",
     "Average number of orders per customer, counting only customers who have ordered."),
    ("SELECT c.name, o.order_date, o.status FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.name LIKE 'A%' OR c.name LIKE 'M%' ORDER BY c.name, o.order_date;",
     "Orders of customers whose name starts with A or M (case-insensitive), by customer then date."),
]


def tag(sql):
    s = sql.upper()
    feats = []
    checks = [
        ("left_join", r"\bLEFT JOIN\b"), ("join", r"\bJOIN\b"), ("subquery", r"\(\s*SELECT\b"),
        ("cte", r"^\s*WITH\b"), ("window", r"\bOVER\s*\("), ("case", r"\bCASE\b|\bIIF\("),
        ("group_by", r"\bGROUP BY\b"), ("having", r"\bHAVING\b"), ("order_by", r"\bORDER BY\b"),
        ("limit", r"\bLIMIT\b"), ("distinct", r"\bDISTINCT\b"), ("set_op", r"\bUNION\b|\bINTERSECT\b|\bEXCEPT\b"),
        ("exists", r"\bEXISTS\b"), ("date_fn", r"STRFTIME|JULIANDAY|\bDATE\("), ("like", r"\bLIKE\b|\bGLOB\b"),
        ("aggregate", r"\b(COUNT|SUM|AVG|MIN|MAX|GROUP_CONCAT)\("),
    ]
    for name, pat in checks:
        if re.search(pat, s):
            feats.append(name)
    if "left_join" in feats and s.count(" JOIN ") == s.count(" LEFT JOIN "):
        feats.remove("join")  # every join is a LEFT JOIN
    return feats


def main():
    con = sqlite3.connect(":memory:")
    con.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    con.executescript((HERE / "seed.sql").read_text(encoding="utf-8"))

    rows = []
    for line in P0_ITEMS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            it = json.loads(line)
            rows.append({"sql": it["reference_sql"], "source": f"project0:{it['id']}",
                         "trap": P0_TRAPS.get(it["id"], "")})
    for sql, trap in NEW:
        rows.append({"sql": sql, "source": "new", "trap": trap})

    seen = set()
    for r in rows:
        assert r["sql"] not in seen, f"duplicate query: {r['sql']}"
        seen.add(r["sql"])
        cur = con.execute(r["sql"])  # raises on a broken query
        r["result_rows"] = len(cur.fetchall())

    rng = random.Random(496)
    dev_idx = set(rng.sample(range(len(rows)), 40))
    out = []
    for i, r in enumerate(rows):
        out.append({"id": f"x{i + 1:03d}", "sql": r["sql"], "features": tag(r["sql"]),
                    "trap": r["trap"], "source": r["source"], "result_rows": r["result_rows"],
                    "split": "dev" if i in dev_idx else "test"})
    path = HERE / "queries.jsonl"
    path.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in out), encoding="utf-8")
    n_dev = sum(o["split"] == "dev" for o in out)
    print(f"{len(out)} queries ({n_dev} dev / {len(out) - n_dev} test), "
          f"{sum(1 for o in out if o['result_rows'] == 0)} with an empty result -> {path}")


if __name__ == "__main__":
    main()
