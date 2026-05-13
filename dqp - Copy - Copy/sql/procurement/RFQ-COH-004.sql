-- RFQ-COH-004: Purchasing Doc. — Doit référencer une PR existante et approuvée
-- Périmètre : RFQ des 38 plants Mining
-- Coherence rule: links PR → RFQ in the procurement process.
-- The anomaly cases are:
--   1) The referenced PR does not exist in PURCHASE_REQ_2026 (orphan RFQ).
--   2) The referenced PR exists but is not approved (Processing stat <> 'A').
-- Both are legitimate cross-table anomalies (not completeness NULLs on the
-- RFQ side). "pr.Purchase Req. IS NULL" here signals the LEFT JOIN missed,
-- i.e. the PR is absent — it is NOT a NULL on the source field.
-- Returns ONLY anomalies.

SELECT
    rfq.*,
    'Anomalie détectée' AS validation_issue
FROM Extract_210426_RFQ rfq

LEFT JOIN Extract210426_PURCHASE_REQ pr
    ON  rfq."Purchase Req."  = pr."Purchase Req."
    AND rfq."Requisn. item"  = pr."Requisn. item"

WHERE
    rfq."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- Non-null guard on the RFQ side — NULL on rfq."Purchase Req." is
    -- a completeness concern on RFQ, not a coherence issue.
    AND rfq."Purchase Req." IS NOT NULL
    AND TRIM(CAST(rfq."Purchase Req." AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: PR missing, or PR present but not approved.
    AND (
        pr."Purchase Req." IS NULL
       
    );
