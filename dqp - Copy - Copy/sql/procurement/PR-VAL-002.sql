-- PR-VAL-002: Validity on Document Type
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Document Type doit être ZBQP, ZBQS ou ZBSP

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-002).
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Document Type hors liste autorisée (ZBQP, ZBQS, ZBSP)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Document Type" IS NOT NULL
    AND TRIM(CAST("Document Type" AS VARCHAR)) <> ''
    AND UPPER(TRIM(CAST("Document Type" AS VARCHAR))) NOT IN ('ZBQP','ZBQS','ZBSP');
