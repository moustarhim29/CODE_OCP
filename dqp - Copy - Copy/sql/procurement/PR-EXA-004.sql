-- PR-EXA-004: Material Group — Vérification vs référentiel des catégories
--             d'articles (catalogue_articles)
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- Accuracy rule: applies only on non-null values.
--   NULL on "Material Group" is owned by PR-COM-019.
-- Returns ONLY anomalies.

SELECT
    PR.*,
    'Material Group absent du référentiel catalogue articles' AS validation_issue
FROM Extract210426_PURCHASE_REQ PR

WHERE
    PR."Purchasing Org." IN ('PK01','PG01','PO03')

    -- Non-null guard — NULLs handled by completeness rules.
    AND PR."Material Group" IS NOT NULL
    AND TRIM(CAST(PR."Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Material Group not found in catalogue's Groupe d'articles.
    AND NOT EXISTS (
        SELECT 1
        FROM catalogue_articles A
        WHERE TRIM(CAST(A."Groupe d'articles" AS VARCHAR))
            = TRIM(CAST(PR."Material Group" AS VARCHAR))
    );
