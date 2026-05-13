-- RFP-COH-019: ID vendeur ERP/S4 - Doit correspondre au même fournisseur que l'ID SM
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

WITH supplier_sm_mapping AS (
    SELECT DISTINCT
           "[PAE]Fournisseur (ID du vendeur SM)" as id_sm,
           "[PAE]Fournisseur (Fournisseur commun)" as fournisseur_sm
    FROM Rapport_Detail_participation
    WHERE "[PAE]Fournisseur (ID du vendeur SM)" IS NOT NULL
      AND TRIM("[PAE]Fournisseur (ID du vendeur SM)") != ''
      AND "[PAE]Fournisseur (Fournisseur commun)" IS NOT NULL
      AND TRIM("[PAE]Fournisseur (Fournisseur commun)") != ''
),
supplier_s4_mapping AS (
    SELECT DISTINCT
           "[PAE]Fournisseur (ID du vendeur ERP)" as id_s4,
           "[PAE]Fournisseur (Fournisseur commun)" as fournisseur_s4
    FROM Rapport_Detail_participation
    WHERE "[PAE]Fournisseur (ID du vendeur ERP)" IS NOT NULL
      AND TRIM("[PAE]Fournisseur (ID du vendeur ERP)") != ''
      AND "[PAE]Fournisseur (Fournisseur commun)" IS NOT NULL
      AND TRIM("[PAE]Fournisseur (Fournisseur commun)") != ''
)
SELECT DISTINCT
    rdp."[PAE]Informations sur l'événement (ID de l'événement)",
    rdp."[PRJS]Projet parent (Nom du projet)",
    rdp."[PAE]Fournisseur (Fournisseur commun)" as fournisseur_actuel,
    rdp."[PAE]Fournisseur (ID du vendeur SM)" as id_sm,
    rdp."[PAE]Fournisseur (ID du vendeur ERP)" as id_s4,
    sm.fournisseur_sm as fournisseur_selon_sm,
    s4.fournisseur_s4 as fournisseur_selon_s4,
    CASE
        WHEN sm.fournisseur_sm != s4.fournisseur_s4
             THEN 'SM and S4 IDs map to different suppliers'
        WHEN sm.fournisseur_sm != rdp."[PAE]Fournisseur (Fournisseur commun)"
             THEN 'SM ID maps to different supplier'
        WHEN s4.fournisseur_s4 != rdp."[PAE]Fournisseur (Fournisseur commun)"
             THEN 'S4 ID maps to different supplier'
        ELSE 'Other mapping issue'
    END as issue_description
FROM Rapport_Detail_participation rdp
LEFT JOIN supplier_sm_mapping sm
    ON rdp."[PAE]Fournisseur (ID du vendeur SM)" = sm.id_sm
LEFT JOIN supplier_s4_mapping s4
    ON rdp."[PAE]Fournisseur (ID du vendeur ERP)" = s4.id_s4
WHERE rdp."[PAE]Fournisseur (ID du vendeur SM)" IS NOT NULL
  AND TRIM(rdp."[PAE]Fournisseur (ID du vendeur SM)") != ''
  AND rdp."[PAE]Fournisseur (ID du vendeur ERP)" IS NOT NULL
  AND TRIM(rdp."[PAE]Fournisseur (ID du vendeur ERP)") != ''
  AND rdp."[PAE]Fournisseur (Fournisseur commun)" IS NOT NULL
  AND TRIM(rdp."[PAE]Fournisseur (Fournisseur commun)") != ''
  AND UPPER(TRIM(CAST(rdp."[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )
  AND (
      (sm.fournisseur_sm IS NOT NULL
       AND s4.fournisseur_s4 IS NOT NULL
       AND sm.fournisseur_sm != s4.fournisseur_s4)
      OR
      (sm.fournisseur_sm IS NOT NULL
       AND sm.fournisseur_sm != rdp."[PAE]Fournisseur (Fournisseur commun)")
      OR
      (s4.fournisseur_s4 IS NOT NULL
       AND s4.fournisseur_s4 != rdp."[PAE]Fournisseur (Fournisseur commun)")
  )
ORDER BY rdp."[PAE]Informations sur l'événement (ID de l'événement)"
