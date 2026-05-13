-- RFP-TIM-021: Délai minimum de 2 semaines entre date de publication et date de fin du dépôt d'offre
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

SELECT
    Rapport_Detail_participation.*,
    'Anomalie détectée' AS validation_issue
FROM Rapport_Detail_participation
WHERE
    "[RNE]Date de publication de l'événement (Date)" IS NOT NULL
    AND TRIM("[RNE]Date de publication de l'événement (Date)") != ''
    AND "[RNE]Date de fin du dépôt d'offre (Date)" IS NOT NULL
    AND TRIM("[RNE]Date de fin du dépôt d'offre (Date)") != ''
    AND TRY_STRPTIME(TRIM("[RNE]Date de publication de l'événement (Date)"), '%-d/%-m/%Y') IS NOT NULL
    AND TRY_STRPTIME(TRIM("[RNE]Date de fin du dépôt d'offre (Date)"),       '%-d/%-m/%Y') IS NOT NULL
    AND DATE_DIFF('day',
            TRY_STRPTIME(TRIM("[RNE]Date de publication de l'événement (Date)"), '%-d/%-m/%Y')::DATE,
            TRY_STRPTIME(TRIM("[RNE]Date de fin du dépôt d'offre (Date)"),       '%-d/%-m/%Y')::DATE
        ) < 14
    AND UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )
