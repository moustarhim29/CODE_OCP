-- DQ_POI_022: Currency — Validity on allowed values
-- Domain : PO_Items    Table : PO_Items
-- Currency doit être MAD (dirham marocain), EUR (euro) ou USD (dollar)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_021).
SELECT
    PO_Items.*,
    'Currency invalide (valeurs autorisées: MAD, EUR, USD)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Currency" IS NOT NULL
    AND TRIM(CAST("Currency" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND UPPER(TRIM(CAST("Currency" AS VARCHAR))) NOT IN ('MAD','EUR','USD');
