-- PR-VAL-011: Format date valide pour Delivery Date
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- "YYYY-MM-DD HH:MM:SS" strings.  
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Date invalide ou format inattendu' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    -- Exclude nulls and blanks — handled by completeness (NOT_NULL)
    AND "Delivery Date" IS NOT NULL
    AND TRIM("Delivery Date") NOT IN ('', 'nan', 'None')
    -- Flag only rows where the value is present but the date cannot be parsed
    AND TRY_CAST(SUBSTR(TRIM("Delivery Date"), 1, 10) AS DATE) IS NULL
