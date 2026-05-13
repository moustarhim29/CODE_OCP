-- RFP-VAL-013: Date de création de l'événement — format strict
-- Validity rule: applies only on non-null values.
--   NULL on "[RNE]Date de création de l'événement (Date)" is owned by the
--   paired completeness rule (RFP-COM-*).
-- Rule: the date must parse as DD/MM/YYYY and not be in the future.
-- Ariba exports dates without zero-padding (e.g. "6/6/2025"); these are
-- accepted by the regex and TRY_STRPTIME. An impossible date (31/02/YYYY)
-- or a future date is flagged.
-- Returns ONLY anomalies.

SELECT
    Rapport_Detail_participation.*,
    CASE
        WHEN NOT REGEXP_MATCHES(
                TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
                '^([1-9]|[12][0-9]|3[01])/([1-9]|1[0-2])/[0-9]{4}$'
             )
            THEN 'Format invalide — attendu JJ/MM/AAAA (ex : 6/6/2025 ou 06/06/2025)'
        WHEN TRY_STRPTIME(
                TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
                '%d/%m/%Y'
             ) IS NULL
            THEN 'Date calendaire impossible (ex : 31/02/AAAA)'
        ELSE 'Date dans le futur'
    END AS validation_issue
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
    -- Non-null guard — NULLs handled by completeness rule.
    AND "[RNE]Date de création de l'événement (Date)" IS NOT NULL
    AND TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR))
        NOT IN ('', 'nan', 'None')

    -- Anomaly: any of the 3 format/validity checks fails.
    AND (
        NOT REGEXP_MATCHES(
            TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
            '^([1-9]|[12][0-9]|3[01])/([1-9]|1[0-2])/[0-9]{4}$'
        )
        OR TRY_STRPTIME(
            TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
            '%d/%m/%Y'
        ) IS NULL
        OR TRY_STRPTIME(
            TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
            '%d/%m/%Y'
        )::DATE > CURRENT_DATE
    );
