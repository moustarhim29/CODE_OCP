-- RFP-VAL-102: Validity on [RNE]Informations sur l'événement (Statut de l'événement)
-- Domain : RFP    Table : Rapport_Detail_participation
-- Statut événement doit être une des valeurs autorisées

-- Validity rule: applies only on non-null values
--                 (NULL owned by RFP-COM-102).
SELECT
    Rapport_Detail_participation.*,
    'Statut événement hors liste autorisée' AS validation_issue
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
    AND "[RNE]Informations sur l'événement (Statut de l'événement)" IS NOT NULL
    AND TRIM(CAST("[RNE]Informations sur l'événement (Statut de l'événement)" AS VARCHAR)) <> ''
    AND TRIM(CAST("[RNE]Informations sur l'événement (Statut de l'événement)" AS VARCHAR))
        NOT IN (
            'Ouvert(e)',
            'En attente de sélection',
            'Archivé(e)',
            'Annulé(e)',
            'Pause',
            'Terminé(e)'
        );
