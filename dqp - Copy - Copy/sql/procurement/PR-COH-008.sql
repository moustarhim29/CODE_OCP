-- PR-COH-008: Mapping Plant <-> Purchasing Org (cleaned)
-- Consistency rule: applies only on non-null values

CREATE OR REPLACE MACRO clean(s) AS
    REGEXP_REPLACE(
        REGEXP_REPLACE(CAST(s AS VARCHAR), '^[\\s\\r\\n]+|[\\s\\r\\n]+$', ''),
        '\\s+',
        ' '
    );
-- PR-COH-008: Mapping Plant <-> Purchasing Org
-- Return ONLY anomalies (invalid mappings)

WITH base AS (
    SELECT 
        "Purchase Req.", "Requisn. item", 
        clean("Plant") AS plant, 
        clean("Purchasing Org.") AS purchasing_org
    FROM Extract210426_PURCHASE_REQ
    WHERE
        clean("Plant") IS NOT NULL
        AND clean("Purchasing Org.") IS NOT NULL
),

valid_mapping AS (
    SELECT * FROM (VALUES
        -- PK01
        ('KD01','PK01'),('KMF1','PK01'),('HE01','PK01'),('KPP1','PK01'),
        ('KL01','PK01'),('KL03','PK01'),('KL02','PK01'),('KMC1','PK01'),
        ('KM01','PK01'),('KM04','PK01'),('KM02','PK01'),('KM03','PK01'),
        ('KMG1','PK01'),('CP01','PK01'),('KS02','PK01'),('KS01','PK01'),
        ('ST01','PK01'),('KU01','PK01'),('CM01','PK01'),('CR01','PK01'),('OC01','PK01'),

        -- PG01
        ('YC01','PG01'),('KD01','PG01'),('BMF1','PG01'),('YMF1','PG01'),
        ('HE01','PG01'),('BL01','PG01'),('YL01','PG01'),('BMC1','PG01'),
        ('YMC1','PG01'),('BM01','PG01'),('YM02','PG01'),('YM01','PG01'),
        ('BMG1','PG01'),('YMG1','PG01'),('CP01','PG01'),('YS01','PG01'),
        ('ST01','PG01'),('GP01','PG01'),('BU01','PG01'),('YU01','PG01'),
        ('CM01','PG01'),('CR01','PG01'),('OC01','PG01'),('YM03','PG01'),

        -- PO03
        ('YC01','PO03'),('KD01','PO03'),('BMF1','PO03'),('KMF1','PO03'),
        ('YMF1','PO03'),('HE01','PO03'),('KPP1','PO03'),('BL01','PO03'),
        ('KL01','PO03'),('KL03','PO03'),('KL02','PO03'),('YL01','PO03'),
        ('BMC1','PO03'),('KMC1','PO03'),('YMC1','PO03'),('BM01','PO03'),
        ('KM01','PO03'),('YM02','PO03'),('KM04','PO03'),('KM02','PO03'),
        ('YM01','PO03'),('KM03','PO03'),('BMG1','PO03'),('KMG1','PO03'),
        ('YMG1','PO03'),('CP01','PO03'),('KS02','PO03'),('KS01','PO03'),
        ('YS01','PO03'),('ST01','PO03'),('GP01','PO03'),('BU01','PO03'),
        ('KU01','PO03'),('YU01','PO03'),('CM01','PO03'),('CR01','PO03'),
        ('OC01','PO03'),('YM03','PO03')
    ) AS t(plant, purchasing_org)
)

SELECT b.*
FROM base b

LEFT JOIN valid_mapping vm
    ON b.plant = vm.plant
   AND b.purchasing_org = vm.purchasing_org

-- ❌ anomalies = no valid mapping found
WHERE vm.plant IS NULL;
