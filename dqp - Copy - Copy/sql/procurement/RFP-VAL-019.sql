-- RFP-VAL-019: Date de fin du dépôt d'offre — format JJ/MM/AAAA strict
-- Rule: DD/MM/YYYY (zero-padded, 10 chars) is the only valid format.
-- Ariba exports without zero-padding → "4/8/2025" must be flagged.
-- See RFP-VAL-013 for full explanation of the two-layer validation strategy.
SELECT
    Rapport_Detail_participation.*,
    CASE
        WHEN TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)) = ''
            THEN 'Date vide'
        WHEN NOT REGEXP_MATCHES(
                TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)),
                '^([1-9]|[12]\\d|3[01])/([1-9]|1[0-2])/\\d{4}$'
             )
            THEN 'Format invalide — attendu JJ/MM/AAAA avec zéros (ex: 04/08/2025)'
        WHEN TRY_STRPTIME(TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)), '%d/%m/%Y') IS NULL
            THEN 'Date calendaire impossible (ex: 31/02/AAAA)'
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
    AND "[RNE]Date de fin du dépôt d'offre (Date)" IS NOT NULL
    AND (
        TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)) = ''
        OR NOT REGEXP_MATCHES(
                TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)),
                '^([1-9]|[12]\\d|3[01])/([1-9]|1[0-2])/\\d{4}$'
               )
        OR TRY_STRPTIME(TRIM(CAST("[RNE]Date de fin du dépôt d'offre (Date)" AS VARCHAR)), '%d/%m/%Y') IS NULL
    )
