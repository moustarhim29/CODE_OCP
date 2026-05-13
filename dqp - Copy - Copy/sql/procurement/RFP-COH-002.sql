-- ============================================================================
-- RFP-COH-002: Famille d'achat — Cohérence N2 du RFP vs Material Group PR/RFQ
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des
--             38 plants Mining.
-- ----------------------------------------------------------------------------
-- Consistency rule: applies only on non-null values.
--   NULL on PR."Material Group" is owned by PR-COM-019.
--   NULL on RD."[PRJS]Famille d'achat (Famille d'achat (N2))" is owned by the
--        paired RFP completeness rule.
-- CC.UniqueName IS NULL below means the Material Group value is not found in
-- the referential — that is a legitimate cross-system coherence anomaly,
-- not a source NULL.
-- Encoding fix: CommodityCodeExport.Name is stored as mojibake.
-- Returns ONLY anomalies.
-- ============================================================================

WITH CommodityCode_fixed AS (
    SELECT
        TRIM("UniqueName")  AS UniqueName,
        UPPER(TRIM(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
            REPLACE(
                "Name",
                chr(226)||chr(8364)||chr(8482)||chr(195)||chr(169), chr(8217)||chr(233)),
                chr(226)||chr(8364)||chr(8482),  chr(8217)),
                chr(226)||chr(8364)||chr(8220),  chr(8211)),
                chr(195)||chr(710),              chr(200)),
                chr(195)||chr(169),              chr(233)),
                chr(195)||chr(168),              chr(232)),
                chr(195)||chr(170),              chr(234)),
                chr(195)||chr(180),              chr(244)),
                chr(195)||chr(187),              chr(251)),
                chr(195)||chr(162),              chr(226)),
                chr(195)||chr(160),              chr(224))
        )) AS Name_upper
    FROM CommodityCodeExport
    WHERE TRIM("Enabled") = 'Yes'
)

SELECT
    RD."[PAE]Informations sur l'événement (ID de l'événement)"  AS event_id,
    RD."[PRJS]Projet parent (Nom du projet)"                    AS projet_parent,
    RD."[PRJS]Famille d'achat (Famille d'achat)"           AS famille_achat_n2_rfp,
    PR."Purchase Req."                                          AS purchase_req,
    PR."Requisn. item"                                          AS requisn_item,
    PR."Material Group"                                         AS material_group_pr,
    CC.Name_upper                                               AS famille_achat_n2_attendue,

    CASE
        WHEN CC.UniqueName IS NULL
            THEN 'Material Group absent du référentiel CommodityCode'
        ELSE 'Famille d''achat du RFP incohérente avec le Material Group de la PR'
    END AS validation_issue

FROM Rapport_Detail_participation RD

INNER JOIN Extract_210426_RFQ rfq
    ON  CAST(rfq."Purchasing Doc." AS VARCHAR)
      = TRIM(CAST(RD."[PRJS]Projet parent (Nom du projet)" AS VARCHAR))

INNER JOIN Extract210426_PURCHASE_REQ PR
    ON  CAST(PR."Purchase Req." AS VARCHAR) = CAST(rfq."Purchase Req." AS VARCHAR)

LEFT JOIN CommodityCode_fixed CC
    ON  CC.UniqueName = TRIM(CAST(PR."Material Group" AS VARCHAR))

WHERE
    -- Périmètre : RFP dont Service N1 correspond à un des 38 plants Mining
    UPPER(TRIM(CAST(RD."[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    -- Non-null guards on source columns — NULLs handled by completeness rules.
    AND PR."Material Group" IS NOT NULL
    AND TRIM(CAST(PR."Material Group" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND RD."[PRJS]Famille d'achat (Famille d'achat)" IS NOT NULL
    AND TRIM(CAST(RD."[PRJS]Famille d'achat (Famille d'achat)" AS VARCHAR))
        NOT IN ('', 'nan', 'None')

    -- Anomaly: Material Group not in referential, or N2 value does not match
    --          the expected Name for that UniqueName.
    AND (
        CC.UniqueName IS NULL
        OR CC.Name_upper
         <> UPPER(TRIM(CAST(RD."[PRJS]Famille d'achat (Famille d'achat)" AS VARCHAR)))
    )

ORDER BY
    RD."[PRJS]Projet parent (Nom du projet)",
    PR."Purchase Req.",
    PR."Requisn. item";
