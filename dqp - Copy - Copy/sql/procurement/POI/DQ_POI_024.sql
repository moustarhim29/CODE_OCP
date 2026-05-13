-- DQ_POI_024: Vendor — Validity on SAP supplier format
-- Domain : PO_Items    Table : PO_Items
-- Identifiant fournisseur SAP : 10 chiffres commençant par 00 (00XXXXXXXX)

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_023).
SELECT
    t.*,
    'Format Vendor invalide (attendu: 00 suivi de 8 chiffres)' AS validation_issue
FROM (
    SELECT
        PO_Items.*,
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                TRIM(CAST("Vendor" AS VARCHAR)),
                '\.0$', ''
            ),
            '\s+', ''
        ) AS vendor_clean
    FROM PO_Items
) t
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND t.vendor_clean IS NOT NULL
    AND t.vendor_clean NOT IN ('', 'nan', 'None')
    AND NOT REGEXP_MATCHES(t.vendor_clean, '^00\d{8}$');
