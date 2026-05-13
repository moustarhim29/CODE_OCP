-- PR-COH-010: Requisn Date <= Delivery Date et <= Changed On
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
SELECT
    Extract210426_PURCHASE_REQ.*,
    'Anomalie détectée' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND TRY_CAST(SUBSTR(TRIM("Requisn Date"),  1, 10) AS DATE) IS NOT NULL
    AND (
        (
            TRY_CAST(SUBSTR(TRIM("Delivery Date"), 1, 10) AS DATE) IS NOT NULL
            AND TRY_CAST(SUBSTR(TRIM("Requisn Date"),  1, 10) AS DATE)
              > TRY_CAST(SUBSTR(TRIM("Delivery Date"), 1, 10) AS DATE)
        )
        OR
        (
            TRY_CAST(SUBSTR(TRIM("Changed On"),    1, 10) AS DATE) IS NOT NULL
            AND TRY_CAST(SUBSTR(TRIM("Requisn Date"),  1, 10) AS DATE)
              > TRY_CAST(SUBSTR(TRIM("Changed On"),    1, 10) AS DATE)
        )
    )
