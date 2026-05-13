-- RFP-COM-027: sum(Dépenses de base) - Obligatoire
-- Completeness: Ne doit pas être NULL ni égal à 0
-- Returns RFP events with missing or zero budget estimation


SELECT
    Rapport_Detail_participation.*,
    'Anomalie détectée' AS validation_issue
FROM Rapport_Detail_participation
WHERE TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) IS NULL
   OR TRY_CAST(TRIM("sum(Dépenses de base)") AS NUMERIC) = 0
