-- RFP-COM-105: Completeness on [PAE]Fournisseur (ID du vendeur SM))
-- Domain : RFP    Table : Rapport_Detail_participation
-- ID du vendeur SM ne doit pas être NULL

-- Note : le scope habituel (Service N1 dans les 38 plants Mining) ne peut
-- pas s'appliquer ici puisque le contrôle cherche les Service N1 NULL.
-- On scope au niveau domaine RFP (Type événement = RFP).
SELECT
    Rapport_Detail_participation.*,
    'Fournisseur NULL' AS validation_issue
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
    AND (
        "[PAE]Fournisseur (ID du vendeur SM)" IS NULL
        OR TRIM(CAST("[PAE]Fournisseur (ID du vendeur SM)" AS VARCHAR)) = ''
    );
