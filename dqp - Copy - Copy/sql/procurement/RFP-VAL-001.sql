-- RFP-VAL-001: Statut de l'événement "En attente de sélection"
--              Cohérence entre "Statut de l'événement" et "Statut de traitement"
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des
--             38 plants Mining.
-- Validity rule: applies only on non-null values.
--   NULL on "Statut de l'événement" and "Statut de traitement" are owned
--   by the paired completeness rules (RFP-COM-*).
-- Returns ONLY anomalies.

CREATE OR REPLACE MACRO clean(s) AS
    REGEXP_REPLACE(
        REGEXP_REPLACE(CAST(s AS VARCHAR), '^[\\s\\r\\n]+|[\\s\\r\\n]+$', ''),
        '\\s+',
        ' '
    );

SELECT
    Rapport_Detail_participation.*,
    'Statut de traitement incohérent avec "En attente de sélection"' AS validation_issue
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

    -- Non-null guards — NULLs are handled by completeness rules.
    AND "[RNE]Informations sur l'événement (Statut de l'événement)" IS NOT NULL
    AND TRIM(CAST("[RNE]Informations sur l'événement (Statut de l'événement)" AS VARCHAR))
        NOT IN ('', 'nan', 'None')
    AND "[PRJS] Statut de traitement" IS NOT NULL
    AND TRIM(CAST("[PRJS] Statut de traitement" AS VARCHAR))
        NOT IN ('', 'nan', 'None')

    -- Anomaly: "En attente de sélection" but Statut de traitement not in
    --          the expected list of commercial statuses.
    AND clean("[RNE]Informations sur l'événement (Statut de l'événement)")
        = 'En attente de sélection'
    AND clean("[PRJS] Statut de traitement") NOT IN (
        'À ouvrir commercialement',
        'Analyse commerciale',
        'Approbation du choix technique',
        'Choix technique'
    );
