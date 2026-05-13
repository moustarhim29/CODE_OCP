-- RFP-EXA-027: sum(Dépenses de base) - Accuracy (plafond max)
-- Accuracy rule: applies only on non-null, numeric values.
-- NULL and non-numeric values are owned by the completeness rule (RFP-COM-027)
-- and must not be re-flagged here to avoid double-counting.
-- This rule flags values exceeding the maximum reasonable budget (1 billion DH).

SELECT
    Rapport_Detail_participation.*,
    'Anomalie détectée' AS validation_issue
FROM Rapport_Detail_participation

WHERE
    -- Périmètre : RFP dont le Service N1 correspond à un des 38 plants Mining
    UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )
    -- Exclude nulls and non-numeric values — handled by completeness (RFP-COM-027)
    AND TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) IS NOT NULL
    -- Flag only values that exceed the ceiling
    AND TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) > 1000000000;
