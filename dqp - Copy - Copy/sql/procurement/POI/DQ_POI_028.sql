-- DQ_POI_028: Delivery Date — Cohérence avec PO Date
-- Périmètre : PO_Items des Purchasing Orgs PK01, PG01, PO03
-- Consistency rule: Delivery Date doit être >= PO Date (livraison postérieure à la commande).
--   NULL on "Delivery Date" is owned by DQ_POI_027.
--   NULL on "PO Date"       is owned by DQ_POI_029.
-- Returns ONLY anomalies.

SELECT
    PO_Items.*,
    'Delivery Date antérieure à PO Date (livraison doit être postérieure à la commande)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND TRY_CAST(SUBSTR(TRIM("Delivery Date"), 1, 10) AS DATE) IS NOT NULL
    AND TRY_CAST(SUBSTR(TRIM("PO Date"),       1, 10) AS DATE) IS NOT NULL
    AND TRY_CAST(SUBSTR(TRIM("Delivery Date"), 1, 10) AS DATE)
      < TRY_CAST(SUBSTR(TRIM("PO Date"),       1, 10) AS DATE);
