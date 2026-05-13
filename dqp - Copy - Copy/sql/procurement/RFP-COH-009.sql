-- RFP-COH-009: A participé - Vérification des réponses selon le statut de l'événement
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

WITH event_responses AS (
    SELECT "[PAE]Informations sur l'événement (ID de l'événement)" as event_id,
           "[PRJS]Projet parent (Nom du projet)" as projet,
           "[RNE]Informations sur l'événement (Statut de l'événement)" as statut_evenement,
           COUNT(CASE WHEN "[PAE] A participé" = 'Oui'
                       OR UPPER(TRIM(CAST("[PAE] A participé" AS VARCHAR))) = 'OUI'
                       OR UPPER(TRIM(CAST("[PAE] A participé" AS VARCHAR))) = 'YES'
                       OR "[PAE] A participé" = '1'
                       OR "[PAE] A participé" = 'True'
                  THEN 1 END) as nombre_reponses,
           COUNT(DISTINCT "[PAE]Fournisseur (Fournisseur commun)") as nombre_fournisseurs_consultes
    FROM Rapport_Detail_participation
    WHERE "[PAE]Informations sur l'événement (ID de l'événement)" IS NOT NULL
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
    GROUP BY "[PAE]Informations sur l'événement (ID de l'événement)",
             "[PRJS]Projet parent (Nom du projet)",
             "[RNE]Informations sur l'événement (Statut de l'événement)"
)
SELECT event_id,
       projet,
       statut_evenement,
       nombre_reponses,
       nombre_fournisseurs_consultes,
       CASE
           WHEN statut_evenement IN ('En attente de sélection', 'Terminé(e)')
                AND nombre_reponses = 0
                THEN 'Statut avancé mais aucune réponse reçue'
           WHEN statut_evenement IN ('En attente de sélection', 'Terminé(e)')
                AND nombre_reponses BETWEEN 1 AND 2
                THEN 'Mise en concurrence insuffisante (1-2 réponses seulement)'
           ELSE 'Problème de cohérence réponses/statut'
       END as issue_description
FROM event_responses
WHERE
    statut_evenement IN ('En attente de sélection', 'Terminé(e)')
    AND (
        nombre_reponses = 0
        OR nombre_reponses BETWEEN 1 AND 2
    )
ORDER BY statut_evenement, nombre_reponses
