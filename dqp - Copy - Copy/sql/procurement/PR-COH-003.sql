-- PR-COH-003: Material Group — Cohérence avec Material via catalogue articles
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- Consistency rule: SI Material et Material Group sont renseignés et que le
--   Material est trouvé dans le catalogue, alors Material Group doit
--   correspondre au Groupe d'articles du catalogue.
--   NULL on "Material"       is owned by PR-COM-017.
--   NULL on "Material Group" is owned by PR-COM-019.
--   Material absent du catalogue is owned by PR-COH-003 (catalogue scope).
-- Returns ONLY anomalies.

SELECT
    PR.*,
    'Material Group PR incohérent avec le Groupe d''articles du catalogue' AS validation_issue
FROM Extract210426_PURCHASE_REQ PR

-- INNER JOIN: si Material absent du catalogue → ligne exclue, hors périmètre ici
INNER JOIN catalogue_articles CA
    ON REGEXP_REPLACE(TRIM(CAST(CA."Article" AS VARCHAR)), '^0+', '')
     = REGEXP_REPLACE(
           REGEXP_REPLACE(TRIM(CAST(PR."Material" AS VARCHAR)), '\.0+$', ''),
           '^0+', ''
       )

WHERE
    PR."Purchasing Org." IN ('PK01','PG01','PO03')

    -- Non-null guards — NULLs handled by completeness rules.
    AND PR."Material" IS NOT NULL
    AND TRIM(CAST(PR."Material" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND PR."Material Group" IS NOT NULL
    AND TRIM(CAST(PR."Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Material Group PR ≠ Groupe d'articles catalogue
    AND TRIM(CAST(PR."Material Group"    AS VARCHAR))
     <> TRIM(CAST(CA."Groupe marchandises" AS VARCHAR));
