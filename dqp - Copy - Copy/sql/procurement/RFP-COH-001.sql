-- RFP-COH-001: Service (N1) — Cohérence avec Plant de la PR
-- Périmètre : RFP dont le Service N1 correspond à la Description d'un des
--             38 plants Mining.
-- Référentiel : S4_Plants_Description (Plant ↔ Description = Service N1)
-- Consistency rule: applies only on non-null source values.
--   NULL on RD."[RNE]Service (Service (N1))" is owned by the RFP completeness
--        rule.
--   NULL on PR."Plant"                       is owned by PR-COM-018.
-- REF_PR."Plant" IS NULL below means PR's Plant is not in the referential —
-- this is a legitimate cross-system coherence anomaly, NOT a source NULL.
-- Returns ONLY anomalies.

SELECT
    RD.*,
    CASE
        WHEN REF_PR."Plant" IS NULL
            THEN 'Plant de la PR absent du référentiel S4_Plants_Description'
        ELSE 'Plant de la PR incohérent avec le Service N1 du RFP'
    END AS validation_issue
FROM Rapport_Detail_participation RD

INNER JOIN Extract_210426_RFQ rfq
    ON  CAST(rfq."Purchasing Doc." AS VARCHAR)
      = CAST(RD."[PRJS]Projet parent (Nom du projet)" AS VARCHAR)

INNER JOIN Extract210426_PURCHASE_REQ PR
    ON  CAST(PR."Purchase Req." AS VARCHAR) = CAST(rfq."Purchase Req." AS VARCHAR)

LEFT JOIN S4_Plants_Description REF
    ON  REF."Description" = RD."[RNE]Service (Service (N1))"

LEFT JOIN S4_Plants_Description REF_PR
    ON  REF_PR."Plant" = PR."Plant"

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
    AND RD."[RNE]Service (Service (N1))" IS NOT NULL
    AND TRIM(CAST(RD."[RNE]Service (Service (N1))" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND PR."Plant" IS NOT NULL
    AND TRIM(CAST(PR."Plant" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: PR Plant not in referential, or expected Plant (via Service N1)
    --          does not match PR's Plant.
    AND (
        REF_PR."Plant" IS NULL
        OR TRIM(CAST(REF."Plant" AS VARCHAR)) <> TRIM(CAST(PR."Plant" AS VARCHAR))
    );
