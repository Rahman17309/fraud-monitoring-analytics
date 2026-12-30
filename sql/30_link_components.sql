-- Linked groups of accounts as known at {asof}: connected components of account_pairs, in SQL with a recursive CTE.
-- Each account starts as its own label; the recursion walks every link known by {asof}; an account's group is the smallest
-- account id it can reach. UNION (not UNION ALL) drops rows already found, so the recursion stops when nothing new is reachable.

CREATE OR REPLACE TABLE link_components AS
WITH RECURSIVE e AS (
    SELECT a, b FROM account_pairs WHERE valid_from < TIMESTAMP '{asof}'
    UNION ALL
    SELECT b, a FROM account_pairs WHERE valid_from < TIMESTAMP '{asof}'),
reach(node, root) AS (
    SELECT DISTINCT a, a FROM e
    UNION
    SELECT e.b, r.root FROM reach r JOIN e ON e.a = r.node),
comp AS (SELECT node AS account_id, min(root) AS component FROM reach GROUP BY node)
SELECT account_id, component, count(*) OVER (PARTITION BY component) AS component_size
FROM comp;
