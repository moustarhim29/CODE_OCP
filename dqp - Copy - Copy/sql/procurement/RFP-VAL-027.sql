-- RFP-VAL-027: sum(Dépenses de base) - Validation valeur numérique
-- Règle métier: valeurs entre 0 et 10 DH NON ACCEPTÉES
-- Périmètre : 38 plants Mining

SELECT
    Rapport_Detail_participation.*,
    CASE
        WHEN TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) BETWEEN 0 AND 10
            THEN 'Montant non conforme (0 à 10 DH interdit)'
        WHEN TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) < 0
            THEN 'Montant négatif (invalide)'
        ELSE 'Autre anomalie'
    END AS validation_issue
FROM Rapport_Detail_participation

WHERE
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

    AND TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) IS NOT NULL

    -- MAIN RULE: reject 0 to 10 DH
    AND TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) BETWEEN 0 AND 10
;
