-- DQ_POI_012: Material Group — Validity on format (XXX.XXXXX)
-- Domain : PO_Items    Table : PO_Items
-- Format numérique XXX.XXXXX (3 chiffres, point, 5 chiffres)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_011).
SELECT
    PO_Items.*,
    'Material Group format invalide (attendu: XXX.XXXXX)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Material Group" IS NOT NULL
    AND TRIM(CAST("Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND NOT REGEXP_MATCHES(
            TRIM(CAST("Material Group" AS VARCHAR)),
            '^[0-9]{3}\.[0-9]{5}$'
        );
