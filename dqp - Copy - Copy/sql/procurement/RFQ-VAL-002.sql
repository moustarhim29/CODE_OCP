-- ============================================================================
-- RFQ-VAL-002: Purchasing Doc format with strong whitespace cleaning
-- Rule: must be either 10 digits OR start with 60000
-- ============================================================================

SELECT
    t.*,
    'Purchasing Doc. format invalide (doit être 10 chiffres ou commencer par 60000)' AS validation_issue

FROM (
    SELECT
        Extract_210426_RFQ.*,

        -- =========================
        -- CLEAN Purchasing Doc
        -- =========================
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST("Purchasing Doc." AS VARCHAR)),
                        '\.0$', ''
                    ),
                    '[\n\r\t]+', ' '
                ),
                '\s+', ''
            ),
            '\u00A0', ''
        ) AS purchasing_doc_clean

    FROM Extract_210426_RFQ
) t

WHERE
    t."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- Not null / empty guard
    AND t.purchasing_doc_clean IS NOT NULL
    AND t.purchasing_doc_clean <> ''

    -- ❌ invalid format
    AND NOT REGEXP_MATCHES(
        t.purchasing_doc_clean,
        '^(60000[0-9]*|[0-9]{10})$'
    );