-- PR-VAL-018: Validity on Plant
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Plant doit être dans la liste autorisée

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-018).
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Plant hors liste autorisée' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Plant" IS NOT NULL
    AND TRIM(CAST("Plant" AS VARCHAR)) <> ''
    AND REGEXP_REPLACE(CAST("Plant" AS VARCHAR), '\\s+', '') NOT IN (
        'KMF1','BMF1','YMF1','YL01','KS02','YM01','KM01','KM02','BM01','YU01',
        'KL02','YS01','BL01','BMG1','KL03'
    );
