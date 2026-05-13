-- RFP-COM-105: Completeness on [RNE]Service (Service (N1))
-- Domain : RFP    Table : Rapport_Detail_participation
-- Service N1 ne doit pas être NULL

-- Note : le scope habituel (Service N1 dans les 38 plants Mining) ne peut
-- pas s'appliquer ici puisque le contrôle cherche les Service N1 NULL.
-- On scope au niveau domaine RFP (Type événement = RFP).
SELECT
    Rapport_Detail_participation.*,
    'Service N1 NULL' AS validation_issue
FROM Rapport_Detail_participation
WHERE
    "[RNE]Service (Service (N1))" IS NULL
    OR TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR)) = ''
    ;
