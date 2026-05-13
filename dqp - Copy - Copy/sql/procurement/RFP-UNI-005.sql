WITH scope AS (
    SELECT *
    FROM Rapport_Detail_participation
    WHERE UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE TRIM(CAST("Plant" AS VARCHAR)) IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    AND "[PAE]Informations sur l'événement (ID de l'événement)" IS NOT NULL
    AND TRIM(CAST("[PAE]Informations sur l'événement (ID de l'événement)" AS VARCHAR)) <> ''
    AND "[PRJS]Projet parent (Nom du projet)" IS NOT NULL
    AND TRIM(CAST("[PRJS]Projet parent (Nom du projet)" AS VARCHAR)) <> ''
    AND "[RNE]Service (Service (N1))" IS NOT NULL
    AND "[PAE]Fournisseur (ID du vendeur SM)" IS NOT NULL
    AND "[RNE]Informations sur l'événement (Statut de l'événement)" IS NOT NULL
),

offenders AS (
    SELECT
        TRIM(CAST("[PAE]Informations sur l'événement (ID de l'événement)" AS VARCHAR)) AS event_id,
        TRIM(CAST("[PRJS]Projet parent (Nom du projet)" AS VARCHAR)) AS projet_parent,
        TRIM(CAST("[PAE]Fournisseur (ID du vendeur SM)" AS VARCHAR)) AS fournisseur_sm,
        UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) AS service_n1,
        UPPER(TRIM(CAST("[RNE]Informations sur l'événement (Statut de l'événement)" AS VARCHAR))) AS statut_event,

        COUNT(*) AS nb_occurences

    FROM scope
    GROUP BY 1,2,3,4,5
    HAVING COUNT(*) > 1
)

SELECT
    s.*,
    o.nb_occurences,
    'Violation unicité (event + projet + SM + service + statut)' AS validation_issue

FROM scope s
JOIN offenders o
    ON TRIM(CAST(s."[PAE]Informations sur l'événement (ID de l'événement)" AS VARCHAR)) = o.event_id
    AND TRIM(CAST(s."[PRJS]Projet parent (Nom du projet)" AS VARCHAR)) = o.projet_parent
    AND TRIM(CAST(s."[PAE]Fournisseur (ID du vendeur SM)" AS VARCHAR)) = o.fournisseur_sm
    AND UPPER(TRIM(CAST(s."[RNE]Service (Service (N1))" AS VARCHAR))) = o.service_n1
    AND UPPER(TRIM(CAST(s."[RNE]Informations sur l'événement (Statut de l'événement)" AS VARCHAR))) = o.statut_event

ORDER BY o.nb_occurences DESC;