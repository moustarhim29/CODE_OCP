-- DQ_POI_014: Short Text — Validity on minimum length
-- Domain : PO_Items    Table : PO_Items
-- Longueur minimale significative (> 3 caractères non blancs)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_013).
SELECT
    PO_Items.*,
    'Short Text trop court (longueur minimale attendue: > 3 caractères)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Short Text" IS NOT NULL
    AND TRIM(CAST("Short Text" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND LENGTH(TRIM(CAST("Short Text" AS VARCHAR))) <= 3;
