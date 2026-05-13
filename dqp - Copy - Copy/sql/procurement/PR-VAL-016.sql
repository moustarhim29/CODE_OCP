-- PR-VAL-016: Validity on Short Text
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Longueur minimale significative (>3 caractères)

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-016).
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Short Text trop court (< 4 caractères)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Short Text" IS NOT NULL
    AND TRIM(CAST("Short Text" AS VARCHAR)) <> ''
    AND LENGTH(TRIM(CAST("Short Text" AS VARCHAR))) < 4;
