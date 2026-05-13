-- RFP-VAL-002: Service (N1) — Validation valeur dans le référentiel
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des
--             38 plants Mining.
-- Référentiel : S4_Plants_Description.Description
-- Validity rule: applies only on non-null values.
--   NULL on "[RNE]Service (Service (N1))" is owned by the paired completeness
--   rule (RFP-COM-*).
-- Returns ONLY anomalies.

SELECT
    Rapport_Detail_participation.*,
    'Service N1 absent du référentiel S4_Plants_Description' AS validation_issue
FROM Rapport_Detail_participation

WHERE
    -- Périmètre : RFP dont Service N1 correspond à un des 38 plants Mining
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

    -- Non-null guard — NULLs handled by completeness rule.
    AND "[RNE]Service (Service (N1))" IS NOT NULL
    AND TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Service N1 value is not in the enabled referential.
    AND UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) NOT IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Description" IS NOT NULL
          AND TRIM(CAST("Description" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    );
