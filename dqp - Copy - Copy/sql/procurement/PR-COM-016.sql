-- PR-COM-016: Completeness on Short Text
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Short Text ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Short Text NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Short Text" IS NULL
        OR TRIM(CAST("Short Text" AS VARCHAR)) = ''
    );
