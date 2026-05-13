-- AO-VAL-001: Minimum 3 fournisseurs invités si AO ouvert
-- Périmètre : 38 plants Mining (Service N1)

WITH base AS (
    SELECT
        "[PAE]Informations sur l'événement (ID de l'événement)" AS event_id,
        "[PRJS]Projet parent (Nom du projet)" AS projet_parent,
        "[RNE]Informations sur l'événement (Statut de l'événement)" AS statut_ao,
        "[PAE]Fournisseur (Fournisseur commun)" AS fournisseur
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
),

agg AS (
    SELECT
        event_id,
        projet_parent,
        TRIM(UPPER(statut_ao)) AS statut_ao,
        COUNT(DISTINCT CASE
            WHEN fournisseur IS NOT NULL
             AND TRIM(fournisseur) <> ''
            THEN fournisseur
        END) AS nb_fournisseurs
    FROM base
    GROUP BY event_id, projet_parent, statut_ao
)

SELECT
    event_id,
    projet_parent,
    statut_ao,
    nb_fournisseurs,
    'AO ouvert avec moins de 3 fournisseurs invités' AS validation_issue

FROM agg

WHERE
    statut_ao IN ('Ouvert(e)')
    AND nb_fournisseurs < 3;
