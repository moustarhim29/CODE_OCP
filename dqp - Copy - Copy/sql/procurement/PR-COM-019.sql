-- PR-COM-019: Completeness on Material Group
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Material Group ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Material Group NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Material Group" IS NULL
        OR TRIM(CAST("Material Group" AS VARCHAR)) = ''
    );
