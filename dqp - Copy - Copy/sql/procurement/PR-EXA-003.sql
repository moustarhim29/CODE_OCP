-- PR-EXA-003: Material Group — Vérification vs référentiel des catégories
--             d'achat (CommodityCodeExport)
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- Accuracy rule: applies only on non-null values.
--   NULL on "Material Group" is owned by PR-COM-019.
-- Returns ONLY anomalies.

SELECT
    PR.*,
    'Material Group absent du référentiel CommodityCodeExport' AS validation_issue
FROM Extract210426_PURCHASE_REQ PR

WHERE
    PR."Purchasing Org." IN ('PK01','PG01','PO03')

    -- Non-null guard — NULLs handled by completeness rules.
    AND PR."Material Group" IS NOT NULL
    AND TRIM(CAST(PR."Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Material Group value not found in the enabled referential.
    -- Both sides stripped of trailing decimal zeros before comparison.
    AND NOT EXISTS (
        SELECT 1
        FROM CommodityCodeExport C
        WHERE
            -- Normalize CommodityCodeExport side
            REGEXP_REPLACE(
                TRIM(CAST(C."UniqueName" AS VARCHAR)),
                '\.?0+$', ''
            )
            =
            -- Normalize PR side
            REGEXP_REPLACE(
                TRIM(CAST(PR."Material Group" AS VARCHAR)),
                '\.?0+$', ''
            )
          AND C."Enabled" = 'Yes'
    );
