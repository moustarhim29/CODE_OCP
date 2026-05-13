-- PR-COM-022: Completeness on Purchasing Org.
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Purchasing Org ne doit pas être NULL

-- Note : ce contrôle ne peut pas utiliser le filtre de scope "Purchasing Org." IN (...)
-- puisque sa raison d'être est précisément de trouver les lignes où cette
-- colonne est manquante. La completeness est contrôlée sur l'ensemble du PR.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Purchasing Org NULL' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IS NULL
    OR TRIM(CAST("Purchasing Org." AS VARCHAR)) = '';
