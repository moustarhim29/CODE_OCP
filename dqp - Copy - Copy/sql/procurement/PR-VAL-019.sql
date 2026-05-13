-- PR-VAL-019: Validity on Material Group
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Format numérique XXX.XXXXX

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-019).
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Material Group format invalide (attendu: XXX.XXXXX)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Material Group" IS NOT NULL
    AND TRIM(CAST("Material Group" AS VARCHAR)) <> ''
    AND NOT REGEXP_MATCHES(
            TRIM(CAST("Material Group" AS VARCHAR)),
            '^[0-9]{3}\.[0-9]{5}$'
        );
