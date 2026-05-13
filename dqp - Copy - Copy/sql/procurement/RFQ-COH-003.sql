-- RFQ-COH-003: Document Type — Cohérence entre RFQ et PR d'origine
-- Périmètre : RFQ des 38 plants Mining
-- Consistency rule: applies only on non-null values on both sides.
--   NULL on rfq."Document Type" is owned by the RFQ completeness rule.
--   NULL on pr."Document Type"  is owned by PR-COM-002.
-- Returns ONLY anomalies where both values exist but differ.

SELECT
    rfq.*,
    'Anomalie détectée' AS validation_issue
FROM Extract_210426_RFQ rfq

INNER JOIN Extract210426_PURCHASE_REQ pr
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
    rfq."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- Non-null guards on BOTH sides — NULLs are completeness concerns.
    AND rfq."Document Type" IS NOT NULL
    AND TRIM(CAST(rfq."Document Type" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND pr."Document Type"  IS NOT NULL
    AND TRIM(CAST(pr."Document Type"  AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Document Type values differ between RFQ and source PR.
    AND TRIM(CAST(rfq."Document Type" AS VARCHAR))
     <> TRIM(CAST(pr."Document Type"  AS VARCHAR));
