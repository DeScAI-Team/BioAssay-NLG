"""
Term expansion and natural language conversion for bioassay data.

Converts technical abbreviations and field names into natural language
suitable for prose descriptions.
"""

import re
from typing import Optional


# Measurement term expansions
MEASUREMENT_TERMS = {
    # NCI Cell Line terms
    "LogGI50_M": "log of the 50% growth inhibition concentration in molar units",
    "LogGI50_u": "log of the 50% growth inhibition concentration in micrograms per milliliter",
    "LogGI50_V": "log of the 50% growth inhibition concentration in volumetric units",
    "LogTGI_M": "log of the total growth inhibition concentration in molar units",
    "LogTGI_u": "log of the total growth inhibition concentration in micrograms per milliliter",
    "LogTGI_V": "log of the total growth inhibition concentration in volumetric units",
    "LogLC50_M": "log of the 50% lethal concentration in molar units",
    "LogLC50_u": "log of the 50% lethal concentration in micrograms per milliliter",
    "LogLC50_V": "log of the 50% lethal concentration in volumetric units",
    "IndnGI50": "number of independent tests averaged for the GI50 value",
    "IndnTGI": "number of independent tests averaged for the TGI value",
    "IndnLC50": "number of independent tests averaged for the LC50 value",
    "StddevGI50": "standard deviation of the GI50 measurements",
    "StddevTGI": "standard deviation of the TGI measurements",
    "StddevLC50": "standard deviation of the LC50 measurements",
    "GI50": "50% growth inhibition concentration",
    "TGI": "total growth inhibition concentration",
    "LC50": "50% lethal concentration",
    
    # NCI In Vivo terms
    "tcprcnt": "treated-to-control ratio percentage",
    "schedule": "dosing schedule",
    "endpoint": "measured endpoint",
    "vehicle": "administration vehicle",
    "dose": "administered dose",
    "toxicity": "toxicity observations",
    
    # SGC Binding terms
    "Tm_Shift": "melting temperature shift",
    "expt1_Tm_Shift": "melting temperature shift",
    "expt2_Tm_Shift": "melting temperature shift in replicate experiment",
    "expt3_Tm_Shift": "melting temperature shift in replicate experiment",
    "expt4_Tm_Shift": "melting temperature shift in replicate experiment",
    "Compound_Concentration": "compound concentration",
    "Protein_Concentration": "protein concentration",
    "Buffer_pH_Salt": "buffer conditions",
    "expt1_Compound_Concentration": "compound concentration",
    "expt1_Protein_Concentration": "protein concentration",
    "expt1_Buffer_pH_Salt": "buffer conditions",
    "expt1_Method": "experimental method",
}

# Route of administration expansions
ROUTE_EXPANSIONS = {
    "ip": "intraperitoneal",
    "sc": "subcutaneous",
    "iv": "intravenous",
    "po": "oral",
    "im": "intramuscular",
    "it": "intrathecal",
    "ic": "intracranial",
    "ir": "intrarenal",
}

# Schedule code patterns (e.g., Q01DX010, Q04DX003)
# Q = every, number = interval in days, D = days, X = times
SCHEDULE_PATTERN = re.compile(r'Q(\d+)D[X\s]*(\d*)\s*(?:Z\s*)?\((\w+)\)')


def expand_term(term: str) -> str:
    """
    Expand a technical term to natural language.
    
    Args:
        term: The technical term or abbreviation
        
    Returns:
        Natural language expansion, or original if not found
    """
    # Check direct mapping first
    if term in MEASUREMENT_TERMS:
        return MEASUREMENT_TERMS[term]
    
    # Check for exptN_ prefix pattern
    for prefix in ["expt1_", "expt2_", "expt3_", "expt4_"]:
        if term.startswith(prefix):
            base_term = term[len(prefix):]
            if base_term in MEASUREMENT_TERMS:
                return MEASUREMENT_TERMS[base_term]
    
    # Return original with underscores replaced by spaces
    return term.replace("_", " ")


