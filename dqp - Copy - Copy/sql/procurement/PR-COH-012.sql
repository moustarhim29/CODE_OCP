-- PR-COH-012: Purchasing Org cohérent avec Plant (inverse mapping)
-- Consistency rule: applies only on non-null values.


SELECT
    Extract210426_PURCHASE_REQ.*,
    'Anomalie détectée' AS validation_issue
FROM Extract210426_PURCHASE_REQ
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Plant" IS NOT NULL
    AND "Purchasing Org." IS NOT NULL
    AND (

        
        (
            "Purchasing Org." = 'PK01'
            AND "Plant" NOT IN (
                'KD01','KMF1','HE01','KPP1','KL01','KL03','KL02','KMC1',
                'KM01','KM04','KM02','KM03','KMG1','CP01','KS02','KS01',
                'ST01','KU01','CM01','CR01','OC01'
            )
        )

        OR

       
        (
            "Purchasing Org." = 'PG01'
            AND "Plant" NOT IN (
                'YC01','KD01','BMF1','YMF1','HE01','BL01','YL01','BMC1',
                'YMC1','BM01','YM02','YM01','BMG1','YMG1','CP01','YS01',
                'ST01','GP01','BU01','YU01','CM01','CR01','OC01','YM03'
            )
        )

        OR

       
        (
            "Purchasing Org." = 'PO03'
            AND "Plant" NOT IN (
                'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01',
                'KL01','KL03','KL02','YL01','BMC1','KMC1','YMC1','BM01',
                'KM01','YM02','KM04','KM02','YM01','KM03','BMG1','KMG1',
                'YMG1','CP01','KS02','KS01','YS01','ST01','GP01','BU01',
                'KU01','YU01','CM01','CR01','OC01','YM03'
            )
        )
    );
