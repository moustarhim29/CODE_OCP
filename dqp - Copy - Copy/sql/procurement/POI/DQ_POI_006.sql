-- DQ_POI_006: Document Type — Validity on allowed values
-- Domain : PO_Items    Table : PO_Items
-- Valeurs autorisées : NB, ZBO, ZBNB, ZBQP, ZBQS, ZBSP

-- Validity rule: applies only on non-null values
--                 (NULL owned by DQ_POI_005).
SELECT
    PO_Items.*,
    'Document Type PO invalide (valeurs autorisées: NB, ZBO, ZBNB, ZBQP, ZBQS, ZBSP)' AS validation_issue
FROM PO_Items
WHERE
    "Purchasing Org." IN ('PK01','PG01','PO03')
    AND "Document Type" IS NOT NULL
    AND TRIM(CAST("Document Type" AS VARCHAR)) NOT IN ('', 'nan', 'None')
    AND TRIM(CAST("Document Type" AS VARCHAR)) NOT IN (
        'NB','ZBO','ZBNB','ZBQP','ZBQS','ZBSP'
    );
