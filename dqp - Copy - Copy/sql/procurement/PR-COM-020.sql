-- PR-COM-020: Completeness on Requisn Date
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Requisn Date ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Requisn Date NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Requisn Date" IS NULL
        OR TRIM(CAST("Requisn Date" AS VARCHAR)) = ''
    );
