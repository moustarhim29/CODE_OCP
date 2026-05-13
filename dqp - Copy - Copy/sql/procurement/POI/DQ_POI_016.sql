-- DQ_POI_016: Order Quantity — Validity (strictly positive)
-- Domain : PO_Items    Table : PO_Items
-- La quantité commandée doit être numérique strictement positive (> 0)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_015).
SELECT
    t.*,
    'Order Quantity invalide (attendu: valeur numérique > 0)' AS validation_issue
FROM (
    SELECT
        PO_Items.*,
        REGEXP_REPLACE(
            TRIM(CAST("Order Quantity" AS VARCHAR)),
            '\.0$', ''
        ) AS qty_clean
    FROM PO_Items
) t
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND t.qty_clean IS NOT NULL
    AND t.qty_clean NOT IN ('', 'nan', 'None')
    AND (
        NOT REGEXP_MATCHES(t.qty_clean, '^-?\d+(\.\d+)?$')
        OR CAST(t.qty_clean AS DOUBLE) <= 0
    );
