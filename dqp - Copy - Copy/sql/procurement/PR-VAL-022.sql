-- PR-VAL-022: Validity on Purchasing Org.
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Purchasing Org doit être PK01, PG01, PO03 ou PO01

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-022).
-- Note: ce contrôle ne peut pas non plus se filtrer sur le scope habituel
-- ('PK01','PG01','PO03') sinon la règle ne pourrait jamais détecter une valeur
-- hors scope. On la lance sur l'ensemble du PR.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Purchasing Org hors liste autorisée (PK01, PG01, PO03, PO01)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IS NOT NULL
    AND TRIM(CAST("Purchasing Org." AS VARCHAR)) <> ''
    AND UPPER(TRIM(CAST("Purchasing Org." AS VARCHAR)))
        NOT IN ('PK01','PG01','PO03','PO01');
