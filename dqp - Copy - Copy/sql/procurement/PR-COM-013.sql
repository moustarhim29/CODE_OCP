-- PR-COM-013: Completeness on Created By
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Created By ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Created By NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Created By" IS NULL
        OR TRIM(CAST("Created By" AS VARCHAR)) = ''
    );
