-- PR-VAL-001: Validity on Purchase Req.
-- Domain : PR    Table : Extract210426_PURCHASE_REQ
-- Format numérique 10 caractères (1XXXXXXXXX)

-- Validity rule: applies only on non-null values
--                 (NULL owned by PR-COM-001).
SELECT
    t.*,
    'Format Purchase Req. invalide (attendu: 1 suivi de 9 chiffres)' AS validation_issue
FROM (
    SELECT
        Extract210426_PURCHASE_REQ.*,

        -- 🔧 Cleaned version of Purchase Req.
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    TRIM(CAST("Purchase Req." AS VARCHAR)),
                    '\.0$', ''              -- remove .0 (Excel / float conversion)
                ),
                '[\n\r\t]+', ' '           -- remove line breaks / tabs
            ),
            '\s+', ''                      -- remove all remaining spaces
        ) AS purchase_req_clean

    FROM Extract210426_PURCHASE_REQ
) t

WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')

    AND t.purchase_req_clean IS NOT NULL
    AND t.purchase_req_clean <> ''

    -- ❌ invalid format
    AND NOT REGEXP_MATCHES(t.purchase_req_clean, '^1\d{9}$');
