-- RFP-COH-013: Le projet parent doit correspondre à une RFQ existante
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining
-- RFP-COH-013: Le projet parent doit correspondre à une RFQ existante
-- Périmètre : RFP dont le Service N1 correspond à la Description
--             d'un des 38 plants Mining
-- Returns ONLY anomalies (Projet parent non-null/non-sentinel with no
-- matching Purchasing Doc. in the RFQ table).

WITH rfp_clean AS (
    SELECT
        rfp.*,

        -- 🔧 Normalize Projet parent
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        REGEXP_REPLACE(
                            TRIM(CAST(rfp."[PRJS]Projet parent (Nom du projet)" AS VARCHAR)),
                            '\.0$', ''          -- remove Excel .0 artifact
                        ),
                        '[\n\r\t]+', ' '        -- normalize control whitespace
                    ),
                    '\u00A0', ' '               -- NBSP → regular space
                ),
                '^0+', ''                       -- strip leading zeros
            )
        ) AS projet_parent_clean,

        -- 🔧 Normalize Service (N1)
        UPPER(TRIM(CAST(rfp."[RNE]Service (Service (N1))" AS VARCHAR))) AS service_clean

    FROM Rapport_Detail_participation rfp
),

rfq_clean AS (
    SELECT
        -- 🔧 Normalize Purchasing Doc (same logic as projet_parent_clean)
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        REGEXP_REPLACE(
                            TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR)),
                            '\.0$', ''
                        ),
                        '[\n\r\t]+', ' '
                    ),
                    '\u00A0', ' '
                ),
                '^0+', ''
            )
        ) AS purchasing_doc_clean

    FROM Extract_210426_RFQ rfq

    -- Guard: exclude rows where Purchasing Doc. is null or sentinel
    -- so they cannot accidentally "match" a projet_parent_clean value
    WHERE rfq."Purchasing Doc." IS NOT NULL
      AND TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR))
              NOT IN ('', 'nan', 'none', 'None', 'NULL', 'null')
)

SELECT
    rfp.*,
    'Projet parent sans RFQ correspondant' AS validation_issue

FROM rfp_clean rfp

WHERE
    -- ✔ restrict to Mining plant scope
    rfp.service_clean IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    -- ✔ exclude null source value (DuckDB casts NULL → 'null')
    AND rfp."[PRJS]Projet parent (Nom du projet)" IS NOT NULL

    -- ✔ exclude blank / sentinel values after normalization
    AND rfp.projet_parent_clean NOT IN ('', 'nan', 'none', 'None', 'NULL', 'null')

    -- ❗ ANOMALY: no matching Purchasing Doc. found in RFQ
    AND NOT EXISTS (
        SELECT 1
        FROM rfq_clean rfq
        WHERE rfp.projet_parent_clean = rfq.purchasing_doc_clean
    );
