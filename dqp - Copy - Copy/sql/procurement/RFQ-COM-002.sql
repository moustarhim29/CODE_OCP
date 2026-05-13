-- RFQ-COM-002: Completeness on Plant.
-- Domain : RFQ    Table : Extract_210426_RFQ
-- Plant ne doit jamais être NULL (clé primaire)

SELECT
    Extract_210426_RFQ.*,
    'Plant NULL ou vide (clé primaire manquante)' AS validation_issue
FROM Extract_210426_RFQ
WHERE
    (
        "Plant" IS NULL
        OR TRIM(CAST("Plant" AS VARCHAR)) = ''
    )
