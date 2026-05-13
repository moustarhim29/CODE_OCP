-- PR-COM-014: Completeness on Changed On
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Changed On ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Changed On NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Changed On" IS NULL
        OR TRIM(CAST("Changed On" AS VARCHAR)) = ''
    );
