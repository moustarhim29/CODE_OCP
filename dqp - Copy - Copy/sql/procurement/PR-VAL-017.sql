-- PR-VAL-017: Validity on Material
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Code article de 18 caractères (numérique)

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-017).
-- Normalise le champ en supprimant le suffixe '.0' ajouté par pandas lors de
-- la conversion numérique -> texte, avant le contrôle de format.
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Material n''a pas le format attendu (18 chiffres)' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Material" IS NOT NULL
    AND TRIM(CAST("Material" AS VARCHAR)) <> ''
    AND NOT REGEXP_MATCHES(
            REGEXP_REPLACE(TRIM(CAST("Material" AS VARCHAR)), '\.0$', ''),
            '^[0-9]{1,18}$'
        );
