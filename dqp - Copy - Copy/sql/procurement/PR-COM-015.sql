-- PR-COM-015: Completeness on Requisitioner
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Requisitioner ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Requisitioner NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Requisitioner" IS NULL
        OR TRIM(CAST("Requisitioner" AS VARCHAR)) = ''
    );
