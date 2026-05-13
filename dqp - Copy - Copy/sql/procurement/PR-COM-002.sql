-- PR-COM-002: Completeness on Document Type
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Document Type ne doit pas être NULL

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Document Type NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Document Type" IS NULL
        OR TRIM(CAST("Document Type" AS VARCHAR)) = ''
    );
