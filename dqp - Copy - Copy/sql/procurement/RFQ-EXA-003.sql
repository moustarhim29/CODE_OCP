-- RFQ-EXA-003: Document Type — Vérification vs référentiel des types de docs
-- Accuracy rule: applies only on non-null values.
--   NULL on rfq."Document Type" is owned by the paired completeness rule.
-- Returns ONLY anomalies (Document Type absent du référentiel).

SELECT
    rfq.*,
    'Document Type RFQ absent du référentiel' AS validation_issue
FROM Extract_210426_RFQ rfq

LEFT JOIN document_type REF
    ON REF."Type de document" = rfq."Document Type"

WHERE
    -- Périmètre : RFQ des 38 plants Mining
    rfq."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    -- Non-null guard — NULLs handled by completeness rule.
    AND rfq."Document Type" IS NOT NULL
    AND TRIM(CAST(rfq."Document Type" AS VARCHAR)) NOT IN ('', 'nan', 'None')

    -- Anomaly: Document Type value not found in referential.
    AND REF."Type de document" IS NULL;
