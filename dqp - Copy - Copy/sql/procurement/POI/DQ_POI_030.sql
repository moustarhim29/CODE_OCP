-- DQ_POI_030: PO Date — Validity (not in the future)
-- Domain : PO_Items    Table : PO_Items
-- PO Date ne doit pas être dans le futur

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_029).
SELECT
    PO_Items.*,
    'PO Date dans le futur (date de commande ne peut pas être postérieure à aujourd''hui)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND TRY_CAST(SUBSTR(TRIM("PO Date"), 1, 10) AS DATE) IS NOT NULL
    AND TRY_CAST(SUBSTR(TRIM("PO Date"), 1, 10) AS DATE) > CURRENT_DATE;
