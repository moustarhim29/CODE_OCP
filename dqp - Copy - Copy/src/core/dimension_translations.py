DIMENSION_TRANSLATION = {
    "Completeness": "Complétude",
    "Validity": "Validité",
    "Consistency": "Cohérence",
    "Timeliness": "Actualité",
    "Accuracy": "Exactitude",
    "Uniqueness": "Unicité"
}

# Mapping inverse : Français -> Anglais
DIMENSION_REVERSE_TRANSLATION = {v: k for k, v in DIMENSION_TRANSLATION.items()}

def translate_dimension(dimension: str) -> str:
    """Translate dimension name from English to French."""
    return DIMENSION_TRANSLATION.get(dimension, dimension)

def reverse_translate_dimension(dimension: str) -> str:
    """Translate dimension name from French to English."""
    return DIMENSION_REVERSE_TRANSLATION.get(dimension, dimension)

# Liste des dimensions en français
DIMENSIONS_FR = ["Complétude", "Validité", "Cohérence", "Actualité", "Exactitude", "Unicité"]

# Liste des dimensions en anglais (pour compatibilité)
DIMENSIONS_EN = ["Completeness", "Validity", "Consistency", "Timeliness", "Accuracy", "Uniqueness"]
