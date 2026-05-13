-- PR-COM-021: Completeness on Delivery Date
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Delivery Date ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Delivery Date NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Delivery Date" IS NULL
        OR TRIM(CAST("Delivery Date" AS VARCHAR)) = ''
    );
