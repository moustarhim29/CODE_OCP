-- DQ_POI_004: Item — Validity on item number
-- Domain : PO_Items    Table : PO_Items
-- Numéro de poste : numérique, multiple de 10, entre 10 et 99990

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_003).
SELECT
    t.*,
    'Numéro de poste invalide (attendu: multiple de 10 entre 10 et 99990)' AS validation_issue
FROM (
    SELECT
        PO_Items.*,
        REGEXP_REPLACE(
            TRIM(CAST("Item" AS VARCHAR)),
            '\.0$', ''
        ) AS item_clean
    FROM PO_Items
) t
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND t.item_clean IS NOT NULL
    AND t.item_clean NOT IN ('', 'nan', 'None')
    AND (
        NOT REGEXP_MATCHES(t.item_clean, '^\d+$')
        OR CAST(t.item_clean AS INTEGER) % 10 <> 0
        OR CAST(t.item_clean AS INTEGER) < 10
        OR CAST(t.item_clean AS INTEGER) > 99990
    );
