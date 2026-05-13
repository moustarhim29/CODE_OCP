-- DQ_POI_018: Unit of Measure — Validity on SAP standard units
-- Domain : PO_Items    Table : PO_Items
-- Valeur parmi les unités SAP standard (KG, PC, EA, M, L, T, HR, etc.)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_017).
SELECT
    PO_Items.*,
    'Unit of Measure non reconnue (valeur hors référentiel SAP)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Unit of Measure" IS NOT NULL
    AND TRIM(CAST("Unit of Measure" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND UPPER(TRIM(CAST("Unit of Measure" AS VARCHAR))) NOT IN (
        'KG','G','T','PC','EA','ST','M','CM','MM','M2','M3',
        'L','ML','HR','H','DAY','MIN','MON','AN','SET','PAR',
        'ROL','BOI','SAC','BT','FT','GAL','LB','OZ','IN'
    );
