-- DQ_POI_026: Purchasing Org. — Validity on allowed values
-- Domain : PO_Items    Table : PO_Items
-- Valeurs autorisées : PK01 (Khouribga), PG01 (Gantour), PO03 (Transverse Mine), PO01 (hérité Oracle)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_025).
SELECT
    PO_Items.*,
    'Purchasing Org. invalide (valeurs autorisées: PK01, PG01, PO03, PO01)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IS NOT NULL
    AND TRIM(CAST("Purchasing Org." AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND TRIM(CAST("Purchasing Org." AS VARCHAR)) NOT IN (
        'PK01','PG01','PO03','PO01'
    );
