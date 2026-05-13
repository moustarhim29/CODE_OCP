-- RFP-VAL-109: Fournisseur doit être un texte valide (version robuste)

SELECT
    Rapport_Detail_participation.*,
    'Format fournisseur invalide (non texte)' AS validation_issue
FROM Rapport_Detail_participation

WHERE
    UPPER(TRIM(CAST("[RNE]Service (Service (N1))" AS VARCHAR))) IN (
        SELECT UPPER(TRIM(CAST("Description" AS VARCHAR)))
        FROM S4_Plants_Description
        WHERE TRIM(CAST("Plant" AS VARCHAR)) IN (
            'YC01','KD01','BMF1','KMF1','YMF1','HE01','KPP1','BL01','KL01','KL03',
            'KL02','YL01','BMC1','KMC1','YMC1','BM01','KM01','YM02','KM04','KM02',
            'YM01','KM03','BMG1','KMG1','YMG1','CP01','KS02','KS01','YS01','ST01',
            'GP01','BU01','KU01','YU01','CM01','CR01','OC01','YM03'
        )
    )

    -- ✅ normalize fournisseur (remove tabs, newlines, etc.)
    AND NULLIF(
        TRIM(
            REGEXP_REPLACE(
                CAST("[PAE]Fournisseur (Fournisseur commun)" AS VARCHAR),
                '[\n\r\t]+',
                ' '
            )
        ),
        ''
    ) IS NOT NULL

    AND (
        -- ❌ only numbers
        REGEXP_MATCHES(
            TRIM(REGEXP_REPLACE(CAST("[PAE]Fournisseur (Fournisseur commun)" AS VARCHAR), '[\n\r\t]+', ' ')),
            '^[0-9]+$'
        )

        OR

        -- ❌ looks like JSON
        REGEXP_MATCHES(
            TRIM(REGEXP_REPLACE(CAST("[PAE]Fournisseur (Fournisseur commun)" AS VARCHAR), '[\n\r\t]+', ' ')),
            '^\{.*\}$'
        )

        OR

        -- ❌ contains no letters (including accents)
        NOT REGEXP_MATCHES(
            TRIM(REGEXP_REPLACE(CAST("[PAE]Fournisseur (Fournisseur commun)" AS VARCHAR), '[\n\r\t]+', ' ')),
            '[A-Za-zÀ-ÖØ-öø-ÿ]'
        )
    );
