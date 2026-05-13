-- PR-COM-018: Completeness on Plant
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Plant ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Plant NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Plant" IS NULL
        OR TRIM(CAST("Plant" AS VARCHAR)) = ''
    );
