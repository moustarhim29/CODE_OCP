-- RFP-VAL-106: Validity on [RNE]Date de création de l'événement (Date)
-- Domain : RFP    Table : Rapport_Detail_participation
-- Format date valide (JJ/MM/AAAA)

-- Validity rule: applies only on non-null values
--                 (NULL owned by RFP-COM-106).
-- Note : le fichier RFP-VAL-013 existant fait un contrôle plus strict
-- (regex + parseur + future-date). Ici on applique uniquement le regex défini
-- par la règle GX d'origine pour rester aligné.
SELECT
    Rapport_Detail_participation.*,
    'Date de création format invalide (attendu: JJ/MM/AAAA)' AS validation_issue
FROM Rapport_Detail_participation
WHERE
    UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE TRIM(CAST("Plant" AS VARCHAR)) IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )
    AND "[RNE]Date de création de l'événement (Date)" IS NOT NULL
    AND TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)) <> ''
    AND NOT REGEXP_MATCHES(
            TRIM(CAST("[RNE]Date de création de l'événement (Date)" AS VARCHAR)),
            '^([1-9]|[12][0-9]|3[01])/([1-9]|1[0-2])/\d{4}$'
        );
