-- RFP-COM-025: Au moins un fournisseur doit être consulté par événement
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

SELECT "[PAE]Informations sur l'événement (ID de l'événement)",
       "[PRJS]Projet parent (Nom du projet)",
       COUNT("[PAE]Fournisseur (Fournisseur commun)") as nombre_fournisseurs
FROM Rapport_Detail_participation
WHERE UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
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
         "[PRJS]Projet parent (Nom du projet)"
HAVING COUNT("[PAE]Fournisseur (Fournisseur commun)") = 0
   OR COUNT(CASE WHEN "[PAE]Fournisseur (Fournisseur commun)" IS NOT NULL
                      AND TRIM("[PAE]Fournisseur (Fournisseur commun)") != ''
                 THEN 1 END) = 0
ORDER BY "[PRJS]Projet parent (Nom du projet)",
         "[PAE]Informations sur l'événement (ID de l'événement)";
