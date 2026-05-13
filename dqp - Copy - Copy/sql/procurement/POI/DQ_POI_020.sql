-- DQ_POI_020: Net Price — Validity (numeric >= 0)
-- Domain : PO_Items    Table : PO_Items
-- Le prix net doit être numérique >= 0 (0 toléré pour prestations internes)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_019).
SELECT
    t.*,
    'Net Price invalide (attendu: valeur numérique >= 0)' AS validation_issue
FROM (
    SELECT
        PO_Items.*,
        REGEXP_REPLACE(
            TRIM(CAST("Net Price" AS VARCHAR)),
            ',', '.'
        ) AS price_clean
    FROM PO_Items
) t
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND t.price_clean IS NOT NULL
    AND t.price_clean NOT IN ('', 'nan', 'None')
    AND (
        NOT REGEXP_MATCHES(t.price_clean, '^-?\d+(\.\d+)?$')
        OR CAST(t.price_clean AS DOUBLE) < 0
    );
