-- RFQ-COH-005
-- Scheduled Qty: Cohérence entre RFQ et PR par item
-- Périmètre : RFQ des 38 plants Mining

SELECT
    rfq.*,
    CASE
        WHEN TRY_CAST(
            REPLACE(TRIM(REPLACE(CAST(rfq."Scheduled Qty" AS VARCHAR), CHR(160), ' ')), '.0', '')
        AS NUMERIC)
        >
        TRY_CAST(
            REPLACE(TRIM(REPLACE(CAST(pr."Order quantity" AS VARCHAR), CHR(160), ' ')), '.0', '')
        AS NUMERIC)
            THEN 'Quantité RFQ supérieure à PR'

        WHEN TRY_CAST(
            REPLACE(TRIM(REPLACE(CAST(rfq."Scheduled Qty" AS VARCHAR), CHR(160), ' ')), '.0', '')
        AS NUMERIC)
        <
        TRY_CAST(
            REPLACE(TRIM(REPLACE(CAST(pr."Order quantity" AS VARCHAR), CHR(160), ' ')), '.0', '')
        AS NUMERIC)
            THEN 'Quantité RFQ inférieure à PR'
    END AS validation_issue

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

    AND rfq."Scheduled Qty" IS NOT NULL
    AND pr."Order quantity" IS NOT NULL

    AND TRY_CAST(
        REPLACE(TRIM(REPLACE(CAST(rfq."Scheduled Qty" AS VARCHAR), CHR(160), ' ')), '.0', '')
    AS NUMERIC)
    <>
    TRY_CAST(
        REPLACE(TRIM(REPLACE(CAST(pr."Order quantity" AS VARCHAR), CHR(160), ' ')), '.0', '')
    AS NUMERIC);
