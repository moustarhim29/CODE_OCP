-- RFQ-COH-002: Plant — Cohérence entre RFQ et PR d'origine
-- Périmètre : RFQ des 38 plants Mining (côté RFQ ou côté PR d'origine)
-- Consistency rule: applies only on non-null values on both sides.
--   NULL on rfq."Plant" is owned by the RFQ completeness rule.
--   NULL on pr."Plant"  is owned by PR-COM-* (the PR's own completeness rule).
-- Returns ONLY anomalies where both values exist but differ.

SELECT
    rfq.*,
    'Anomalie détectée' AS validation_issue
FROM Extract_210426_RFQ rfq

INNER JOIN Extract210426_PURCHASE_REQ pr
    ON  rfq."Purchase Req."  = pr."Purchase Req."
    AND rfq."Requisn. item"  = pr."Requisn. item"

WHERE
    -- Scope: RFQ or source PR belongs to the 38 Mining plants
    (
        rfq."Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
        OR pr."Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    -- Non-null guards on BOTH sides — NULLs are completeness concerns.
    AND rfq."Plant" IS NOT NULL
    AND TRIM(CAST(rfq."Plant" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND pr."Plant"  IS NOT NULL
    AND TRIM(CAST(pr."Plant"  AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Plant values differ between RFQ and source PR.
    AND TRIM(CAST(rfq."Plant" AS VARCHAR)) <> TRIM(CAST(pr."Plant" AS VARCHAR));
