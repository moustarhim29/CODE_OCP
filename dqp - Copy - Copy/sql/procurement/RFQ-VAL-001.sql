-- RFQ-VAL-001: Purchase Req format must be 1XXXXXXXXX (non-null only)
SELECT
    t.*,
    'Purchase Req format invalide (doit être 1XXXXXXXXX)' AS validation_issue

FROM (
    SELECT
        Extract_210426_RFQ.*,

        -- CLEANING PIPELINE
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST("Purchase Req." AS VARCHAR)),
                        '\.0$', ''              -- remove Excel float artifact
                    ),
                    '[\n\r\t]+', ' '           -- normalize hidden whitespace
                ),
                '\s+', ''                   -- remove all spaces
            ),
            '\u00A0', ''                    -- remove non-breaking spaces
        ) AS purchase_req_clean

    FROM Extract_210426_RFQ
) t

WHERE
    -- Plant filter (Mining scope)
    t."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- exclude empty / null after cleaning
    AND t.purchase_req_clean IS NOT NULL
    AND t.purchase_req_clean <> ''

    -- strict SAP format rule
    AND NOT REGEXP_MATCHES(t.purchase_req_clean, '^1\d{9}$');
