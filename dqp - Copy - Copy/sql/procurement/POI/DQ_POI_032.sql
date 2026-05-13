-- DQ_POI_032: Purchase Req. — Cohérence avec la table PR
-- Périmètre : PO_Items des Purchasing Orgs PK01, PG01, PO03
-- Consistency rule: la PR référencée dans PO_Items doit exister dans
--   Extract210426_PURCHASE_REQ. Un PO sans PR traçable = achat hors processus.
--   NULL on "Purchase Req." is owned by DQ_POI_031.
-- Returns ONLY anomalies.

SELECT
    POI.*,
    'Purchase Req. référencée dans PO_Items absente de la table PR (traçabilité rompue)' AS validation_issue
FROM PO_Items POI

LEFT JOIN Extract210426_PURCHASE_REQ PR
    ON  REGEXP_REPLACE(TRIM(CAST(PR."Purchase Req." AS VARCHAR)), '\.0$', '')
      = REGEXP_REPLACE(TRIM(CAST(POI."Purchase Req." AS VARCHAR)), '\.0$', '')

WHERE
    POI."Purchasing Org." IN ('PK01','PG01','PO03')

    AND POI."Purchase Req." IS NOT NULL
    AND TRIM(CAST(POI."Purchase Req." AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- ❌ anomaly: PR not found in source table
    AND PR."Purchase Req." IS NULL;
