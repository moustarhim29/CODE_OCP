-- PR-COM-001: Completeness on Purchase Req.
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Purchase Req. ne doit jamais être NULL (clé primaire)

SELECT
    Extract210426_PURCHASE_REQ.*,
    'Purchase Req. NULL (clé primaire manquante)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND (
        "Purchase Req." IS NULL
        OR TRIM(CAST("Purchase Req." AS VARCHAR)) = ''
    );