def expand_route(route_code: str) -> str:
    """
    Expand a route of administration code.
    
    Args:
        route_code: Short code like 'ip', 'sc', 'iv'
        
    Returns:
        Full name like 'intraperitoneal'
    """
    code_lower = route_code.lower().strip()
    return ROUTE_EXPANSIONS.get(code_lower, route_code)


def expand_schedule(schedule_str: str) -> str:
    """
    Expand a dosing schedule code to natural language.
    
    Examples:
        "Q01DX010 (ip)" -> "once daily for 10 days via intraperitoneal injection"
        "Q04DX003 (sc)" -> "every 4 days for 3 doses via subcutaneous injection"
        "Q01DX  Z (ip)" -> "daily via intraperitoneal injection"
    
    Args:
        schedule_str: The schedule code string
        
    Returns:
        Natural language description
    """
    match = SCHEDULE_PATTERN.search(schedule_str)
    if not match:
        # Try to at least expand the route
        for code, expansion in ROUTE_EXPANSIONS.items():
            if f"({code})" in schedule_str.lower():
                return schedule_str.replace(f"({code})", f"via {expansion} injection")
        return schedule_str
    
    interval = int(match.group(1))
    times = match.group(2).strip() if match.group(2) else ""
    route = match.group(3)
    
    # Build interval description
    if interval == 1:
        interval_desc = "daily"
    elif interval == 7:
        interval_desc = "weekly"
    else:
        interval_desc = f"every {interval} days"
    
    # Build times description
    if times and times != "Z" and int(times) > 0:
        times_int = int(times)
        if times_int == 1:
            times_desc = "for a single dose"
        else:
            times_desc = f"for {times_int} doses"
    else:
        times_desc = ""
    
    # Build route description
    route_expanded = expand_route(route)
    route_desc = f"via {route_expanded} injection"
    
    # Combine
    parts = [interval_desc]
    if times_desc:
        parts.append(times_desc)
    parts.append(route_desc)
    
    return " ".join(parts)


def interpret_activity(value: float, threshold: float, operator: str, 
                       metric_name: str) -> str:
    """
    Generate natural language interpretation of activity result.
    
    Args:
        value: The measured value
        threshold: The activity threshold
        operator: Comparison operator ('<', '>', '>=', '<=')
        metric_name: Name of the metric for context
        
    Returns:
        Natural language interpretation
    """
    is_active = False
    
    if operator == "<":
        is_active = value < threshold
    elif operator == "<=":
        is_active = value <= threshold
    elif operator == ">":
        is_active = value > threshold
    elif operator == ">=":
        is_active = value >= threshold
    
    if is_active:
        if operator in ["<", "<="]:
            return f"which meets the activity threshold of {metric_name} {operator} {threshold}"
        else:
            return f"which exceeds the activity threshold of {threshold}"
    else:
        if operator in ["<", "<="]:
            return f"which is above the activity threshold of {threshold}"
        else:
            return f"which falls below the activity threshold of {threshold}"


def format_value_natural(value, unit: Optional[str] = None) -> str:
    """
    Format a value naturally for prose.
    
    Args:
        value: The value to format
        unit: Optional unit string
        
    Returns:
        Natural language value string
    """
    if value is None:
        return "not recorded"
    
    if isinstance(value, float):
        # Format floats nicely
        if abs(value) < 0.01 or abs(value) >= 10000:
            formatted = f"{value:.2e}"
        elif value == int(value):
            formatted = str(int(value))
        else:
            formatted = f"{value:.4f}".rstrip('0').rstrip('.')
    else:
        formatted = str(value)
    
    if unit:
        return f"{formatted} {unit}"
    return formatted


def ordinal(n: int) -> str:
    """Convert integer to ordinal string (1st, 2nd, 3rd, etc.)."""
    if 11 <= (n % 100) <= 13:
        suffix = 'th'
    else:
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return f"{n}{suffix}"


def number_to_words(n: int) -> str:
    """Convert small integers to words."""
    words = {
        0: "zero", 1: "one", 2: "two", 3: "three", 4: "four",
        5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
        10: "ten", 11: "eleven", 12: "twelve"
    }
    return words.get(n, str(n))

