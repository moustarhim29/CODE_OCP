-- PR-COM-017: Completeness on Material
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Material ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Material NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Material" IS NULL
        OR TRIM(CAST("Material" AS VARCHAR)) = ''
    );
