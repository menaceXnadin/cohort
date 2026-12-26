"""The letters student IDs start with, such as CSCI in CSCI2026001. The number is given by
``services/student_import.py``."""


def generate_faculty_code(faculty_name: str) -> str:
    """
    Generate faculty code from faculty name.
    
    Examples:
        "Computer Science" -> "CSCI"
        "Computer Science & Engineering" -> "CSCI"
        "Electrical Engineering" -> "ELET"
        "Electronics Engineering" -> "ELEN"
        "Electronics & Communication Engineering" -> "ELCE"
        "Electronics & Communication" -> "ELCO"
        "Electronics" -> "ELEC"
        "Mathematics" -> "MATH"
        "Information Technology" -> "ITEC"
    
    Args:
        faculty_name: Name of the faculty
        
    Returns:
        Faculty code (4 uppercase letters)
    """
    if not faculty_name:
        return "STUD"
    
    # Handle special cases with exact matching for disambiguation
    special_cases = {
        'Computer Science': 'CSCI',
        'Computer Science & Engineering': 'CSEG',
        'Information Technology': 'ITEC',
        'Electronics & Communication Engineering': 'ELCE',
        'Electronics & Communication': 'ELCO',
        'Electronics Engineering': 'ELEN',
        'Electronics': 'ELEC',
        'Electrical Engineering': 'ELET',
        'Electrical': 'ELET',
        'Mechanical Engineering': 'MECH',
        'Mechanical': 'MECH',
        'Civil Engineering': 'CIVI',
        'Civil': 'CIVI',
        'Chemical Engineering': 'CHEM',
        'Chemical': 'CHEM',
        'Mathematics': 'MATH',
        'Physics': 'PHYS',
        'Chemistry': 'CHEM',
        'Biology': 'BIOL',
        'Business Administration': 'BADM',
    }
    
    # Try exact match first
    if faculty_name in special_cases:
        return special_cases[faculty_name]
    
    # Try case-insensitive match
    for key, code in special_cases.items():
        if faculty_name.lower() == key.lower():
            return code
    
    # Default algorithm for unknown faculties
    # Remove common suffixes
    import re
    name = re.sub(r'\s+(Engineering|Science|Technology|Studies|Department)$', '', faculty_name, flags=re.IGNORECASE)
    
    # Split into words and generate code
    words = name.split()
    if len(words) >= 2:
        # Multi-word: take first 2 letters of first 2 words
        code = (words[0][:2] + words[1][:2]).upper()
    else:
        # Single word: take first 4 letters
        code = words[0][:4].upper()
    
    return code
