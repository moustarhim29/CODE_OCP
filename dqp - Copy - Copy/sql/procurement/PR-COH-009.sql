-- PR-COH-009: Material Group doit être cohérent avec Material (format attendu)
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- Consistency rule: applies only on non-null values.
--   NULL on "Material"       is owned by PR-COM-017.
--   NULL on "Material Group" is owned by PR-COM-019.
-- Pure format validity (XXX.XXXXX) is covered by PR-VAL-019;
-- this rule specifically flags Material Group format mismatches
-- in the context where both Material and Material Group are provided.
-- Returns ONLY anomalies.

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Material Group incohérent avec Material (format attendu XXX.XXXXX)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')

    -- Non-null guards — NULLs are handled by completeness rules.
    AND "Material"       IS NOT NULL
    AND TRIM(CAST("Material"       AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND "Material Group" IS NOT NULL
    AND TRIM(CAST("Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Material Group format does not follow XXX.XXXXX
    AND NOT REGEXP_MATCHES(
            TRIM(CAST("Material Group" AS VARCHAR)),
            '^[0-9]{3}\.[0-9]{5}$'
        );
