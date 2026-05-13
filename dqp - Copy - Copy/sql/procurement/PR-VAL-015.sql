-- PR-VAL-015: Validity on Requisitioner
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Requisitioner doit être au format texte avec le nom du responsable
-- (doit contenir au moins une lettre)

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-015).
-- Interprétation du TYPE_CHECK=str de la règle GX : la valeur doit être un
-- identifiant texte — elle doit contenir au moins une lettre (a-z, A-Z)
-- et non pas être uniquement numérique ou composée uniquement de symboles.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Requisitioner n''est pas au format texte attendu (aucune lettre détectée)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Requisitioner" IS NOT NULL
    AND TRIM(CAST("Requisitioner" AS VARCHAR)) <> ''
    AND NOT REGEXP_MATCHES(TRIM(CAST("Requisitioner" AS VARCHAR)), '[A-Za-z]');
