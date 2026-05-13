-- ============================================================================
-- RFP-VAL-005: Famille d'achat — Validation valeur dans le référentiel
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des
--             38 plants Mining.
-- ----------------------------------------------------------------------------
-- Validity rule: applies only on non-null values.
--   NULL on "[PRJS]Famille d'achat (Famille d'achat)" is owned by the
--   paired completeness rule (RFP-COM-*).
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
    "[PAE]Informations sur l'événement (ID de l'événement)"  AS event_id,
    "[PRJS]Projet parent (Nom du projet)"                    AS projet_parent,
    "[PRJS]Famille d'achat (Famille d'achat)"           AS famille_achat_n2,
    'Famille d''achat N2 absente du référentiel CommodityCode' AS validation_issue

FROM Rapport_Detail_participation

WHERE
    "[RNE]Informations sur l'événement (Type d'événement)" = 'Demande de proposition (RFP)'

    -- Périmètre : RFP dont Service N1 correspond à un des 38 plants Mining
    AND UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE "Plant" IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    -- Non-null guard — NULLs handled by completeness rule.
    AND "[PRJS]Famille d'achat (Famille d'achat)" IS NOT NULL
    AND TRIM(CAST("[PRJS]Famille d'achat (Famille d'achat)" AS VARCHAR))
        NOT IN ('', 'nan', 'None')

    -- Anomaly: Famille N2 value is not in the fixed CommodityCode referential.
    AND UPPER(TRIM(CAST("[PRJS]Famille d'achat (Famille d'achat)" AS VARCHAR))) NOT IN (
        SELECT Name_upper
        FROM CommodityCode_fixed
        WHERE Name_upper IS NOT NULL
    )

ORDER BY
    "[PRJS]Projet parent (Nom du projet)",
    "[PAE]Informations sur l'événement (ID de l'événement)";
