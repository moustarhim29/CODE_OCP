-- PR-EXA-002: Short Text — Correspondance avec la désignation officielle
--             du catalogue articles
-- Périmètre : PR des Purchasing Orgs PK01, PG01, PO03
-- exactitude rule: SI Material est renseigné et trouvé dans le catalogue,
--               alors Short Text doit correspondre à la Désignation article.

WITH normalized AS (
    SELECT
        PR."Purchase Req."                                              AS purchase_req,
        PR."Requisn. item"                                              AS requisn_item,
        PR."Short Text"                                                 AS short_text_pr,
        PR."Material"                                                   AS material_pr,

        -- Strip trailing .0/.00 then leading zeros
        REGEXP_REPLACE(
            REGEXP_REPLACE(TRIM(CAST(PR."Material" AS VARCHAR)), '\.0+$', ''),
            '^0+', ''
        )                                                               AS material_normalise,

        CA."Description de l'article"                                        AS designation_officielle,

        -- Normalize Short Text: uppercase, strip non-alphanum, collapse spaces
        TRIM(REGEXP_REPLACE(
            REGEXP_REPLACE(
                UPPER(TRIM(CAST(PR."Short Text" AS VARCHAR))),
                '[^A-Z0-9 ]', '', 'g'
            ),
            '\s+', ' ', 'g'
        ))                                                              AS short_text_norm,

        -- Normalize Désignation article: same pipeline
        TRIM(REGEXP_REPLACE(
            REGEXP_REPLACE(
                UPPER(TRIM(CAST(CA."Description de l'article" AS VARCHAR))),
                '[^A-Z0-9 ]', '', 'g'
            ),
            '\s+', ' ', 'g'
        ))                                                              AS designation_norm

    FROM Extract210426_PURCHASE_REQ PR

    -- INNER JOIN: si le matériau est absent du catalogue,
    -- la ligne est exclue (géré par PR-COH-003, hors périmètre ici).
    INNER JOIN catalogue_articles CA
        ON REGEXP_REPLACE(TRIM(CAST(CA."Article" AS VARCHAR)), '^0+', '')
         = REGEXP_REPLACE(
               REGEXP_REPLACE(TRIM(CAST(PR."Material" AS VARCHAR)), '\.0+$', ''),
               '^0+', ''
           )

    WHERE
        PR."Purchasing Org." IN ('PK01','PG01','PO03')

        -- Non-null guards — NULLs handled by completeness rules.
        AND PR."Material"   IS NOT NULL
        AND TRIM(CAST(PR."Material"   AS VARCHAR)) NOT IN ('', 'nan', 'None')
        AND PR."Short Text" IS NOT NULL
        AND TRIM(CAST(PR."Short Text" AS VARCHAR)) NOT IN ('', 'nan', 'None')
)

SELECT
    purchase_req,
    requisn_item,
    short_text_pr,
    short_text_norm,
    material_pr,
    material_normalise,
    designation_officielle,
    designation_norm,
    'Short Text différent de la désignation officielle du catalogue' AS validation_issue

FROM normalized

WHERE short_text_norm <> designation_norm

ORDER BY purchase_req, requisn_item;
