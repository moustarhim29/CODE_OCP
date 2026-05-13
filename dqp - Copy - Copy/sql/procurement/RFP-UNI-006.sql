-- RFP-UNI-006: ID du vendeur SM - Doit être unique par fournisseur
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

SELECT "[PAE]Fournisseur (ID du vendeur SM)" as id_vendeur_sm,
       COUNT(DISTINCT "[PAE]Fournisseur (Fournisseur commun)") as nombre_fournisseurs,
       STRING_AGG(DISTINCT "[PAE]Fournisseur (Fournisseur commun)", ', ') as liste_fournisseurs
FROM Rapport_Detail_participation
WHERE "[PAE]Fournisseur (ID du vendeur SM)" IS NOT NULL
  AND TRIM("[PAE]Fournisseur (ID du vendeur SM)") != ''
  AND "[PAE]Fournisseur (Fournisseur commun)" IS NOT NULL
  AND TRIM("[PAE]Fournisseur (Fournisseur commun)") != ''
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
GROUP BY "[PAE]Fournisseur (ID du vendeur SM)"
HAVING COUNT(DISTINCT "[PAE]Fournisseur (Fournisseur commun)") > 1
