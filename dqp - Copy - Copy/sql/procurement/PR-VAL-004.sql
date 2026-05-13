-- PR-VAL-004: Format date valide pour Changed On
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- Validity rule: applies only on non-null values.
-- NULL/empty rows are owned by the paired NOT_NULL completeness rule and must
-- not be re-flagged here to avoid double-counting.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Date invalide ou format inattendu (attendu : YYYY-MM-DD HH:MM:SS)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    -- Exclude nulls and blanks — handled by completeness (NOT_NULL)
    AND "Changed On" IS NOT NULL
    AND TRIM("Changed On") NOT IN ('', 'nan', 'None')
    -- Flag only rows where the value is present but the date cannot be parsed
    AND TRY_CAST(SUBSTR(TRIM("Changed On"), 1, 10) AS DATE) IS NULL
