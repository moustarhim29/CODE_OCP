-- RFQ-COH-006: Purchasing Doc. — Cohérence 1:1 entre PR et RFQ (série 6000)
-- Périmètre : RFQ des 38 plants Mining dont "Purchasing Doc." commence par '6000'.
--
-- Règle métier :
--   Lorsque le Purchasing Doc. appartient à la série 6000, la relation
--   entre une Purchase Requisition (Purchase Req.) et le Purchasing Doc.
--   (RFQ) doit être strictement 1-à-1 :
--     (a) une PR ne peut donner lieu qu'à UN seul Purchasing Doc.
--     (b) un Purchasing Doc. ne peut couvrir qu'UNE seule PR.
--
-- Coherence rule: applies only on non-null values on both sides.
--   NULL on rfq."Purchasing Doc." ou rfq."Purchase Req." est du ressort
--   des règles de completeness RFQ (propre à chaque champ).
-- Returns ONLY anomalies — toute ligne RFQ impliquée dans une violation 1:1.

WITH rfq_scope AS (
    SELECT
        rfq.*,

        -- Clé PR normalisée
        REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST(rfq."Purchase Req." AS VARCHAR)),
                        '\.0$', ''
                    ),
                    '[\n\r\t]+', ' '
                ),
                '\s+', ''
            ),
            CHR(160), ''
        )                                      AS pr_key,

        -- Clé Purchasing Doc. normalisée
        REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR)),
                        '\.0$', ''
                    ),
                    '[\n\r\t]+', ' '
                ),
                '\s+', ''
            ),
            CHR(160), ''
        )                                      AS pdoc_key

    FROM Extract_210426_RFQ rfq

    WHERE
        -- Plant filter (Mining scope)
        rfq."Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )

        -- Non-null guards on both key fields
        AND rfq."Purchasing Doc." IS NOT NULL
        AND TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR)) NOT IN ('', 'nan', 'None')
        AND rfq."Purchase Req."   IS NOT NULL
        AND TRIM(CAST(rfq."Purchase Req."   AS VARCHAR)) NOT IN ('', 'nan', 'None')

        -- Scope : Purchasing Doc. de la série 6000
        AND REGEXP_REPLACE(
                TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR)),
                '\.0$', ''
            ) LIKE '6000%'
),

-- (a) Une même PR reliée à plusieurs Purchasing Doc. distincts
pr_to_many_rfq AS (
    SELECT pr_key
    FROM rfq_scope
    GROUP BY pr_key
    HAVING COUNT(DISTINCT pdoc_key) > 1
),

-- (b) Un même Purchasing Doc. couvrant plusieurs PR distinctes
rfq_to_many_pr AS (
    SELECT pdoc_key
    FROM rfq_scope
    GROUP BY pdoc_key
    HAVING COUNT(DISTINCT pr_key) > 1
)

SELECT
    rfq_scope.* EXCLUDE (pr_key, pdoc_key),
    CASE
        WHEN pr_key   IN (SELECT pr_key   FROM pr_to_many_rfq)
         AND pdoc_key IN (SELECT pdoc_key FROM rfq_to_many_pr)
            THEN 'Violation 1:1 — PR liée à plusieurs RFQ ET RFQ liée à plusieurs PR'
        WHEN pr_key   IN (SELECT pr_key   FROM pr_to_many_rfq)
            THEN 'Violation 1:1 — une même PR est liée à plusieurs Purchasing Doc. (série 6000)'
        WHEN pdoc_key IN (SELECT pdoc_key FROM rfq_to_many_pr)
            THEN 'Violation 1:1 — un même Purchasing Doc. couvre plusieurs PR (série 6000)'
    END AS validation_issue

FROM rfq_scope

WHERE
    pr_key   IN (SELECT pr_key   FROM pr_to_many_rfq)
 OR pdoc_key IN (SELECT pdoc_key FROM rfq_to_many_pr);