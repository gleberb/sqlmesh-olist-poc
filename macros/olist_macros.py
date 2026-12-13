from sqlmesh import macro
KEY_SEPARATOR = "|"
NULL_FALLBACK = ""
DEFAULT_REGION = "DESCONHECIDO"
BR_REGION_MAP: dict[str, str] = {
    "SP": "SUDESTE", "RJ": "SUDESTE", "MG": "SUDESTE", "ES": "SUDESTE",
    "PR": "SUL", "SC": "SUL", "RS": "SUL",
    "DF": "CENTRO-OESTE", "GO": "CENTRO-OESTE", "MT": "CENTRO-OESTE", "MS": "CENTRO-OESTE",
    "BA": "NORDESTE", "PE": "NORDESTE", "CE": "NORDESTE", "RN": "NORDESTE",
    "PB": "NORDESTE", "AL": "NORDESTE", "SE": "NORDESTE", "MA": "NORDESTE", "PI": "NORDESTE",
    "AM": "NORTE", "PA": "NORTE", "RO": "NORTE", "RR": "NORTE",
    "AC": "NORTE", "AP": "NORTE", "TO": "NORTE",
}

@macro()
def surrogate_key(evaluator, *columns):
    parts = [
        f"COALESCE(TRIM(CAST({col} AS VARCHAR)), '{NULL_FALLBACK}')"
        for col in columns
    ]
    concat_expr = f" || '{KEY_SEPARATOR}' || ".join(parts)
    return f"MD5({concat_expr})"

@macro()
def br_macro_region(evaluator, state_col):
    when_clauses = "\n        ".join(
        f"WHEN '{uf}' THEN '{region}'" for uf, region in BR_REGION_MAP.items()
    )
    return f"""CASE UPPER(TRIM(CAST({state_col} AS VARCHAR)))
        {when_clauses}
        ELSE '{DEFAULT_REGION}'
    END"""
