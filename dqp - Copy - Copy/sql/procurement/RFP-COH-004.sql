-- RFP-COH-004: L'ID de l'événement doit être lié à un projet parent correspondant à une RFQ
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des 38 plants Mining

WITH cleaned_rfp AS (
    SELECT
        rfp.*,

        -- 🔧 Cleaned Projet Parent (KEY used everywhere)
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST(rfp."[PRJS]Projet parent (Nom du projet)" AS VARCHAR)),
                        '[\n\r\t]+', ' '
                    ),
                    '\u00A0', ' '
                ),
                '^0+',
                ''
            )
        ) AS projet_parent_clean,

        -- 🔧 Cleaned Service
        UPPER(TRIM(CAST(rfp."[RNE]Service (Service (N1))" AS VARCHAR))) AS service_clean

    FROM Rapport_Detail_participation rfp
),

cleaned_rfq AS (
    SELECT
        rfq.*,

        -- 🔧 Cleaned Purchasing Doc (same logic as projet_parent)
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        TRIM(CAST(rfq."Purchasing Doc." AS VARCHAR)),
                        '[\n\r\t]+', ' '
                    ),
                    '\u00A0', ' '
                ),
                '^0+',
                ''
            )
        ) AS purchasing_doc_clean

    FROM Extract_210426_RFQ rfq
)

SELECT
    rfp.*,
    'Projet parent sans RFQ correspondant' AS validation_issue

FROM cleaned_rfp rfp

LEFT JOIN cleaned_rfq rfq
    ON rfp.projet_parent_clean = rfq.purchasing_doc_clean

WHERE
    -- ❗ anomaly: no matching RFQ
    rfq."Purchasing Doc." IS NULL

    -- ✔ keep only valid events
    AND rfp."[PAE]Informations sur l'événement (ID de l'événement)" IS NOT NULL

    -- ✔ exclude NULL + fake empty values (NOW CLEANED)
    AND rfp.projet_parent_clean NOT IN ('', 'nan', 'None')

    -- ✔ valid service scope
    AND rfp.service_clean IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    );
