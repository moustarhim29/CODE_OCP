-- RFQ-COM-001: Completeness on Scheduled Qty >= 0
-- Domain : RFQ    Table : Extract_210426_RFQ
-- Scheduled Qty ne doit jamais être NULL (clé primaire)


SELECT
    rfq.*,
    CASE
        WHEN "Scheduled Qty" IS NULL
            OR TRIM(CAST("Scheduled Qty" AS VARCHAR)) = ''
            THEN 'Scheduled Qty NULL ou vide (obligatoire)'

        WHEN TRY_CAST(TRIM("Scheduled Qty") AS NUMERIC) < 0
            THEN 'Scheduled Qty négative (invalide)'

        ELSE 'Autre anomalie'
    END AS validation_issue
FROM Extract_210426_RFQ rfq

WHERE
    rfq."Plant" IN (
        'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
        'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
        'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
        'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
    )

    AND (
        "Scheduled Qty" IS NULL
        OR TRIM(CAST("Scheduled Qty" AS VARCHAR)) = ''
        OR TRY_CAST(TRIM("Scheduled Qty") AS NUMERIC) < 0
    );
