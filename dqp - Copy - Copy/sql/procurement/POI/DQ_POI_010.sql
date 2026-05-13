-- DQ_POI_010: Material — Validity on length (18 characters)
-- Domain : PO_Items    Table : PO_Items
-- Code article de 18 caractères (format SAP standard)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_009).
-- Normalise le champ en supprimant le suffixe '.0' ajouté par pandas.
SELECT
    PO_Items.*,
    'Material invalide (attendu: exactement 18 caractères numériques)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Material" IS NOT NULL
    AND TRIM(CAST("Material" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND NOT REGEXP_MATCHES(
            REGEXP_REPLACE(TRIM(CAST("Material" AS VARCHAR)), '\.0$', ''),
            '^[0-9]{1,18}$'
        );
