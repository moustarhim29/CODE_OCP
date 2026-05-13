-- PR-VAL-013: Validity on Created By
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Format texte avec le nom du gestionnaire (doit contenir au moins une lettre)

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-013).
-- Interprétation du TYPE_CHECK=str de la règle GX : la valeur doit être un
-- identifiant texte — elle doit contenir au moins une lettre (a-z, A-Z)
-- et non pas être uniquement numérique ou composée uniquement de symboles.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Created By n''est pas au format texte attendu (aucune lettre détectée)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Created By" IS NOT NULL
    AND TRIM(CAST("Created By" AS VARCHAR)) <> ''
    AND NOT REGEXP_MATCHES(TRIM(CAST("Created By" AS VARCHAR)), '[A-Za-z]');
