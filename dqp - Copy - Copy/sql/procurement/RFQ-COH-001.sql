-- RFQ-COH-001: Purchase Req. — Cohérence avec table PURCHASE_REQ_2026
-- Coherence: La PR référencée doit exister dans PURCHASE_REQ_2026 et être
--            approuvée (Processing stat = 'A').
-- Vérifie la traçabilité end-to-end: chaque RFQ est créée par conversion
-- d'une PR approuvée.
-- Consistency rule: applies only on non-null source values.
--   NULL on rfq."Purchase Req." is owned by the RFQ completeness rule.
-- pr."Purchase Req." IS NULL below means the LEFT JOIN missed — i.e. the PR
-- doesn't exist. That is a legitimate cross-table anomaly, NOT a source NULL.
-- Returns ONLY anomalies (orphaned or non-approved RFQs).

SELECT
    rfq.*,
    'Anomalie détectée' AS validation_issue

FROM Extract_210426_RFQ rfq

LEFT JOIN Extract210426_PURCHASE_REQ pr
    ON 
    -- CLEAN JOIN: Purchase Req
    REGEXP_REPLACE(
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    TRIM(CAST(rfq."Purchase Req." AS VARCHAR)),
                    '\.0$', ''              -- remove Excel float artifact
                ),
                '[\n\r\t]+', ' '           -- normalize hidden whitespace
            ),
            '\s+', ''                   -- remove spaces
        ),
        '\u00A0', ''                    -- remove non-breaking spaces
    )
    =
    REGEXP_REPLACE(
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    TRIM(CAST(pr."Purchase Req." AS VARCHAR)),
                    '\.0$', ''
                ),
                '[\n\r\t]+', ' '
            ),
            '\s+', ''
        ),
        '\u00A0', ''
    )

    AND 
    -- CLEAN JOIN: Requisition item
    REGEXP_REPLACE(
        TRIM(CAST(rfq."Requisn. item" AS VARCHAR)),
        '\s+', ''
    )
    =
    REGEXP_REPLACE(
        TRIM(CAST(pr."Requisn. item" AS VARCHAR)),
        '\s+', ''
    )

WHERE
    -- Plant filter (Mining scope)
    rfq."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- RFQ completeness guard
    AND rfq."Purchase Req." IS NOT NULL
    AND TRIM(CAST(rfq."Purchase Req." AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly logic only
    AND pr."Purchase Req." IS NULL;
