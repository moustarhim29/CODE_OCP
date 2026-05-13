-- RFQ-VAL-006: Document Type must be in allowed list (non-null only)

SELECT
    Extract_210426_RFQ.*,
    'Type de document invalide (non autorisé)' AS validation_issue
FROM Extract_210426_RFQ

WHERE
    "Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    AND "Document Type" IS NOT NULL
    AND TRIM(CAST("Document Type" AS VARCHAR)) <> ''

    AND UPPER(TRIM("Document Type")) NOT IN (
        'ZBQC', 'ZBEQ', 'ZBQS', 'ZBNB', 'ZBSS',
        'ZBQP', 'ZBEP', 'ZBSP', 'ZBMP'
    );
