-- DQ_POI_002: Purchase Order — Validity on format
-- Domain : PO_Items    Table : PO_Items
-- Format numérique 10 caractères commençant par 45 (45XXXXXXXX)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_001).
SELECT
    t.*,
    'Format Purchase Order invalide (attendu: 45 suivi de 8 chiffres)' AS validation_issue
FROM (
    SELECT
        PO_Items.*,
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                TRIM(CAST("Purchase Order" AS VARCHAR)),
                '\.0$', ''
            ),
            '\s+', ''
        ) AS po_clean
    FROM PO_Items
) t
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND t.po_clean IS NOT NULL
    AND t.po_clean NOT IN ('', 'nan', 'None')
    AND NOT REGEXP_MATCHES(t.po_clean, '^45\d{8}$');
